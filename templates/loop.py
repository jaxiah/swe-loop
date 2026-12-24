#!/usr/bin/env python3
"""Cross-platform execution loop for swe-loop (Python 3.10+, stdlib only)."""

from __future__ import annotations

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
DEFAULT_NOTIFY_TIMEOUT_S = 30
RUNNER_ONLY_ENV = {
    "SWE_LOOP_BASH_EXE",
    "SWE_LOOP_BUDGET",
    "SWE_LOOP_CHECK_CMD",
    "SWE_LOOP_CHECK_TIMEOUT_S",
    "SWE_LOOP_CODEX_EXE",
    "SWE_LOOP_CODEX_REMOTE",
    "SWE_LOOP_CODEX_THREAD",
    "SWE_LOOP_DEADLINE",
    "SWE_LOOP_DISABLE_HOOKS",
    "SWE_LOOP_EARLY_EXIT_WARN_S",
    "SWE_LOOP_ITER",
    "SWE_LOOP_ITER_TIMEOUT_S",
    "SWE_LOOP_MAX_STALL",
    "SWE_LOOP_NOT_BEFORE",
    "SWE_LOOP_NOTIFY_CMD",
    "SWE_LOOP_PS_ENGINE",
    "SWE_LOOP_STOP_ON_CHECK_PASS",
    "SWE_LOOP_TOTAL_BUDGET",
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


def count_ledger_invocations(ledger_path: Path) -> int:
    count = 0
    try:
        with ledger_path.open(encoding="utf-8", errors="replace") as stream:
            for line in stream:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if isinstance(entry, dict) and isinstance(entry.get("invocation"), int):
                    count += 1
    except FileNotFoundError:
        pass
    return count


def file_sha256(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return ""


def read_text_preview(path: Path, limit: int = 400) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "..."


def list_rel_files(directory: Path) -> list[str]:
    if not directory.is_dir():
        return []
    result: list[str] = []
    for path in directory.rglob("*"):
        if path.is_file():
            try:
                result.append(path.relative_to(directory).as_posix())
            except ValueError:
                pass
    return sorted(result)


def latest_file_in(directory: Path) -> Path | None:
    if not directory.is_dir():
        return None
    best: Path | None = None
    best_key: tuple[int, str] | None = None
    for path in directory.rglob("*"):
        if not path.is_file():
            continue
        try:
            key = (path.stat().st_mtime_ns, path.as_posix())
        except OSError:
            continue
        if best_key is None or key > best_key:
            best_key = key
            best = path
    return best


def resolve_codex_executable(explicit: str = "") -> str | None:
    if explicit:
        candidate = Path(explicit)
        if candidate.is_file():
            return str(candidate.resolve())
        found = shutil.which(explicit)
        if found:
            return str(Path(found).resolve())
        return None
    found = shutil.which("codex")
    if not found:
        return None
    resolved = Path(found).resolve()
    if os.name == "nt" and resolved.suffix.lower() in (".cmd", ".bat"):
        ps1_sibling = resolved.with_suffix(".ps1")
        if ps1_sibling.is_file():
            return str(ps1_sibling)
    return str(resolved)


def run_tool_command(
    executable: str,
    args: list[str],
    checkout: Path,
    env: dict[str, str],
    timeout_s: int = DEFAULT_NOTIFY_TIMEOUT_S,
) -> tuple[int, str]:
    path = Path(executable)
    suffix = path.suffix.lower()
    run_env = dict(env)
    if suffix == ".ps1":
        ps_engine = os.environ.get("SWE_LOOP_PS_ENGINE") or shutil.which("pwsh") or shutil.which("powershell.exe") or "powershell.exe"
        # Forward argv via JSON env so multiline messages never get mangled by Windows shells.
        run_env["SWE_LOOP_SHIM_INVOCATION"] = json.dumps([executable, *args])
        shim = (
            "$invocation = ConvertFrom-Json -InputObject $env:SWE_LOOP_SHIM_INVOCATION; "
            "Remove-Item Env:SWE_LOOP_SHIM_INVOCATION; "
            "$backend = $invocation[0]; "
            "$forward = @($invocation | Select-Object -Skip 1); "
            "& $backend @forward; "
            "if (!$?) { if ($LASTEXITCODE) { exit $LASTEXITCODE }; exit 1 }"
        )
        argv: list[str] = [ps_engine, "-NoProfile", "-Command", shim]
    elif os.name == "nt" and (suffix == ".sh" or (suffix not in (".exe", ".com", ".cmd", ".bat") and is_shebang_script(path))):
        bash_exe = os.environ.get("SWE_LOOP_BASH_EXE") or shutil.which("bash") or "bash"
        argv = [bash_exe, path.as_posix(), *args]
    else:
        argv = [executable, *args]

    proc = subprocess.Popen(
        argv,
        cwd=str(checkout),
        env=run_env,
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
        return 124, f"timeout({timeout_s}s)"
    output = (stdout_bytes or b"").decode("utf-8", errors="replace").strip()
    return proc.returncode, output[:400]


def dispatch_codex_queue(
    thread: str,
    message: str,
    checkout: Path,
    codex_exe: str = "",
    remote: str = "",
) -> dict[str, object]:
    executable = resolve_codex_executable(codex_exe)
    if not executable:
        return {"ok": False, "exit": 127, "detail": f"codex executable not found: {codex_exe or 'codex'}"}
    args = ["queue", "--thread", thread, "--message", message]
    if remote:
        args.extend(["--remote", remote])
    env = {k: v for k, v in os.environ.items() if k not in RUNNER_ONLY_ENV}
    rc, detail = run_tool_command(executable, args, checkout, env, timeout_s=DEFAULT_NOTIFY_TIMEOUT_S)
    return {"ok": rc == 0, "exit": rc, "detail": detail}


def dispatch_notify_cmd(
    notify_cmd: str,
    checkout: Path,
    extra_env: dict[str, str],
) -> dict[str, object]:
    env = {k: v for k, v in os.environ.items() if k not in RUNNER_ONLY_ENV}
    env.update(extra_env)
    ps_engine = os.environ.get("SWE_LOOP_PS_ENGINE")
    bash_exe = os.environ.get("SWE_LOOP_BASH_EXE")
    if ps_engine:
        cmd: list[str] | str = [ps_engine, "-NoProfile", "-Command", notify_cmd]
        use_shell = False
    elif bash_exe:
        cmd = [bash_exe, "-c", notify_cmd]
        use_shell = False
    else:
        cmd = notify_cmd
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
        stdout_bytes, _ = proc.communicate(timeout=DEFAULT_NOTIFY_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        kill_process_tree(proc)
        if proc.stdout is not None:
            try:
                proc.stdout.close()
            except OSError:
                pass
        return {"ok": False, "exit": 124, "detail": f"timeout({DEFAULT_NOTIFY_TIMEOUT_S}s)"}
    detail = (stdout_bytes or b"").decode("utf-8", errors="replace").strip()[:400]
    return {"ok": proc.returncode == 0, "exit": proc.returncode, "detail": detail}


def format_notification_message(payload: dict[str, object]) -> str:
    kind = str(payload["kind"])
    task_name = str(payload["task"])
    checkout = str(payload["checkout"])
    event_id = str(payload["event_id"])
    used = payload["batch_used"]
    batch_budget = payload["batch_budget"]
    reason = str(payload["reason"])
    total_spent = payload["total_spent"]
    total_budget = payload.get("total_budget")
    remaining = payload.get("remaining_budget")

    budget_part = f"used={used}/{batch_budget} reason={reason}"
    if total_budget is not None:
        budget_part += f" (total_spent={total_spent}/{total_budget} remaining={remaining})"
    else:
        budget_part += f" (total_spent={total_spent})"

    lines = [
        f"[swe-loop event: {kind}] task={task_name} checkout={checkout}",
        f"- Event ID: {event_id}",
        f"- Batch: {budget_part}",
    ]
    last_entry = payload.get("last_entry")
    if isinstance(last_entry, dict):
        parts = [f"exit={last_entry.get('exit')}", f"elapsed_s={last_entry.get('elapsed_s')}"]
        if isinstance(last_entry.get("tool_calls"), int):
            parts.append(f"tool_calls={last_entry['tool_calls']}")
        if "check_exit" in last_entry:
            parts.append(f"check_exit={last_entry['check_exit']}")
            if last_entry.get("check_summary"):
                parts.append(f"check_summary={last_entry['check_summary']}")
            elif last_entry.get("check_metric"):
                parts.append(f"check_metric={last_entry['check_metric']}")
        lines.append("- Last invocation: " + " ".join(parts))

    files = payload.get("files") if isinstance(payload.get("files"), dict) else {}
    open_q = payload.get("open_questions") or []
    new_q = payload.get("new_questions") or []
    lines.append("- Inspect:")
    if files.get("stop_file"):
        lines.append(f"  - STOP.md: {files['stop_file']}")
    if files.get("ledger"):
        lines.append(f"  - Ledger: {files['ledger']}")
    if files.get("latest_progress"):
        lines.append(f"  - Latest progress: {files['latest_progress']}")
    if files.get("last_check_log"):
        lines.append(f"  - Last check log: {files['last_check_log']}")
    q_line = ", ".join(open_q) if open_q else "none"
    if new_q:
        q_line += f" (new_in_batch: {', '.join(new_q)})"
    lines.append(f"  - Questions: {q_line}")

    preview = str(payload.get("stop_preview") or "").strip()
    if preview:
        indented = " | ".join(line.strip() for line in preview.splitlines() if line.strip())
        lines.append(f"- STOP.md preview: {indented[:400]}")

    if total_budget is not None and remaining == 0:
        resume_note = (
            "Total authorized budget is exhausted (remaining=0); keep the task parked "
            "and ask the human before any additional runs."
        )
    elif total_budget is not None:
        resume_note = (
            "Only if prior human authorization explicitly covers unattended continuation "
            f"within the remaining budget ({remaining}), append targeted instructions/<next>.md, "
            "confirm prior EP processes have exited, remove STOP.md, and resume with "
            f"SWE_LOOP_TOTAL_BUDGET={total_budget}."
        )
    else:
        resume_note = (
            "Keep the task parked unless prior human authorization explicitly covers unattended "
            "continuation within the remaining budget."
        )
    lines.append(
        "- Action: Independently verify original instructions/ ACs, diffs/artifacts, and runnable check evidence "
        "(do not rely solely on self-reported completion). Respect human pauses and unresolved authority decisions. "
        + resume_note
    )
    return "\n".join(lines)


def emit_batch_notification(
    *,
    task: Path,
    shared_dir: Path,
    checkout: Path,
    reason: str,
    batch_used: int,
    batch_budget: int,
    total_budget: int | None,
    last_entry: dict[str, object] | None,
    initial_questions: list[str],
    codex_thread: str,
    codex_exe: str,
    codex_remote: str,
    notify_cmd: str,
) -> None:
    if not codex_thread and not notify_cmd:
        return
    if reason in ("interrupted", "before_window"):
        return

    stop_file = task / "STOP.md"
    ledger_path = task / "ledger.jsonl"
    check_log_path = task / "scratch" / "last-check.log"
    event_path = task / "scratch" / "last-event.json"

    stop_present = stop_file.exists()
    stop_sha = file_sha256(stop_file) if stop_present else ""
    open_questions = list_rel_files(task / "questions")
    initial_set = set(initial_questions)
    new_questions = [q for q in open_questions if q not in initial_set]
    total_spent = count_ledger_invocations(ledger_path)
    remaining = max(0, total_budget - total_spent) if total_budget is not None else None
    kind = "stop_review" if reason == "stop_file" else reason

    fingerprint_src = json.dumps(
        [task.name, kind, reason, total_spent, stop_sha, open_questions],
        ensure_ascii=False,
    ).encode("utf-8")
    event_id = hashlib.sha256(fingerprint_src).hexdigest()[:12]

    prev_event: dict[str, object] | None = None
    if event_path.is_file():
        try:
            loaded = json.loads(event_path.read_text(encoding="utf-8", errors="replace"))
            if isinstance(loaded, dict):
                prev_event = loaded
        except (OSError, ValueError):
            prev_event = None

    if prev_event and prev_event.get("delivered") is True:
        same_event = prev_event.get("event_id") == event_id
        unchanged_stop = (
            reason == "stop_file"
            and batch_used == 0
            and bool(stop_sha)
            and prev_event.get("stop_sha256") == stop_sha
        )
        if same_event or unchanged_stop:
            eprint(f"[swe-loop] notify skipped=duplicate event_id={event_id}")
            return

    latest_progress = latest_file_in(task / "progress")
    files_info: dict[str, str] = {"ledger": str(ledger_path)}
    if stop_present:
        files_info["stop_file"] = str(stop_file)
    if latest_progress is not None:
        files_info["latest_progress"] = str(latest_progress)
    if check_log_path.is_file():
        files_info["last_check_log"] = str(check_log_path)

    payload: dict[str, object] = {
        "event_id": event_id,
        "kind": kind,
        "reason": reason,
        "timestamp": int(time.time()),
        "task": task.name,
        "task_dir": str(task),
        "shared_dir": str(shared_dir),
        "checkout": str(checkout),
        "batch_used": batch_used,
        "batch_budget": batch_budget,
        "total_spent": total_spent,
        "total_budget": total_budget,
        "remaining_budget": remaining,
        "stop_file": stop_present,
        "stop_sha256": stop_sha,
        "stop_preview": read_text_preview(stop_file, limit=400) if stop_present else "",
        "open_questions": open_questions,
        "new_questions": new_questions,
        "files": files_info,
        "last_entry": last_entry,
        "delivered": False,
        "delivery": {},
    }
    message = format_notification_message(payload)
    payload["message"] = message
    write_text_atomic(event_path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")

    delivery: dict[str, dict[str, object]] = {}
    if codex_thread:
        delivery["codex"] = dispatch_codex_queue(
            thread=codex_thread,
            message=message,
            checkout=checkout,
            codex_exe=codex_exe,
            remote=codex_remote,
        )
    if notify_cmd:
        delivery["notify_cmd"] = dispatch_notify_cmd(
            notify_cmd=notify_cmd,
            checkout=checkout,
            extra_env={
                "SWE_LOOP_TASK_DIR": str(task),
                "SWE_LOOP_SHARED_DIR": str(shared_dir),
                "SWE_LOOP_EVENT_FILE": str(event_path),
                "SWE_LOOP_EVENT_KIND": kind,
                "SWE_LOOP_EVENT_ID": event_id,
                "SWE_LOOP_EVENT_MESSAGE": message,
            },
        )

    delivered = bool(delivery) and all(bool(item.get("ok")) for item in delivery.values())
    payload["delivery"] = delivery
    payload["delivered"] = delivered
    write_text_atomic(event_path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")

    status = "ok" if delivered else "failed"
    summary_parts = [f"{name}:{res.get('exit')}" for name, res in delivery.items()]
    eprint(f"[swe-loop] notify kind={kind} event_id={event_id} status={status} targets={','.join(summary_parts)}")
    if not delivered:
        for name, res in delivery.items():
            if not res.get("ok"):
                eprint(f"[swe-loop] notify_error target={name} exit={res.get('exit')} detail={res.get('detail')}")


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
    total_budget = parse_positive_int("SWE_LOOP_TOTAL_BUDGET")
    check_cmd = os.environ.get("SWE_LOOP_CHECK_CMD", "")
    codex_thread = os.environ.get("SWE_LOOP_CODEX_THREAD", "").strip()
    codex_exe = os.environ.get("SWE_LOOP_CODEX_EXE", "").strip()
    codex_remote = os.environ.get("SWE_LOOP_CODEX_REMOTE", "").strip()
    notify_cmd = os.environ.get("SWE_LOOP_NOTIFY_CMD", "").strip()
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
    initial_questions = list_rel_files(task / "questions")
    last_check: CheckResult | None = None
    last_entry: dict[str, object] | None = None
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

    def finish(exit_code: int, reason: str, used: int, cap: int) -> int:
        extra = ""
        if total_budget is not None:
            extra = f" total_spent={count_ledger_invocations(ledger_path)}/{total_budget}"
        eprint(f"[swe-loop] batch used={used}/{cap} reason={reason}{extra}")
        emit_batch_notification(
            task=task,
            shared_dir=shared_dir,
            checkout=checkout,
            reason=reason,
            batch_used=used,
            batch_budget=cap,
            total_budget=total_budget,
            last_entry=last_entry,
            initial_questions=initial_questions,
            codex_thread=codex_thread,
            codex_exe=codex_exe,
            codex_remote=codex_remote,
            notify_cmd=notify_cmd,
        )
        return exit_code

    try:
        if stop_file.exists():
            return finish(0, "stop_file", 0, budget)

        spent_before = count_ledger_invocations(ledger_path) if total_budget is not None else 0
        run_budget = budget
        if total_budget is not None:
            remaining_before = max(0, total_budget - spent_before)
            if remaining_before == 0:
                return finish(0, "total_budget_exhausted", 0, budget)
            run_budget = min(budget, remaining_before)

        for i in range(1, run_budget + 1):
            if stop_file.exists():
                return finish(0, "stop_file", i - 1, run_budget)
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
                return finish(0, "before_window", i - 1, run_budget)
            if deadline is not None and now >= deadline:
                return finish(0, "window_closed", i - 1, run_budget)

            executable = resolve_executable(agent)
            eprint(f"[swe-loop] invocation {i}/{run_budget} started_epoch={now}")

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
                eprint(f"[swe-loop] result invocation={i}/{run_budget} exit={code} elapsed_s={elapsed}")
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
                last_entry = entry
                write_ledger(ledger_path, entry)
                return finish(interrupted_code, "interrupted", i, run_budget)

            if timed_out:
                entry["reason"] = "iter_timeout"
                last_entry = entry
                write_ledger(ledger_path, entry)
                return finish(124, "iter_timeout", i, run_budget)

            if code != 0:
                if stop_present:
                    eprint("[swe-loop] stop_file present_after_backend_error=true")
                entry["reason"] = "backend_error"
                last_entry = entry
                write_ledger(ledger_path, entry)
                return finish(code, "backend_error", i, run_budget)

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
                    last_entry = entry
                    write_ledger(ledger_path, entry)
                    return finish(interrupted_code, "interrupted", i, run_budget)
                check_exit, metric, summary = last_check
                eprint(f"[swe-loop] check invocation={i}/{run_budget} exit={check_exit} metric={metric}")
                entry["check_exit"] = check_exit
                entry["check_metric"] = metric
                if summary:
                    entry["check_summary"] = summary
                stop_present = stop_present or stop_file.exists()
                entry["stop_file"] = stop_present

            if early_exit_warn_s and elapsed < early_exit_warn_s and not stop_present and check_exit != 0:
                eprint(
                    f"[swe-loop] warning=short_session invocation={i}/{run_budget} "
                    f"exit={code} elapsed_s={elapsed} warn_below_s={early_exit_warn_s}"
                )

            if check_exit is not None:
                if stop_present:
                    last_entry = entry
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
                        last_entry = entry
                        write_ledger(ledger_path, entry)
                        return finish(0, "check_passed", i, run_budget)
                    last_entry = entry
                    write_ledger(ledger_path, entry)
                else:
                    failure = (check_exit, metric)
                    if failure == previous_failure:
                        stall_count += 1
                        eprint(
                            f"[swe-loop] warning=repeated_check_failure invocation={i}/{run_budget} "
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
                        last_entry = entry
                        write_ledger(ledger_path, entry)
                        return finish(0, "stalled", i, run_budget)
                    last_entry = entry
                    write_ledger(ledger_path, entry)
            else:
                last_entry = entry
                write_ledger(ledger_path, entry)

        if stop_file.exists():
            final_reason = "stop_file"
        elif total_budget is not None and count_ledger_invocations(ledger_path) >= total_budget:
            final_reason = "total_budget_exhausted"
        else:
            final_reason = "budget"
        return finish(0, final_reason, run_budget, run_budget)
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
