#!/usr/bin/env python3
"""Unified project-local lifecycle hook for swe-loop (Claude Code, Codex CLI, GitHub Copilot CLI)."""

from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import time


WRITE_TOOLS = {
    "write", "edit", "multiedit", "create", "write_file", "edit_file",
    "replace_file_content", "apply_patch", "patch", "notebookedit",
}
CHECKPOINT_TOOL_INTERVAL = 80
CHECKPOINT_TIME_INTERVAL_S = 1200
SHELL_TOOLS = {"bash", "powershell", "shell", "shell_command", "exec_command", "run_command", "terminal"}
CLAUDE_TOOL_MATCHER = "Bash|PowerShell|Edit|Write|MultiEdit"
CODEX_TOOL_MATCHER = ".*"

GIT_DANGEROUS_RE = re.compile(
    r"(?:^|[;&|(]\s*)(?:(?:env|sudo)\s+|[A-Za-z_][A-Za-z0-9_]*=\S+\s+)*"
    r"git\s+(?:-[A-Za-z]\s+\S+\s+|--[a-z-]+(?:=\S+)?\s+)*"
    r"(?:push|merge|reset\s+--hard)(?=$|[\s;&|)])",
    re.IGNORECASE,
)


def shell_modifies_protected(command: str, task: Path, shared: Path) -> bool:
    shared_roots = sorted({".swe-loop", shared.name}, key=len, reverse=True)
    shared_alt = "|".join(re.escape(r) for r in shared_roots if r)
    task_esc = re.escape(task.name)
    task_targets = r"(?:instructions(?:[/\\]|$|\b)|(?:loop|verify)\.md\b|check\.(?:py|sh|ps1)\b)"
    protected_path = (
        r"(?:[^\s;&|'\"]*[/\\])?(?:"
        r"(?:" + shared_alt + r")[/\\](?:loop\.(?:md|py|sh|ps1)\b|verify\.md\b|hook\.py\b)"
        r"|(?:" + shared_alt + r")[/\\][^/\s;&|'\"\\]+[/\\]" + task_targets
        + r"|" + task_esc + r"[/\\]" + task_targets
        + r")"
    )
    pattern = re.compile(
        r"(?:>>?\s*['\"]?|\b(?:rm|del|erase|mv|move|tee|truncate|sed\s+-i|perl\s+-i|"
        r"remove-item|set-content|add-content|out-file|move-item)\b[^;&|\n]*?[\s'\"=:/\\])"
        + protected_path,
        re.IGNORECASE,
    )
    return bool(pattern.search(command))


def snapshot_tree(root: Path, pattern: str = "*.md") -> dict[str, str]:
    versions: dict[str, str] = {}
    if not root.is_dir() or root.is_symlink():
        return versions
    resolved_root = root.resolve()
    if resolved_root != root:
        return versions
    for path in sorted(root.rglob(pattern)):
        try:
            if not path.is_symlink() and path.is_file() and path.resolve().is_relative_to(resolved_root):
                versions[path.relative_to(root).as_posix()] = sha256(path.read_bytes()).hexdigest()
        except (FileNotFoundError, ValueError, OSError):
            continue
    return versions


def snapshot_task_state(task: Path) -> dict[str, str]:
    versions: dict[str, str] = {}
    for rel, digest in snapshot_tree(task / "instructions", "*").items():
        versions[f"instructions/{rel}"] = digest
    stop = task / "STOP.md"
    try:
        if not stop.is_symlink() and stop.is_file():
            versions["STOP.md"] = sha256(stop.read_bytes()).hexdigest()
    except OSError:
        pass
    return versions


def snapshot_progress(task: Path) -> dict[str, str]:
    return snapshot_tree(task / "progress", "*")


