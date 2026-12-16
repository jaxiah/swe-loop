"""Optional Claude Code reminder for one swe-loop task."""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sys
from uuid import UUID


TOOL_EVENTS = ("PostToolUse", "PostToolUseFailure")


def settings(task, journal):
    handler = {"type": "command", "command": sys.executable,
               "args": ["-B", str(Path(__file__).resolve()), "handle", str(task), str(journal)],
               "timeout": 5}
    return {"hooks": {
        "UserPromptSubmit": [{"hooks": [handler]}],
        **{event: [{"matcher": "Bash|PowerShell", "hooks": [handler]}] for event in TOOL_EVENTS},
    }}


def snapshot(task):
    instructions = task / "instructions"
    paths = list(instructions.glob("*.md")) if instructions.resolve() == instructions else []
    paths.append(task / "STOP.md")
    versions = {}
    for path in paths:
        try:
            if not path.is_symlink() and path.is_file():
                versions[path.relative_to(task).as_posix()] = sha256(path.read_bytes()).hexdigest()
        except FileNotFoundError:
            # The controller may replace or remove a file during the snapshot.
            continue
    return versions


def write_once(path, event, versions):
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf-8") as stream:
            json.dump({"at": datetime.now(timezone.utc).isoformat(), "event": event,
                       "versions": versions}, stream, ensure_ascii=True)
            stream.write("\n")
    except FileExistsError:
        return False
    return True


def handle(task, journal, payload):
    event = payload.get("hook_event_name")
    if event not in ("UserPromptSubmit", *TOOL_EVENTS):
        return None
    session = journal / str(UUID(payload["session_id"]))
    baseline = session / "prompt.json"
    if event == "UserPromptSubmit":
        prompt = payload.get("prompt", "")
        headline = prompt.splitlines()[0] if prompt else ""
        path = headline.removeprefix("Task workspace: ")
        if path != headline and Path(path).is_absolute() and Path(path).resolve() == task:
            write_once(baseline, event, snapshot(task))
        return None
    if not baseline.is_file():
        return None

    notices = sorted(session.glob("notice-*.json"), reverse=True)
    next_index = int(notices[0].stem.split("-")[1]) + 1 if notices else 1
    latest = notices[0] if notices else baseline
    try:
        previous = json.loads(latest.read_text(encoding="utf-8"))["versions"]
    except (FileNotFoundError, ValueError, KeyError):
        # Another callback may be publishing this receipt. Stay quiet at this boundary.
        return None
    current = snapshot(task)
    if current == previous:
        return None
    if not write_once(session / f"notice-{next_index:012d}.json", event, current):
        return None
    reminder = "Task state changed. Check instructions/ and STOP.md in your Task workspace."
    if "STOP.md" in current:
        reminder += " STOP.md is present. Follow the task stop protocol now."
    return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": reminder}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("settings", "handle"))
    parser.add_argument("task", type=Path)
    parser.add_argument("journal", type=Path)
    args = parser.parse_args()
    task, journal = args.task.resolve(), args.journal.resolve()
    if args.mode == "settings":
        if not (task / "loop.md").is_file():
            parser.error("the task workspace must contain loop.md")
        print(json.dumps(settings(task, journal), indent=2))
        return
    try:
        response = handle(task, journal, json.load(sys.stdin))
        if response is not None:
            print(json.dumps(response))
    except (OSError, KeyError, TypeError, ValueError, AttributeError) as error:
        # A reminder failure has no authority to prevent or approve a tool call.
        print(f"swe-loop reminder: {type(error).__name__}", file=sys.stderr)


if __name__ == "__main__":
    main()
