#!/usr/bin/env python3
"""Cross-platform execution loop for swe-loop (Python 3.10+, stdlib only)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from typing import NamedTuple


USAGE = (
    "Usage: python -B loop.py TASK N AGENT [--yolo] [MODEL [EFFORT]] [-- ARG ...]\n"
    "       python -B loop.py TASK N AGENT --raw ARG ...\n"
    "       (or via loop.sh / loop.ps1)"
)
POS_INT_RE = re.compile(r"^[1-9][0-9]*$")
EPOCH_RE = re.compile(r"^[1-9][0-9]{0,9}$")
EFFORT_RE = re.compile(r"^[a-z][a-z0-9_-]*$")
FAMILY_RE = re.compile(r"(?:^|-)(codex|claude|copilot)$")
DEFAULT_CHECK_TIMEOUT_S = 300
RUNNER_ONLY_ENV = {
    "SWE_LOOP_BASH_EXE",
    "SWE_LOOP_BUDGET",
    "SWE_LOOP_CHECK_CMD",
    "SWE_LOOP_CHECK_TIMEOUT_S",
    "SWE_LOOP_DEADLINE",
    "SWE_LOOP_DISABLE_HOOKS",
    "SWE_LOOP_EARLY_EXIT_WARN_S",
    "SWE_LOOP_ITER",
    "SWE_LOOP_ITER_TIMEOUT_S",
    "SWE_LOOP_MAX_STALL",
    "SWE_LOOP_NOT_BEFORE",
    "SWE_LOOP_PS_ENGINE",
    "SWE_LOOP_STOP_ON_CHECK_PASS",
}


def eprint(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def usage() -> None:
    eprint(USAGE)
    raise SystemExit(2)


def detect_family(agent: str) -> str | None:
    base = re.split(r"[/\\]", agent)[-1].lower()
    base = re.sub(r"\.(exe|cmd|bat|ps1|com|sh)$", "", base)
    match = FAMILY_RE.search(base)
    return match.group(1) if match else None


def parse_positive_int(env_name: str, pattern: re.Pattern[str] = POS_INT_RE) -> int | None:
    raw = os.environ.get(env_name, "")
    if not raw:
        return None
    if not pattern.match(raw):
        eprint(f"[swe-loop] invalid {env_name}: {raw}")
        raise SystemExit(2)
    return int(raw)


def resolve_task(task_arg: str, shared_dir: Path, checkout: Path) -> Path:
    candidates = [Path(task_arg), shared_dir / task_arg]
    for candidate in candidates:
        if candidate.is_dir():
            resolved = candidate.resolve()
            if resolved == shared_dir or resolved == checkout:
                eprint(f"[swe-loop] invalid task directory: {resolved}")
                raise SystemExit(2)
            return resolved
    eprint(f"[swe-loop] task directory not found: {task_arg}")
    raise SystemExit(2)


def resolve_executable(agent: str) -> str:
    candidate = Path(agent)
    if candidate.is_file():
        return str(candidate.resolve())
    found = shutil.which(agent)
    if found:
        return str(Path(found).resolve())
    eprint(f"[swe-loop] executable not found: {agent}")
    raise SystemExit(1)


def is_shebang_script(path: Path) -> bool:
    try:
        with path.open("rb") as stream:
            return stream.read(2) == b"#!"
    except OSError:
        return False


def build_command(
    executable: str,
    family: str | None,
    shorthand: bool,
    backend_args: list[str],
    prompt_text: str,
) -> tuple[list[str], bytes | None, dict[str, str]]:
    """Build subprocess argv, optional stdin bytes, and extra env vars."""
    path = Path(executable)
    suffix = path.suffix.lower()
    extra_env: dict[str, str] = {}

    if os.name == "nt" and suffix in (".cmd", ".bat") and shorthand:
        stdin_args = list(backend_args)
        if family == "codex":
            stdin_args.append("-")
        elif family == "copilot" and stdin_args and stdin_args[-1] == "-p":
            stdin_args.pop()
        return [executable, *stdin_args], prompt_text.encode("utf-8"), extra_env

    argv = [*backend_args, prompt_text]
    if suffix == ".ps1":
        ps_engine = os.environ.get("SWE_LOOP_PS_ENGINE") or shutil.which("pwsh") or shutil.which("powershell.exe") or "powershell.exe"
        if Path(ps_engine).name.lower() == "powershell.exe":
            # Windows PowerShell 5.1's -File parser rejects a standalone '-'.
            extra_env["SWE_LOOP_SHIM_INVOCATION"] = json.dumps([executable, *argv])
            shim = (
                "$invocation = ConvertFrom-Json -InputObject $env:SWE_LOOP_SHIM_INVOCATION; "
                "Remove-Item Env:SWE_LOOP_SHIM_INVOCATION; "
                "$backend = $invocation[0]; "
                "$forward = @($invocation | Select-Object -Skip 1); "
                "& $backend @forward; "
                "if (!$?) { if ($LASTEXITCODE) { exit $LASTEXITCODE }; exit 1 }"
            )
            return [ps_engine, "-NoProfile", "-Command", shim], None, extra_env
        return [ps_engine, "-NoProfile", "-File", executable, *argv], None, extra_env

    if os.name == "nt" and (suffix == ".sh" or (suffix not in (".exe", ".com", ".cmd", ".bat") and is_shebang_script(path))):
        bash_exe = os.environ.get("SWE_LOOP_BASH_EXE") or shutil.which("bash") or "bash"
        return [bash_exe, path.as_posix(), *argv], None, extra_env

    return [executable, *argv], None, extra_env


def kill_process_tree(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill.exe", "/PID", str(proc.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    else:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
            proc.wait(timeout=3)
        except (ProcessLookupError, subprocess.TimeoutExpired):
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
    if proc.poll() is None:
        try:
            proc.kill()
        except OSError:
            pass
    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        pass


class CheckResult(NamedTuple):
    exit_code: int
    metric: str
    summary: str = ""


class LoopInterrupted(BaseException):
    def __init__(self, exit_code: int) -> None:
        super().__init__(exit_code)
        self.exit_code = exit_code


def write_text_atomic(path: Path, content: str) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        tmp.write_text(content, encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass


def run_check(
    check_cmd: str,
    checkout: Path,
    env: dict[str, str],
    timeout_s: int = DEFAULT_CHECK_TIMEOUT_S,
    log_path: Path | None = None,
) -> CheckResult:
    ps_engine = os.environ.get("SWE_LOOP_PS_ENGINE")
    bash_exe = os.environ.get("SWE_LOOP_BASH_EXE")
    if ps_engine:
        cmd: list[str] | str = [ps_engine, "-NoProfile", "-Command", check_cmd]
        use_shell = False
    elif bash_exe:
        cmd = [bash_exe, "-c", check_cmd]
        use_shell = False
    else:
        cmd = check_cmd
        use_shell = True

    proc = subprocess.Popen(
        cmd,
        cwd=str(checkout),
        env=env,
        shell=use_shell,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=(os.name != "nt"),
    )
    try:
        stdout_bytes, _ = proc.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        kill_process_tree(proc)
        if proc.stdout is not None:
            try:
                proc.stdout.close()
            except OSError:
                pass
        if log_path is not None:
            write_text_atomic(log_path, f"[swe-loop] check_timeout({timeout_s}s)\n")
        return CheckResult(124, f"check_timeout({timeout_s}s)")
    except (KeyboardInterrupt, LoopInterrupted):
        kill_process_tree(proc)
        if proc.stdout is not None:
            try:
                proc.stdout.close()
            except OSError:
                pass
        raise

    output = (stdout_bytes or b"").decode("utf-8", errors="replace")
    if log_path is not None:
        write_text_atomic(log_path, output)
    metric = ""
    summary = ""
    last_nonempty = ""
    for line in output.splitlines():
        trimmed = line.strip()
        if trimmed:
            if trimmed.startswith("SWE_LOOP_CHECK_SUMMARY="):
                summary = trimmed[len("SWE_LOOP_CHECK_SUMMARY="):].strip()
            else:
                last_nonempty = trimmed
                if trimmed.startswith("SWE_LOOP_METRIC="):
                    metric = trimmed[len("SWE_LOOP_METRIC="):].strip()
    if not metric:
        metric = last_nonempty
    return CheckResult(proc.returncode, metric[:200], summary[:200])


def make_claude_hook_settings(hook_py: Path) -> Path:
    handler = {
        "type": "command",
        "command": sys.executable,
        "args": ["-B", str(hook_py), "handle", "--backend", "claude"],
        "timeout": 5,
    }
    config = {
        "hooks": {
            "UserPromptSubmit": [{"hooks": [handler]}],
            "PreToolUse": [{"matcher": "Bash|PowerShell|Edit|Write|MultiEdit", "hooks": [handler]}],
            "PostToolUse": [{"matcher": "Bash|PowerShell|Edit|Write|MultiEdit", "hooks": [handler]}],
            "PostToolUseFailure": [{"matcher": "Bash|PowerShell|Edit|Write|MultiEdit", "hooks": [handler]}],
            "Stop": [{"hooks": [handler]}],
        }
    }
    fd, path_str = tempfile.mkstemp(prefix="swe-loop-claude-settings-", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        json.dump(config, stream, indent=2)
    return Path(path_str)


def write_ledger(ledger_path: Path, entry: dict[str, object]) -> None:
    with ledger_path.open("a", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(entry, ensure_ascii=False) + "\n")
        stream.flush()


def read_last_check(ledger_path: Path) -> CheckResult | None:
    last_check: CheckResult | None = None
    try:
        with ledger_path.open(encoding="utf-8", errors="replace") as stream:
            for line in stream:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(entry, dict):
                    continue
                exit_code = entry.get("check_exit")
                metric = entry.get("check_metric")
                summary = entry.get("check_summary")
                if type(exit_code) is int and isinstance(metric, str):
                    last_check = CheckResult(exit_code, metric, summary if isinstance(summary, str) else "")
    except FileNotFoundError:
        pass
    return last_check


def main() -> int:
    raw_env = os.environ.pop("SWE_LOOP_RAW_ARGS", None)
    if raw_env is not None:
        parsed = json.loads(raw_env)
        raw_list = parsed.get("argv", []) if isinstance(parsed, dict) else parsed
        if not isinstance(raw_list, list):
            raw_list = [raw_list]
        argv = ["" if x is None else str(x) for x in raw_list]
    else:
        argv = sys.argv[1:]

    if len(argv) < 3 or not POS_INT_RE.match(argv[1]):
        usage()

    task_arg = argv[0]
    budget = int(argv[1])
    agent = argv[2]
    backend_args = list(argv[3:])

    not_before = parse_positive_int("SWE_LOOP_NOT_BEFORE", EPOCH_RE)
    deadline = parse_positive_int("SWE_LOOP_DEADLINE", EPOCH_RE)
    if not_before is not None and deadline is not None and not_before >= deadline:
        eprint("[swe-loop] invalid launch window: use ordered positive Unix seconds")
        return 2

    iter_timeout = parse_positive_int("SWE_LOOP_ITER_TIMEOUT_S")
    early_exit_warn_s = parse_positive_int("SWE_LOOP_EARLY_EXIT_WARN_S")
    check_timeout = parse_positive_int("SWE_LOOP_CHECK_TIMEOUT_S") or DEFAULT_CHECK_TIMEOUT_S
    max_stall = parse_positive_int("SWE_LOOP_MAX_STALL")
    check_cmd = os.environ.get("SWE_LOOP_CHECK_CMD", "")
    stop_on_pass_raw = os.environ.get("SWE_LOOP_STOP_ON_CHECK_PASS", "")
    if stop_on_pass_raw not in ("", "0", "1"):
        eprint("[swe-loop] invalid SWE_LOOP_STOP_ON_CHECK_PASS: use 0 or 1")
        return 2
    stop_on_check_pass = stop_on_pass_raw != "0"

    shared_dir = Path(__file__).resolve().parent
    checkout = shared_dir.parent
    task = resolve_task(task_arg, shared_dir, checkout)

    family = detect_family(agent)
    first = backend_args[0] if backend_args else ""
    yolo: str | None = None
    if family and first == "--yolo":
        if family == "codex":
            yolo = "--yolo"
        elif family == "claude":
            yolo = "--dangerously-skip-permissions"
        else:
            usage()
        backend_args = backend_args[1:]
        first = backend_args[0] if backend_args else ""
        if (first.startswith("-") and len(first) > 1 and first != "--") or (
            family == "codex" and first in ("exec", "e")
        ):
            usage()

    shorthand = False
    raw_mode = False
    if family and first == "--raw":
        raw_mode = True
        backend_args = backend_args[1:]
    elif family and (not (first.startswith("-") and len(first) > 1) or first == "--") and not (
        family == "codex" and first in ("exec", "e")
    ):
        shorthand = True
        sep = backend_args.index("--") if "--" in backend_args else len(backend_args)
        if sep > 2:
            usage()
        model = backend_args[0] if sep >= 1 else ""
        effort = backend_args[1] if sep >= 2 else ""
        if effort and not EFFORT_RE.match(effort):
            usage()
        extra = backend_args[sep + 1:] if sep < len(backend_args) else []
        mapped: list[str] = []
        if family == "codex":
            mapped.append("exec")
        if yolo:
            mapped.append(yolo)
        if model and model != "-":
            mapped.extend(["--model", model])
        if effort:
            if family == "codex":
                mapped.extend(["-c", f"model_reasoning_effort={effort}"])
            elif family == "claude":
                mapped.extend(["--effort", effort])
            elif family == "copilot":
                mapped.extend(["--reasoning-effort", effort])
        mapped.extend(extra)
        if family != "codex":
            mapped.append("-p")
        backend_args = mapped

    # Auto-wire Claude Code hooks when hook.py is installed beside loop.py.
    claude_settings_tmp: Path | None = None
    hook_py = shared_dir / "hook.py"
    if (
        family == "claude"
        and not raw_mode
        and os.environ.get("SWE_LOOP_DISABLE_HOOKS") != "1"
        and "--settings" not in backend_args
        and hook_py.is_file()
    ):
        claude_settings_tmp = make_claude_hook_settings(hook_py)
        if backend_args and backend_args[-1] == "-p":
            backend_args = [*backend_args[:-1], "--settings", str(claude_settings_tmp), "-p"]
        else:
            backend_args = [*backend_args, "--settings", str(claude_settings_tmp)]

    stop_file = task / "STOP.md"
    ledger_path = task / "ledger.jsonl"
    check_log_path = task / "scratch" / "last-check.log"
    last_check: CheckResult | None = None
    previous_failure: tuple[int, str] | None = None
    stall_count = 0
    prev_sigterm = None
    sigterm_installed = False

    if hasattr(signal, "SIGTERM"):
        def _handle_sigterm(_signum: int, _frame: object) -> None:
            signal.signal(signal.SIGTERM, signal.SIG_DFL)
            raise LoopInterrupted(143)

        try:
            prev_sigterm = signal.signal(signal.SIGTERM, _handle_sigterm)
            sigterm_installed = True
        except (OSError, ValueError):
            sigterm_installed = False

    try:
        for i in range(1, budget + 1):
            if stop_file.exists():
                eprint(f"[swe-loop] batch used={i - 1}/{budget} reason=stop_file")
                return 0
            if i == 1 and check_cmd:
                recorded_check = read_last_check(ledger_path)
                # A reopened task may have new instructions or checks since it passed.
                if recorded_check is not None and recorded_check.exit_code != 0:
                    last_check = recorded_check

            protocol = task / "loop.md" if (task / "loop.md").is_file() else shared_dir / "loop.md"
            if not protocol.is_file():
                eprint(f"[swe-loop] protocol not found: {protocol}")
                return 1
            protocol_text = protocol.read_text(encoding="utf-8")

            header_lines = [f"Task workspace: {task}", f"Shared workspace: {shared_dir}"]
            if last_check is not None:
                detail = f"summary={last_check.summary}" if last_check.summary else f"metric={last_check.metric}"
                header_lines.append(f"Check status: last_exit={last_check.exit_code} {detail}")
            prompt_text = "\n".join(header_lines) + "\n\n" + protocol_text

            now = int(time.time())
            if not_before is not None and now < not_before:
                eprint(f"[swe-loop] batch used={i - 1}/{budget} reason=before_window")
                return 0
            if deadline is not None and now >= deadline:
                eprint(f"[swe-loop] batch used={i - 1}/{budget} reason=window_closed")
                return 0

            executable = resolve_executable(agent)
            eprint(f"[swe-loop] invocation {i}/{budget} started_epoch={now}")

            journal_dir = Path(tempfile.mkdtemp(prefix="swe-loop-journal-"))
            session_env = {key: value for key, value in os.environ.items() if key not in RUNNER_ONLY_ENV}
            session_env.update({
                "SWE_LOOP_TASK_DIR": str(task),
                "SWE_LOOP_SHARED_DIR": str(shared_dir),
                "SWE_LOOP_SESSION_STARTED": str(now),
                "SWE_LOOP_JOURNAL_DIR": str(journal_dir),
            })

            cmd, stdin_bytes, extra_env = build_command(executable, family, shorthand, backend_args, prompt_text)
            child_env = dict(session_env, **extra_env)

            start_mono = time.monotonic()
            timed_out = False
            interrupted_code: int | None = None
            code = 0
            try:
                proc = subprocess.Popen(
                    cmd,
                    cwd=str(checkout),
                    env=child_env,
                    stdin=subprocess.PIPE if stdin_bytes is not None else None,
                    start_new_session=(os.name != "nt"),
                )
                try:
                    if stdin_bytes is not None and proc.stdin is not None:
                        try:
                            proc.stdin.write(stdin_bytes)
                            proc.stdin.close()
                        except BrokenPipeError:
                            pass
                    code = proc.wait(timeout=iter_timeout)
                except subprocess.TimeoutExpired:
                    timed_out = True
                    kill_process_tree(proc)
                    code = 124
                except (KeyboardInterrupt, LoopInterrupted) as exc:
                    interrupted_code = exc.exit_code if isinstance(exc, LoopInterrupted) else 130
                    kill_process_tree(proc)
                    code = interrupted_code

                elapsed = int(time.monotonic() - start_mono)
                eprint(f"[swe-loop] result invocation={i}/{budget} exit={code} elapsed_s={elapsed}")
                stop_present = stop_file.exists()

                entry: dict[str, object] = {
                    "started_epoch": now,
                    "invocation": i,
                    "exit": code,
                    "elapsed_s": elapsed,
                    "stop_file": stop_present,
                }
                stats_file = journal_dir / "stats.json"
                if stats_file.is_file():
                    try:
                        stats = json.loads(stats_file.read_text(encoding="utf-8"))
                        if isinstance(stats.get("tool_calls"), int):
                            entry["tool_calls"] = stats["tool_calls"]
                        for stat_key in ("hook_blocks", "hook_notices", "stop_bounces"):
                            val = stats.get(stat_key)
                            if isinstance(val, int) and val > 0:
                                entry[stat_key] = val
                    except (OSError, ValueError):
                        pass
            finally:
                shutil.rmtree(journal_dir, ignore_errors=True)

            if interrupted_code is not None:
                entry["reason"] = "interrupted"
                write_ledger(ledger_path, entry)
                eprint(f"[swe-loop] batch used={i}/{budget} reason=interrupted")
                return interrupted_code

            if timed_out:
                entry["reason"] = "iter_timeout"
                write_ledger(ledger_path, entry)
                eprint(f"[swe-loop] batch used={i}/{budget} reason=iter_timeout")
                return 124

            if code != 0:
                if stop_present:
                    eprint("[swe-loop] stop_file present_after_backend_error=true")
                entry["reason"] = "backend_error"
                write_ledger(ledger_path, entry)
                eprint(f"[swe-loop] batch used={i}/{budget} reason=backend_error")
                return code

            check_exit: int | None = None
            if check_cmd:
                check_env = dict(session_env, SWE_LOOP_ITER=str(i))
                check_env.pop("SWE_LOOP_JOURNAL_DIR", None)
                try:
                    last_check = run_check(
                        check_cmd,
                        checkout,
                        check_env,
                        timeout_s=check_timeout,
                        log_path=check_log_path,
                    )
                except (KeyboardInterrupt, LoopInterrupted) as exc:
                    interrupted_code = exc.exit_code if isinstance(exc, LoopInterrupted) else 130
                    entry["check_exit"] = interrupted_code
                    entry["check_metric"] = "check_interrupted"
                    entry["stop_file"] = stop_present or stop_file.exists()
                    entry["reason"] = "interrupted"
                    write_ledger(ledger_path, entry)
                    eprint(f"[swe-loop] batch used={i}/{budget} reason=interrupted")
                    return interrupted_code
                check_exit, metric, summary = last_check
                eprint(f"[swe-loop] check invocation={i}/{budget} exit={check_exit} metric={metric}")
                entry["check_exit"] = check_exit
                entry["check_metric"] = metric
                if summary:
                    entry["check_summary"] = summary
                stop_present = stop_present or stop_file.exists()
                entry["stop_file"] = stop_present

            if early_exit_warn_s and elapsed < early_exit_warn_s and not stop_present and check_exit != 0:
                eprint(
                    f"[swe-loop] warning=short_session invocation={i}/{budget} "
                    f"exit={code} elapsed_s={elapsed} warn_below_s={early_exit_warn_s}"
                )

            if check_exit is not None:
                if stop_present:
                    write_ledger(ledger_path, entry)
                elif check_exit == 0:
                    previous_failure = None
                    stall_count = 0
                    if stop_on_check_pass:
                        stop_file.write_text(
                            f"# Stopped by swe-loop: check_passed\n\n"
                            f"SWE_LOOP_CHECK_CMD exited 0.\n"
                            f"Metric: {metric}\n\n"
                            f"Review artifacts independently before accepting or resuming.\n",
                            encoding="utf-8",
                        )
                        entry["stop_file"] = True
                        entry["reason"] = "check_passed"
                        write_ledger(ledger_path, entry)
                        eprint(f"[swe-loop] batch used={i}/{budget} reason=check_passed")
                        return 0
                    write_ledger(ledger_path, entry)
                else:
                    failure = (check_exit, metric)
                    if failure == previous_failure:
                        stall_count += 1
                        eprint(
                            f"[swe-loop] warning=repeated_check_failure invocation={i}/{budget} "
                            f"exit={check_exit} metric={metric}"
                        )
                    else:
                        stall_count = 0
                    previous_failure = failure
                    if max_stall and stall_count >= max_stall:
                        stop_file.write_text(
                            "# Stopped by swe-loop: stalled\n\n"
                            "Consecutive external checks returned the same failure "
                            f"(exit={check_exit}, metric={metric}).\n\n"
                            f"Inspect progress, ledger.jsonl, and instructions before resuming or adjusting scope.\n",
                            encoding="utf-8",
                        )
                        entry["stop_file"] = True
                        entry["reason"] = "stalled"
                        write_ledger(ledger_path, entry)
                        eprint(f"[swe-loop] batch used={i}/{budget} reason=stalled")
                        return 0
                    write_ledger(ledger_path, entry)
            else:
                write_ledger(ledger_path, entry)

        final_reason = "stop_file" if stop_file.exists() else "budget"
        eprint(f"[swe-loop] batch used={budget}/{budget} reason={final_reason}")
        return 0
    finally:
        if sigterm_installed and prev_sigterm is not None:
            try:
                signal.signal(signal.SIGTERM, prev_sigterm)
            except (OSError, ValueError):
                pass
        if claude_settings_tmp is not None:
            try:
                claude_settings_tmp.unlink(missing_ok=True)
            except OSError:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