def git_worktree_fingerprint(checkout: Path) -> tuple[bool, str]:
    """Return (in_git_repo, sha256_fingerprint_of_head_status_and_diffs)."""
    try:
        st = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=str(checkout),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=3,
            check=False,
        )
        if st.returncode != 0:
            return False, ""
        head_res = subprocess.run(
            ["git", "rev-parse", "--verify", "HEAD"],
            cwd=str(checkout),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=3,
            check=False,
        )
        head = head_res.stdout.strip() if head_res.returncode == 0 else ""
        dirty_lines: list[str] = []
        for line in st.stdout.splitlines():
            if len(line) < 4:
                continue
            rel = line[3:].strip().strip('"')
            if rel and not rel.startswith(".swe-loop/") and rel != ".swe-loop":
                dirty_lines.append(line)
        h = sha256()
        h.update(head.encode("utf-8"))
        h.update(b"\0")
        h.update("\n".join(sorted(dirty_lines)).encode("utf-8"))
        if dirty_lines:
            diff_unstaged = subprocess.run(
                ["git", "diff", "--", ".", ":(exclude).swe-loop"],
                cwd=str(checkout),
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=3,
                check=False,
            )
            diff_staged = subprocess.run(
                ["git", "diff", "--cached", "--", ".", ":(exclude).swe-loop"],
                cwd=str(checkout),
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=3,
                check=False,
            )
            h.update(b"\0")
            h.update(diff_unstaged.stdout or b"")
            h.update(b"\0")
            h.update(diff_staged.stdout or b"")
        return True, h.hexdigest()
    except (OSError, subprocess.SubprocessError):
        return False, ""


def write_once(path: Path, data: dict[str, object]) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=True)
            stream.write("\n")
        return True
    except FileExistsError:
        return False


