#!/usr/bin/env python3
"""Cross-platform execution loop for swe-loop (Python 3.10+, stdlib only)."""

from __future__ import annotations

import contextlib
import hashlib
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
from typing import Callable, Iterator, NamedTuple


USAGE = (
    "Usage: python -B loop.py [--timeout SECONDS] TASK N AGENT [--yolo] [MODEL [EFFORT]] [-- ARG ...]\n"
    "       python -B loop.py [--timeout SECONDS] TASK N AGENT --raw ARG ...\n"
    "       (or via loop.sh / loop.ps1)"
)
POS_INT_RE = re.compile(r"^[1-9][0-9]*$")
EFFORT_RE = re.compile(r"^[a-z][a-z0-9_-]*$")
FAMILY_RE = re.compile(r"(?:^|-)(codex|claude|copilot)$")
STOP_STATUS_RE = re.compile(r"^\s*(?:\*\*)?status(?:\*\*)?\s*:\s*([a-z0-9_-]+)\b", re.IGNORECASE)
VERDICT_RE = re.compile(
    r"^\s*(?:[#>*_` -]*)(?:\*\*)?verdict(?:\*\*)?\s*:\s*(accept|reject|escalate)\b",
    re.IGNORECASE,
)
MAX_STOP_REJECTS = 2
MAX_BLOCKED_REJECTS = 1
BLOCKED_VERIFY_TIMEOUT_S = 300
HEARTBEAT_INTERVAL_S = 300.0
HOOK_ENV_VARS = {
    "SWE_LOOP_TASK_DIR",
    "SWE_LOOP_SHARED_DIR",
    "SWE_LOOP_SESSION_STARTED",
    "SWE_LOOP_JOURNAL_DIR",
    "SWE_LOOP_HOOK_BYPASS",
}
RUNNER_ONLY_ENV = {
    "SWE_LOOP_BASH_EXE",
    "SWE_LOOP_BUDGET",
    "SWE_LOOP_ITER",
    "SWE_LOOP_PS_ENGINE",
}


class TaskLockedError(RuntimeError):
    pass


class RunResult(NamedTuple):
    exit_code: int
    elapsed_s: int
    timed_out: bool
    interrupted_code: int | None


class StopAction(NamedTuple):
    outcome: str  # "continue" | "stop" | "interrupted"
    exit_code: int = 0
    feedback: str | None = None


class LoopInterrupted(BaseException):
    def __init__(self, exit_code: int) -> None:
        super().__init__(exit_code)
        self.exit_code = exit_code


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


def parse_leading_options(argv: list[str]) -> tuple[int | None, list[str]]:
    """Parse optional leading [--timeout SECONDS] before TASK."""
    iter_timeout: int | None = None
    idx = 0
    while idx < len(argv):
        arg = argv[idx]
        if arg == "--timeout":
            if idx + 1 >= len(argv) or not POS_INT_RE.match(argv[idx + 1]):
                eprint(f"[swe-loop] invalid --timeout: {argv[idx + 1] if idx + 1 < len(argv) else ''}")
                raise SystemExit(2)
            iter_timeout = int(argv[idx + 1])
            idx += 2
        elif arg.startswith("--timeout="):
            raw = arg[len("--timeout="):]
            if not POS_INT_RE.match(raw):
                eprint(f"[swe-loop] invalid --timeout: {raw}")
                raise SystemExit(2)
            iter_timeout = int(raw)
            idx += 1
        else:
            break
    return iter_timeout, argv[idx:]


def resolve_task(task_arg: str, shared_dir: Path, checkout: Path) -> Path:
    for candidate in (Path(task_arg), shared_dir / task_arg):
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


def parse_backend_args(agent: str, raw_args: list[str]) -> tuple[str | None, bool, bool, list[str]]:
    """Parse shorthand/--yolo/--raw backend args into (family, shorthand, raw_mode, mapped_args)."""
    family = detect_family(agent)
    backend_args = list(raw_args)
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

    if family and first == "--raw":
        return family, False, True, backend_args[1:]

    if family and (not (first.startswith("-") and len(first) > 1) or first == "--") and not (
        family == "codex" and first in ("exec", "e")
    ):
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
        if model and model not in ("-", "default"):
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
        return family, True, False, mapped

    return family, False, False, backend_args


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