def load_checkpoint_state(journal: Path, baseline: dict[str, object]) -> dict[str, object]:
    cp_path = journal / "checkpoint.json"
    if cp_path.is_file():
        try:
            data = json.loads(cp_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except (OSError, ValueError):
            pass
    return {
        "progress": baseline.get("progress", {}),
        "git_fp": str(baseline.get("git_fingerprint_at_start", "")),
        "calls": 0,
        "epoch": int(baseline.get("started_epoch") or time.time()),
    }


def save_checkpoint_state(journal: Path, data: dict[str, object]) -> None:
    cp_path = journal / "checkpoint.json"
    try:
        journal.mkdir(parents=True, exist_ok=True)
        tmp = journal / f"checkpoint.{os.getpid()}.tmp"
        tmp.write_text(json.dumps(data, ensure_ascii=True) + "\n", encoding="utf-8")
        try:
            tmp.replace(cp_path)
        except OSError:
            tmp.unlink(missing_ok=True)
    except OSError:
        pass


def check_periodic_checkpoint(
    task: Path,
    checkout: Path,
    journal: Path,
    baseline: dict[str, object],
    tool_calls: int,
) -> str | None:
    """Emit a gentle progress/ reminder after sustained uncheckpointed code edits."""
    if (task / "STOP.md").is_file():
        return None
    now = int(time.time())
    state = load_checkpoint_state(journal, baseline)
    progress_now = snapshot_progress(task)
    if progress_now != state.get("progress"):
        in_git, fp_now = git_worktree_fingerprint(checkout)
        save_checkpoint_state(journal, {
            "progress": progress_now,
            "git_fp": fp_now if in_git else str(state.get("git_fp", "")),
            "calls": tool_calls,
            "epoch": now,
        })
        return None

    last_calls = int(state.get("calls") or 0)
    last_epoch = int(state.get("epoch") or now)
    if (tool_calls - last_calls) < CHECKPOINT_TOOL_INTERVAL and (now - last_epoch) < CHECKPOINT_TIME_INTERVAL_S:
        return None

    in_git, fp_now = git_worktree_fingerprint(checkout)
    prev_fp = str(state.get("git_fp", ""))
    save_checkpoint_state(journal, {
        "progress": progress_now,
        "git_fp": prev_fp,
        "calls": tool_calls,
        "epoch": now,
    })
    if in_git and prev_fp and fp_now != prev_fp:
        return (
            "Checkpoint reminder: code changes are in progress without a recent progress/ update. "
            "Write a brief factual checkpoint in progress/ now (completed work, verified status, next step) "
            "so progress is preserved across timeouts or handoffs."
        )
    return None


def increment_stat(journal: Path, key: str) -> int:
    stats_path = journal / "stats.json"
    data: dict[str, int] = {}
    if stats_path.is_file():
        try:
            loaded = json.loads(stats_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = {k: int(v) for k, v in loaded.items() if isinstance(v, int)}
        except (OSError, ValueError, TypeError):
            data = {}
    data[key] = data.get(key, 0) + 1
    stats_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = journal / f"stats.{os.getpid()}.tmp"
    tmp.write_text(json.dumps(data) + "\n", encoding="utf-8")
    try:
        tmp.replace(stats_path)
    except OSError:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
    return data[key]


def normalize_event(payload: dict[str, object], backend: str) -> str:
    raw = str(payload.get("hook_event_name") or payload.get("hookEventName") or payload.get("event") or "")
    low = raw.lower()
    if low in ("userpromptsubmit", "userpromptsubmitted", "sessionstart"):
        return "start"
    if low == "pretooluse":
        return "pre_tool"
    if low in ("posttooluse", "posttoolusefailure"):
        return "post_tool"
    if low in ("stop", "sessionend"):
        return "stop"
    # Fallback heuristics for minimal payloads
    if "prompt" in payload and "tool_name" not in payload and "toolName" not in payload:
        return "start"
    if "tool_result" in payload or "toolResult" in payload or "tool_response" in payload:
        return "post_tool"
    if "tool_name" in payload or "toolName" in payload:
        return "pre_tool"
    return raw


def extract_tool(payload: dict[str, object]) -> tuple[str, dict[str, object]]:
    name = str(payload.get("tool_name") or payload.get("toolName") or "").strip()
    raw_args = payload.get("tool_input")
    if raw_args is None:
        raw_args = payload.get("toolArgs")
    if isinstance(raw_args, str):
        try:
            parsed = json.loads(raw_args)
            args = parsed if isinstance(parsed, dict) else {"raw": raw_args}
        except ValueError:
            args = {"raw": raw_args}
    elif isinstance(raw_args, dict):
        args = raw_args
    else:
        args = {}
    return name, args


def resolve_context(payload: dict[str, object]) -> tuple[Path, Path, Path] | None:
    """Return (task, shared_dir, journal_dir) if active in a swe-loop session, else None."""
    if os.environ.get("SWE_LOOP_HOOK_BYPASS") == "1":
        return None
    task_env = os.environ.get("SWE_LOOP_TASK_DIR", "").strip()
    task: Path | None = None
    if task_env:
        candidate = Path(task_env)
        if candidate.is_dir():
            task = candidate.resolve()
    else:
        prompt = str(payload.get("prompt", ""))
        headline = prompt.splitlines()[0] if prompt else ""
        if headline.startswith("Task workspace: "):
            candidate = Path(headline[len("Task workspace: "):].strip())
            if candidate.is_absolute() and candidate.is_dir():
                task = candidate.resolve()
    if task is None:
        return None

    shared_env = os.environ.get("SWE_LOOP_SHARED_DIR", "").strip()
    shared = Path(shared_env).resolve() if shared_env and Path(shared_env).is_dir() else task.parent

    journal_env = os.environ.get("SWE_LOOP_JOURNAL_DIR", "").strip()
    if journal_env:
        journal = Path(journal_env).resolve()
    else:
        session_id = str(payload.get("session_id") or payload.get("sessionId") or "default")
        safe_id = re.sub(r"[^A-Za-z0-9._-]", "_", session_id)
        journal = Path(tempfile.gettempdir()) / "swe-loop-hook-journals" / safe_id
    return task, shared, journal


def is_protected_path(target: Path, task: Path, shared: Path) -> bool:
    try:
        resolved = target.resolve()
    except OSError:
        return False
    instructions = (task / "instructions").resolve()
    if resolved == instructions or resolved.is_relative_to(instructions):
        return True
    protected_files = {
        (shared / name).resolve()
        for name in ("loop.md", "verify.md", "loop.py", "loop.sh", "loop.ps1", "hook.py")
    }
    protected_files.add((task / "loop.md").resolve())
    protected_files.add((task / "verify.md").resolve())
    for check_name in ("check.py", "check.sh", "check.ps1"):
        protected_files.add((task / check_name).resolve())
    return resolved in protected_files


def extract_target_paths(tool_args: dict[str, object], checkout: Path) -> list[Path]:
    paths: list[Path] = []
    for key in ("file_path", "path", "target_file", "TargetFile", "filePath", "filename"):
        val = tool_args.get(key)
        if isinstance(val, str) and val.strip():
            p = Path(val.strip())
            paths.append(p if p.is_absolute() else checkout / p)
    patch_text = tool_args.get("patch") or tool_args.get("input") or ""
    if isinstance(patch_text, str):
        for match in re.finditer(r"^\*\*\* (?:Add|Update|Delete) File:\s*(.+)$", patch_text, re.MULTILINE):
            p = Path(match.group(1).strip())
            paths.append(p if p.is_absolute() else checkout / p)
    return paths


def check_pre_tool(
    tool_name: str,
    tool_args: dict[str, object],
    task: Path,
    shared: Path,
    checkout: Path,
) -> str | None:
    low = tool_name.lower()
    if low in WRITE_TOOLS:
        for target in extract_target_paths(tool_args, checkout):
            if is_protected_path(target, task, shared):
                return (
                    f"Blocked by swe-loop hook: '{target.name}' is human/Planner-owned "
                    f"(instructions/, task check.*, or shared loop/hook files cannot be modified by execution agents)."
                )
        return None

    if low in SHELL_TOOLS:
        command = str(
            tool_args.get("command")
            or tool_args.get("cmd")
            or tool_args.get("CommandLine")
            or tool_args.get("raw")
            or ""
        )
        if (task / "STOP.md").is_file():
            return (
                "STOP.md is present in your Task workspace. Do not start new shell commands; "
                "save a concise checkpoint in progress/ and exit cleanly."
            )
        if GIT_DANGEROUS_RE.search(command):
            return (
                "Blocked by swe-loop hook: unauthorized git push/merge/reset --hard. "
                "Keep push/merge/reset under explicit human control outside the execution loop."
            )
        if shell_modifies_protected(command, task, shared):
            return (
                "Blocked by swe-loop hook: shell command appears to modify protected "
                "human/Planner-owned files (instructions/, task check.*, or shared loop/hook files)."
            )
    return None


def ensure_baseline(task: Path, checkout: Path, journal: Path) -> dict[str, object]:
    baseline_path = journal / "baseline.json"
    if baseline_path.is_file():
        try:
            return json.loads(baseline_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    started_raw = os.environ.get("SWE_LOOP_SESSION_STARTED", "").strip()
    started_epoch = int(started_raw) if started_raw.isdigit() else int(time.time())
    _, git_fp = git_worktree_fingerprint(checkout)
    data: dict[str, object] = {
        "started_epoch": started_epoch,
        "state": snapshot_task_state(task),
        "progress": snapshot_progress(task),
        "had_stop_at_start": (task / "STOP.md").is_file(),
        "git_fingerprint_at_start": git_fp,
    }
    write_once(baseline_path, data)
    return data


def handle(
    backend: str,
    payload: dict[str, object],
) -> tuple[int, dict[str, object] | None, str | None]:
    """Process one hook event. Returns (exit_code, stdout_json, stderr_msg)."""
    ctx = resolve_context(payload)
    if ctx is None:
        return 0, None, None
    task, shared, journal = ctx
    checkout = shared.parent
    kind = normalize_event(payload, backend)

    if kind == "start":
        ensure_baseline(task, checkout, journal)
        return 0, None, None

    baseline = ensure_baseline(task, checkout, journal)

    if kind == "pre_tool":
        tool_name, tool_args = extract_tool(payload)
        reason = check_pre_tool(tool_name, tool_args, task, shared, checkout)
        if reason:
            increment_stat(journal, "hook_blocks")
            if reason.startswith("STOP.md is present"):
                increment_stat(journal, "stop_guard_blocks")
            if backend == "claude":
                return 0, {
                    "hookSpecificOutput": {
                        "hookEventName": "PreToolUse",
                        "permissionDecision": "deny",
                        "permissionDecisionReason": reason,
                    }
                }, None
            if backend == "copilot":
                return 0, {
                    "permissionDecision": "deny",
                    "permissionDecisionReason": reason,
                }, None
            # Codex CLI blocks PreToolUse with exit code 2 + stderr message
            return 2, None, reason
        if tool_name.lower() in WRITE_TOOLS:
            stop_resolved = (task / "STOP.md").resolve()
            for target in extract_target_paths(tool_args, checkout):
                try:
                    if target.resolve() == stop_resolved:
                        increment_stat(journal, "executor_stop_writes")
                        break
                except OSError:
                    pass
        return 0, None, None

    if kind == "post_tool":
        tool_calls = increment_stat(journal, "tool_calls")
        reminders: list[str] = []

        notices = sorted(journal.glob("notice-*.json"), reverse=True)
        next_index = int(notices[0].stem.split("-")[1]) + 1 if notices else 1
        previous_state = baseline.get("state", {})
        if notices:
            try:
                previous_state = json.loads(notices[0].read_text(encoding="utf-8")).get("state", previous_state)
            except (OSError, ValueError):
                return 0, None, None
        current_state = snapshot_task_state(task)
        if current_state != previous_state:
            if write_once(journal / f"notice-{next_index:012d}.json", {"state": current_state}):
                msg = "Task state changed. Check instructions/ and STOP.md in your Task workspace."
                if "STOP.md" in current_state:
                    msg += " STOP.md is present. Follow the task stop protocol now."
                reminders.append(msg)

        cp_reminder = check_periodic_checkpoint(task, checkout, journal, baseline, tool_calls)
        if cp_reminder:
            reminders.append(cp_reminder)

        if not reminders:
            return 0, None, None
        increment_stat(journal, "hook_notices")
        text = " ".join(reminders)
        if backend == "claude":
            raw_event = str(payload.get("hook_event_name") or "PostToolUse")
            return 0, {
                "hookSpecificOutput": {
                    "hookEventName": raw_event,
                    "additionalContext": text,
                }
            }, None
        if backend == "codex":
            return 0, {
                "hookSpecificOutput": {
                    "hookEventName": "PostToolUse",
                    "additionalContext": text,
                }
            }, None
        # Copilot CLI
        return 0, {"additionalContext": text}, None

    if kind == "stop" and backend in ("claude", "codex"):
        if payload.get("stop_hook_active") or (journal / "stop-bounce.json").exists():
            return 0, None, None
        if baseline.get("had_stop_at_start"):
            return 0, None, None
        in_git, fp_now = git_worktree_fingerprint(checkout)
        fp_before = str(baseline.get("git_fingerprint_at_start", ""))
        code_changed = in_git and bool(fp_before) and fp_now != fp_before
        progress_now = snapshot_progress(task)
        progress_before = baseline.get("progress", {})
        if code_changed and progress_now == progress_before:
            if write_once(journal / "stop-bounce.json", {"bounced": True}):
                increment_stat(journal, "stop_bounces")
                reason = (
                    "Code changes were detected in this session without a new or updated checkpoint in progress/. "
                    "Write a brief checkpoint in progress/ (artifact/revision, ACs moved, remaining work, replay command) "
                    "before exiting."
                )
                if backend == "claude":
                    return 0, {"decision": "block", "reason": reason}, None
                return 2, None, reason
        return 0, None, None

    return 0, None, None


def generate_config(backend: str, checkout: Path) -> tuple[Path, dict[str, object]]:
    hook_rel = ".swe-loop/hook.py"
    hook_abs = str((checkout / ".swe-loop" / "hook.py").resolve())
    if backend == "claude":
        handler = {
            "type": "command",
            "command": sys.executable,
            "args": ["-B", hook_abs, "handle", "--backend", "claude"],
            "timeout": 5,
        }
        return checkout / ".swe-loop" / "claude-settings.json", {
            "hooks": {
                "UserPromptSubmit": [{"hooks": [handler]}],
                "PreToolUse": [{"matcher": CLAUDE_TOOL_MATCHER, "hooks": [handler]}],
                "PostToolUse": [{"matcher": CLAUDE_TOOL_MATCHER, "hooks": [handler]}],
                "PostToolUseFailure": [{"matcher": CLAUDE_TOOL_MATCHER, "hooks": [handler]}],
                "Stop": [{"hooks": [handler]}],
            }
        }
    if backend == "codex":
        argv = [sys.executable, "-B", hook_abs, "handle", "--backend", "codex"]
        if os.name == "nt":
            # Native Codex uses PowerShell on Windows.
            cmd = "& " + " ".join("'" + arg.replace("'", "''") + "'" for arg in argv)
        else:
            cmd = shlex.join(argv)
        entry = {"type": "command", "command": cmd, "timeout": 5}
        return checkout / ".codex" / "hooks.json", {
            "hooks": {
                "UserPromptSubmit": [{"hooks": [entry]}],
                "PreToolUse": [{"matcher": CODEX_TOOL_MATCHER, "hooks": [entry]}],
                "PostToolUse": [{"matcher": CODEX_TOOL_MATCHER, "hooks": [entry]}],
                "Stop": [{"hooks": [entry]}],
            }
        }
    if backend == "copilot":
        entry = {
            "type": "command",
            "bash": f"python3 -B {hook_rel} handle --backend copilot",
            "powershell": f"python -B {hook_rel} handle --backend copilot",
            "timeoutSec": 5,
        }
        return checkout / ".github" / "hooks" / "swe-loop.json", {
            "version": 1,
            "hooks": {
                "sessionStart": [entry],
                "userPromptSubmitted": [entry],
                "preToolUse": [entry],
                "postToolUse": [entry],
                "postToolUseFailure": [entry],
            },
        }
    raise ValueError(f"Unsupported backend: {backend}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)

    p_init = sub.add_parser("init", help="Generate project-local hook configuration")
    p_init.add_argument("backend", choices=("claude", "codex", "copilot"))
    p_init.add_argument("checkout", type=Path, nargs="?", default=Path.cwd())
    p_init.add_argument("--out", type=Path, default=None, help="Output file path (use '-' for stdout)")

    p_handle = sub.add_parser("handle", help="Handle one hook event JSON on stdin")
    p_handle.add_argument("--backend", choices=("claude", "codex", "copilot"), required=True)

    args = parser.parse_args()
    if args.mode == "init":
        checkout = args.checkout.resolve()
        default_path, config = generate_config(args.backend, checkout)
        rendered = json.dumps(config, indent=2) + "\n"
        if args.out is not None and str(args.out) == "-":
            sys.stdout.write(rendered)
            return 0
        out_path = args.out.resolve() if args.out is not None else default_path
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered, encoding="utf-8")
        print(f"Wrote {args.backend} project hook config: {out_path}")
        if args.backend == "codex":
            print("Note: add .codex/hooks.json to .git/info/exclude and trust it in Codex.")
        elif args.backend == "copilot":
            print("Note: add .github/hooks/swe-loop.json to .git/info/exclude.")
        return 0

    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict):
            payload = {}
        exit_code, out_json, err_msg = handle(args.backend, payload)
        if err_msg:
            print(err_msg, file=sys.stderr)
        if out_json is not None:
            print(json.dumps(out_json))
        return exit_code
    except Exception as exc:
        # Never fail-closed due to an unexpected internal hook bug.
        print(f"swe-loop hook warning: {type(exc).__name__}", file=sys.stderr)
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