@contextlib.contextmanager
def task_lock(lock_path: Path) -> Iterator[None]:
    """Non-blocking advisory lock per task, released by the OS on process exit."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+b") as stream:
        stream.seek(0, os.SEEK_END)
        if stream.tell() == 0:
            stream.write(b"0")
            stream.flush()
        locked = False
        try:
            stream.seek(0)
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
            except OSError as exc:
                raise TaskLockedError(f"Task lock busy: {lock_path}") from exc
            yield
        finally:
            if locked:
                try:
                    stream.seek(0)
                    if os.name == "nt":
                        import msvcrt
                        msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
                except OSError:
                    pass


def kill_process_tree(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill.exe", "/PID", str(proc.pid), "/T", "/F"],
            stdin=subprocess.DEVNULL,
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


def write_text_atomic(path: Path, content: str) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        tmp.write_text(content, encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass


def read_journal_stats(journal_dir: Path | None) -> dict[str, object]:
    if journal_dir is None:
        return {}
    stats_file = journal_dir / "stats.json"
    if not stats_file.is_file():
        return {}
    try:
        data = json.loads(stats_file.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_status(status_path: Path, payload: dict[str, object]) -> None:
    write_text_atomic(status_path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def run_agent_subprocess(
    cmd: list[str],
    checkout: Path,
    env: dict[str, str],
    stdin_bytes: bytes | None,
    timeout_s: int | None,
    heartbeat_s: float = HEARTBEAT_INTERVAL_S,
    heartbeat_cb: Callable[[int], None] | None = None,
) -> RunResult:
    """Run an agent CLI without inheriting an open parent stdin pipe."""
    start_mono = time.monotonic()
    timed_out = False
    interrupted_code: int | None = None
    code = 0

    with contextlib.ExitStack() as stack:
        if stdin_bytes is not None:
            stdin_handle = stack.enter_context(tempfile.TemporaryFile())
            stdin_handle.write(stdin_bytes)
            stdin_handle.flush()
            stdin_handle.seek(0)
            stdin_arg: object = stdin_handle
        else:
            stdin_arg = subprocess.DEVNULL

        proc = subprocess.Popen(
            cmd,
            cwd=str(checkout),
            env=env,
            stdin=stdin_arg,  # type: ignore[arg-type]
            start_new_session=(os.name != "nt"),
        )
        try:
            if heartbeat_cb is None or heartbeat_s <= 0:
                code = proc.wait(timeout=timeout_s)
            else:
                deadline = (start_mono + timeout_s) if timeout_s is not None else None
                while True:
                    wait_for: float = heartbeat_s
                    if deadline is not None:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise subprocess.TimeoutExpired(cmd, timeout_s or 0)
                        wait_for = min(wait_for, remaining)
                    try:
                        code = proc.wait(timeout=wait_for)
                        break
                    except subprocess.TimeoutExpired:
                        now_mono = time.monotonic()
                        if deadline is not None and now_mono >= deadline:
                            raise
                        heartbeat_cb(int(now_mono - start_mono))
        except subprocess.TimeoutExpired:
            timed_out = True
            kill_process_tree(proc)
            code = 124
        except (KeyboardInterrupt, LoopInterrupted) as exc:
            interrupted_code = exc.exit_code if isinstance(exc, LoopInterrupted) else 130
            kill_process_tree(proc)
            code = interrupted_code

    return RunResult(code, int(time.monotonic() - start_mono), timed_out, interrupted_code)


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


def resolve_verify_protocol(task: Path, shared_dir: Path) -> Path | None:
    for candidate in (task / "verify.md", shared_dir / "verify.md"):
        if candidate.is_file():
            return candidate
    return None


def should_verify_stop(
    stop_file: Path,
    stop_guard_blocks: int,
    executor_stop_writes: int = 0,
) -> tuple[bool, str]:
    """Fail-closed classification: verify executor-claimed completions, never skip Status: done."""
    try:
        text = stop_file.read_text(encoding="utf-8", errors="replace")[:2048]
    except OSError:
        return False, "unreadable_stop"
    nonempty = [line.strip() for line in text.splitlines() if line.strip()]
    if not nonempty:
        return False, "empty_stop"
    if nonempty[0].startswith("# Stopped by swe-loop:"):
        return False, "launcher_stop"
    for line in nonempty[:5]:
        match = STOP_STATUS_RE.match(line)
        if match:
            status = match.group(1).lower()
            if status in ("pause", "paused", "human", "human_pause", "abort", "aborted"):
                return False, f"status_{status}"
            if status == "blocked":
                return True, "status_blocked"
            if status in ("done", "complete", "completed", "ready"):
                return True, "status_done"
    if stop_guard_blocks > 0 and executor_stop_writes == 0:
        return False, "external_stop"
    return True, "claimed_done"


def parse_verify_verdict(report_path: Path) -> tuple[str | None, str]:
    if not report_path.is_file():
        return None, "missing_report"
    try:
        lines = [line.strip() for line in report_path.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]
    except OSError:
        return None, "unreadable_report"
    for idx, line in enumerate(lines[:10]):
        match = VERDICT_RE.match(line)
        if match:
            return match.group(1).lower(), (lines[idx + 1][:180] if idx + 1 < len(lines) else "")
    return None, "missing_verdict"


def git_tracked_fingerprint(checkout: Path) -> str | None:
    """Return a hash of HEAD + tracked modifications to detect unexpected code edits."""
    def _git(args: list[str]) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(
            ["git", *args],
            cwd=str(checkout),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )

    try:
        head = _git(["rev-parse", "HEAD"])
        if head.returncode != 0:
            return None
        status = _git(["status", "--porcelain", "-uno"])
        diff = _git(["diff"])
        cached = _git(["diff", "--cached"])
    except (OSError, subprocess.SubprocessError):
        return None
    h = hashlib.sha256()
    for part in (head.stdout, status.stdout, diff.stdout, cached.stdout):
        h.update(part or b"")
        h.update(b"\0")
    return h.hexdigest()


def archive_rejected_stop(stop_file: Path, task: Path, invocation: int, epoch: int) -> Path:
    archive = task / "logs" / f"rejected-stop-{invocation}-{epoch}.md"
    try:
        content = stop_file.read_text(encoding="utf-8", errors="replace")
    except OSError:
        content = ""
    write_text_atomic(archive, content)
    try:
        stop_file.unlink(missing_ok=True)
    except OSError:
        pass
    return archive


def handle_claimed_stop(
    *,
    invocation: int,
    budget: int,
    now: int,
    task: Path,
    shared_dir: Path,
    checkout: Path,
    stop_file: Path,
    ledger_path: Path,
    executable: str,
    family: str | None,
    shorthand: bool,
    verifier_backend_args: list[str],
    iter_timeout: int | None,
    stop_guard_blocks: int,
    executor_stop_writes: int,
    stop_rejects: int,
    blocked_rejects: int,
    entry: dict[str, object],
    status_path: Path,
) -> tuple[StopAction, int, int]:
    """Verify an executor-written STOP.md; return (action, stop_rejects, blocked_rejects)."""
    verify_protocol = resolve_verify_protocol(task, shared_dir)
    if verify_protocol is None:
        write_ledger(ledger_path, entry)
        return StopAction("continue"), stop_rejects, blocked_rejects

    do_verify, stop_kind = should_verify_stop(stop_file, stop_guard_blocks, executor_stop_writes)
    if not do_verify:
        eprint(f"[swe-loop] verify skipped invocation={invocation}/{budget} reason={stop_kind}")
        entry["reason"] = "stop_file"
        write_ledger(ledger_path, entry)
        eprint(f"[swe-loop] batch used={invocation}/{budget} reason=stop_file")
        return StopAction("stop", 0), stop_rejects, blocked_rejects

    is_blocked = stop_kind == "status_blocked"
    stop_claim = "blocked" if is_blocked else "done"
    verify_timeout = (
        min(iter_timeout, BLOCKED_VERIFY_TIMEOUT_S)
        if (is_blocked and iter_timeout is not None)
        else (BLOCKED_VERIFY_TIMEOUT_S if is_blocked else iter_timeout)
    )

    report_path = task / "logs" / f"verify-{invocation}-{now}.md"
    try:
        report_path.unlink(missing_ok=True)
    except OSError:
        pass
    verify_header = [
        "Verification role: verifier",
        f"Task workspace: {task}",
        f"Shared workspace: {shared_dir}",
        f"STOP file: {stop_file}",
        f"Stop claim: {stop_claim}",
        f"Report file: {report_path}",
    ]
    verify_prompt = "\n".join(verify_header) + "\n\n" + verify_protocol.read_text(encoding="utf-8")

    verifier_env = {
        key: value
        for key, value in os.environ.items()
        if key not in RUNNER_ONLY_ENV and key not in HOOK_ENV_VARS
    }
    verifier_env["SWE_LOOP_HOOK_BYPASS"] = "1"
    v_cmd, v_stdin_bytes, v_extra_env = build_command(
        executable, family, shorthand, verifier_backend_args, verify_prompt
    )

    v_started = int(time.time())
    eprint(f"[swe-loop] verify invocation={invocation}/{budget} claim={stop_claim} started_epoch={v_started}")

    def _update_verify_status(elapsed_s: int, emit_heartbeat: bool) -> None:
        write_status(status_path, {
            "state": "verifying",
            "stop_claim": stop_claim,
            "invocation": invocation,
            "budget": budget,
            "executor_started_epoch": now,
            "executor_exit": entry.get("exit"),
            "executor_elapsed_s": entry.get("elapsed_s"),
            "executor_tool_calls": entry.get("tool_calls"),
            "verify_started_epoch": v_started,
            "verify_elapsed_s": elapsed_s,
            "updated_epoch": int(time.time()),
        })
        if emit_heartbeat:
            eprint(f"[swe-loop] running role=verifier claim={stop_claim} invocation={invocation}/{budget} elapsed_s={elapsed_s}")

    _update_verify_status(0, False)
    git_before = git_tracked_fingerprint(checkout)
    v_res = run_agent_subprocess(
        v_cmd,
        checkout,
        dict(verifier_env, **v_extra_env),
        v_stdin_bytes,
        verify_timeout,
        heartbeat_cb=lambda elapsed_s: _update_verify_status(elapsed_s, True),
    )
    if v_res.interrupted_code is not None:
        entry["verify_exit"] = v_res.exit_code
        entry["verify_elapsed_s"] = v_res.elapsed_s
        entry["reason"] = "interrupted"
        write_ledger(ledger_path, entry)
        eprint(f"[swe-loop] batch used={invocation}/{budget} reason=interrupted")
        return StopAction("interrupted", v_res.interrupted_code), stop_rejects, blocked_rejects

    git_after = git_tracked_fingerprint(checkout)
    dirty_worktree = git_before is not None and git_after is not None and git_before != git_after
    clean_verdict = False
    if v_res.timed_out:
        verdict, v_detail = "escalate", "verify_timeout"
    elif v_res.exit_code != 0:
        verdict, v_detail = "escalate", f"verify_exit_{v_res.exit_code}"
    elif dirty_worktree:
        verdict, v_detail = "escalate", "verify_modified_worktree"
        entry["verify_dirty_worktree"] = True
        eprint(f"[swe-loop] warning=verifier_modified_worktree invocation={invocation}/{budget}")
    else:
        parsed, v_detail = parse_verify_verdict(report_path)
        clean_verdict = parsed is not None
        verdict = parsed or "escalate"

    entry["verify_claim"] = stop_claim
    entry["verify_verdict"] = verdict
    entry["verify_exit"] = v_res.exit_code
    entry["verify_elapsed_s"] = v_res.elapsed_s
    if report_path.is_file():
        entry["verify_report"] = str(report_path)
    eprint(
        f"[swe-loop] verify invocation={invocation}/{budget} claim={stop_claim} exit={v_res.exit_code} "
        f"elapsed_s={v_res.elapsed_s} verdict={verdict}"
    )

    if is_blocked:
        if verdict == "reject":
            blocked_rejects += 1
            if blocked_rejects > MAX_BLOCKED_REJECTS:
                entry["reason"] = "verify_blocked_reject_limit"
                write_ledger(ledger_path, entry)
                eprint(f"[swe-loop] batch used={invocation}/{budget} reason=verify_blocked_reject_limit")
                return StopAction("stop", 0), stop_rejects, blocked_rejects
            archive_rejected_stop(stop_file, task, invocation, now)
            entry["stop_file"] = False
            write_ledger(ledger_path, entry)
            summary_hint = f" ({v_detail})" if v_detail else ""
            feedback = (
                f"Verification feedback: previous blocked STOP.md was rejected by verifier{summary_hint}; "
                f"read {report_path} and apply the suggested workaround to continue."
            )
            return StopAction("continue", 0, feedback), stop_rejects, blocked_rejects

        # Defense in depth: on a blocked stop, both ESCALATE and an accidental ACCEPT confirm
        # the blocker (never verified_done); errors/timeouts/dirty tree fail closed as verify_escalated.
        reason = "verified_blocked" if clean_verdict else "verify_escalated"
        entry["reason"] = reason
        write_ledger(ledger_path, entry)
        eprint(f"[swe-loop] batch used={invocation}/{budget} reason={reason}")
        return StopAction("stop", 0), stop_rejects, blocked_rejects

    if verdict == "accept":
        entry["reason"] = "verified_done"
        write_ledger(ledger_path, entry)
        eprint(f"[swe-loop] batch used={invocation}/{budget} reason=verified_done")
        return StopAction("stop", 0), stop_rejects, blocked_rejects

    if verdict == "reject":
        stop_rejects += 1
        if stop_rejects > MAX_STOP_REJECTS:
            entry["reason"] = "verify_reject_limit"
            write_ledger(ledger_path, entry)
            eprint(f"[swe-loop] batch used={invocation}/{budget} reason=verify_reject_limit")
            return StopAction("stop", 0), stop_rejects, blocked_rejects
        archive_rejected_stop(stop_file, task, invocation, now)
        entry["stop_file"] = False
        write_ledger(ledger_path, entry)
        summary_hint = f" ({v_detail})" if v_detail else ""
        feedback = (
            f"Verification feedback: previous STOP.md was rejected by verifier{summary_hint}; "
            f"read {report_path} and fix all reported gaps before stopping again."
        )
        return StopAction("continue", 0, feedback), stop_rejects, blocked_rejects

    entry["reason"] = "verify_escalated"
    write_ledger(ledger_path, entry)
    eprint(f"[swe-loop] batch used={invocation}/{budget} reason=verify_escalated")
    return StopAction("stop", 0), stop_rejects, blocked_rejects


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

    iter_timeout, argv = parse_leading_options(argv)
    if len(argv) < 3 or not POS_INT_RE.match(argv[1]):
        usage()

    task_arg, budget, agent = argv[0], int(argv[1]), argv[2]

    shared_dir = Path(__file__).resolve().parent
    checkout = shared_dir.parent
    task = resolve_task(task_arg, shared_dir, checkout)

    family, shorthand, raw_mode, backend_args = parse_backend_args(agent, argv[3:])
    verifier_backend_args = list(backend_args)
    executor_backend_args = list(backend_args)

    claude_settings_tmp: Path | None = None
    hook_py = shared_dir / "hook.py"
    if (
        family == "claude"
        and not raw_mode
        and "--settings" not in executor_backend_args
        and hook_py.is_file()
    ):
        claude_settings_tmp = make_claude_hook_settings(hook_py)
        if executor_backend_args and executor_backend_args[-1] == "-p":
            executor_backend_args = [*executor_backend_args[:-1], "--settings", str(claude_settings_tmp), "-p"]
        else:
            executor_backend_args = [*executor_backend_args, "--settings", str(claude_settings_tmp)]

    stop_file = task / "STOP.md"
    ledger_path = task / "ledger.jsonl"
    lock_path = task / "logs" / ".runner.lock"
    status_path = task / "logs" / "status.json"
    last_verify_feedback: str | None = None
    last_session_notice: str | None = None
    stop_rejects = 0
    blocked_rejects = 0
    final_batch_reason = "done"
    final_invocation = 0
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
        try:
            lock_cm = task_lock(lock_path)
            lock_cm.__enter__()
        except TaskLockedError:
            eprint(f"[swe-loop] another runner is already active for task: {task}")
            return 2

        try:
            for i in range(1, budget + 1):
                if stop_file.exists():
                    final_batch_reason = "stop_file"
                    final_invocation = i - 1
                    eprint(f"[swe-loop] batch used={i - 1}/{budget} reason=stop_file")
                    return 0

                protocol = task / "loop.md" if (task / "loop.md").is_file() else shared_dir / "loop.md"
                if not protocol.is_file():
                    final_batch_reason = "missing_protocol"
                    eprint(f"[swe-loop] protocol not found: {protocol}")
                    return 1

                header_lines = [f"Task workspace: {task}", f"Shared workspace: {shared_dir}"]
                if last_session_notice is not None:
                    header_lines.append(last_session_notice)
                    last_session_notice = None
                if last_verify_feedback is not None:
                    header_lines.append(last_verify_feedback)
                    last_verify_feedback = None
                prompt_text = "\n".join(header_lines) + "\n\n" + protocol.read_text(encoding="utf-8")

                now = int(time.time())
                final_invocation = i
                executable = resolve_executable(agent)
                eprint(f"[swe-loop] invocation {i}/{budget} started_epoch={now}")

                journal_dir = Path(tempfile.mkdtemp(prefix="swe-loop-journal-"))
                session_env = {key: value for key, value in os.environ.items() if key not in RUNNER_ONLY_ENV}
                session_env.pop("SWE_LOOP_HOOK_BYPASS", None)
                session_env.update({
                    "SWE_LOOP_TASK_DIR": str(task),
                    "SWE_LOOP_SHARED_DIR": str(shared_dir),
                    "SWE_LOOP_SESSION_STARTED": str(now),
                    "SWE_LOOP_JOURNAL_DIR": str(journal_dir),
                })

                def _update_exec_status(elapsed_s: int, emit_heartbeat: bool) -> None:
                    stats = read_journal_stats(journal_dir)
                    tool_calls = stats.get("tool_calls") if isinstance(stats.get("tool_calls"), int) else None
                    payload: dict[str, object] = {
                        "state": "running",
                        "invocation": i,
                        "budget": budget,
                        "started_epoch": now,
                        "elapsed_s": elapsed_s,
                        "updated_epoch": int(time.time()),
                    }
                    if tool_calls is not None:
                        payload["tool_calls"] = tool_calls
                    write_status(status_path, payload)
                    if emit_heartbeat:
                        tc = f" tool_calls={tool_calls}" if tool_calls is not None else ""
                        eprint(f"[swe-loop] running role=executor invocation={i}/{budget} elapsed_s={elapsed_s}{tc}")

                _update_exec_status(0, False)
                cmd, stdin_bytes, extra_env = build_command(
                    executable, family, shorthand, executor_backend_args, prompt_text
                )
                stop_guard_blocks = 0
                executor_stop_writes = 0
                try:
                    run_res = run_agent_subprocess(
                        cmd,
                        checkout,
                        dict(session_env, **extra_env),
                        stdin_bytes,
                        iter_timeout,
                        heartbeat_cb=lambda elapsed_s: _update_exec_status(elapsed_s, True),
                    )
                    code, elapsed = run_res.exit_code, run_res.elapsed_s
                    eprint(f"[swe-loop] result invocation={i}/{budget} exit={code} elapsed_s={elapsed}")
                    stop_present = stop_file.exists()
                    entry: dict[str, object] = {
                        "started_epoch": now,
                        "invocation": i,
                        "exit": code,
                        "elapsed_s": elapsed,
                        "stop_file": stop_present,
                    }
                    stats = read_journal_stats(journal_dir)
                    if isinstance(stats.get("tool_calls"), int):
                        entry["tool_calls"] = stats["tool_calls"]
                    for stat_key in ("hook_blocks", "hook_notices", "stop_bounces"):
                        val = stats.get(stat_key)
                        if isinstance(val, int) and val > 0:
                            entry[stat_key] = val
                    if isinstance(stats.get("stop_guard_blocks"), int):
                        stop_guard_blocks = stats["stop_guard_blocks"]
                    if isinstance(stats.get("executor_stop_writes"), int):
                        executor_stop_writes = stats["executor_stop_writes"]
                finally:
                    shutil.rmtree(journal_dir, ignore_errors=True)

                if run_res.interrupted_code is not None:
                    final_batch_reason = "interrupted"
                    entry["reason"] = "interrupted"
                    write_ledger(ledger_path, entry)
                    eprint(f"[swe-loop] batch used={i}/{budget} reason=interrupted")
                    return run_res.interrupted_code
                if run_res.timed_out:
                    entry["reason"] = "iter_timeout"
                    write_ledger(ledger_path, entry)
                    if stop_present or i >= budget:
                        final_batch_reason = "iter_timeout"
                        eprint(f"[swe-loop] batch used={i}/{budget} reason=iter_timeout")
                        return 124
                    eprint(
                        f"[swe-loop] timeout invocation={i}/{budget} elapsed_s={elapsed}; "
                        "continuing to next session"
                    )
                    last_session_notice = (
                        f"Previous session notice: invocation {i}/{budget} hit the per-session timeout "
                        f"({iter_timeout}s) and was terminated; inspect git status/diff, progress/, and logs/ "
                        "to continue from the current checkout state."
                    )
                    continue
                if code != 0:
                    if stop_present:
                        eprint("[swe-loop] stop_file present_after_backend_error=true")
                    final_batch_reason = "backend_error"
                    entry["reason"] = "backend_error"
                    write_ledger(ledger_path, entry)
                    eprint(f"[swe-loop] batch used={i}/{budget} reason=backend_error")
                    return code

                if stop_present:
                    action, stop_rejects, blocked_rejects = handle_claimed_stop(
                        invocation=i, budget=budget, now=now, task=task, shared_dir=shared_dir,
                        checkout=checkout, stop_file=stop_file, ledger_path=ledger_path,
                        executable=executable, family=family, shorthand=shorthand,
                        verifier_backend_args=verifier_backend_args, iter_timeout=iter_timeout,
                        stop_guard_blocks=stop_guard_blocks,
                        executor_stop_writes=executor_stop_writes,
                        stop_rejects=stop_rejects,
                        blocked_rejects=blocked_rejects,
                        entry=entry,
                        status_path=status_path,
                    )
                    if action.feedback is not None:
                        last_verify_feedback = action.feedback
                    if action.outcome != "continue":
                        final_batch_reason = str(entry.get("reason") or action.outcome)
                        return action.exit_code
                    continue

                write_ledger(ledger_path, entry)

            final_reason = "stop_file" if stop_file.exists() else "budget"
            final_batch_reason = final_reason
            eprint(f"[swe-loop] batch used={budget}/{budget} reason={final_reason}")
            return 0
        finally:
            write_status(status_path, {
                "state": "finished",
                "invocation": final_invocation,
                "budget": budget,
                "reason": final_batch_reason,
                "updated_epoch": int(time.time()),
            })
            lock_cm.__exit__(None, None, None)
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
