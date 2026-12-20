# Project-local lifecycle hooks (Claude Code, Codex CLI, GitHub Copilot CLI)

`templates/hook.py` (copied into `<checkout>/.swe-loop/hook.py`) provides a single project-local lifecycle hook script for Claude Code, Codex CLI, and GitHub Copilot CLI. It never modifies user-level global hook configurations (`~/.claude/`, `~/.codex/`, `~/.copilot/`), and stays completely silent (`exit 0`) outside `swe-loop` invocations when `SWE_LOOP_TASK_DIR` is not set.

## What the hook enforces

1. **Protected paths & authority (`PreToolUse` / `preToolUse`)**:
   - Blocks execution agents from modifying human/Planner-owned files (`<task>/instructions/**`, `<task>/check.{py,sh,ps1}`, shared `loop.*`, `hook.py`).
   - Blocks unauthorized `git push`, `git merge`, and `git reset --hard` (opt out via `SWE_LOOP_ALLOW_GIT_PUSH=1`).
   - Blocks new shell commands once `<task>/STOP.md` is present, while still allowing file reads and writing a final checkpoint in `progress/`.
2. **Async state-change & soft time-limit reminders (`PostToolUse` / `postToolUse`)**:
   - Watches `instructions/**/*.md` and `STOP.md` and injects a reminder on the next tool return whenever they change.
   - Emits a one-time wrap-up reminder once `SWE_LOOP_ITER_SOFT_LIMIT_S` elapses from `SWE_LOOP_SESSION_STARTED`.
   - Records lightweight `tool_calls`, `hook_blocks`, `hook_notices`, and `stop_bounces` counters that `loop.py` appends to `<task>/ledger.jsonl` (non-zero guard counters only).
3. **Missing-checkpoint guard (`Stop`, Claude Code & Codex CLI)**:
   - If the session modified repository code outside `.swe-loop/` (including uncommitted edits, staged changes, or new local commits on `HEAD`) without creating or updating a file in `<task>/progress/`, blocks exit **at most once** to ask for a brief handoff checkpoint (never loops infinitely).

## Per-backend project setup

### Claude Code (automatic)

When `.swe-loop/hook.py` sits beside `.swe-loop/loop.py`, `loop.py` automatically generates a temporary `--settings` file for each Claude Code batch and removes it on exit. Set `SWE_LOOP_DISABLE_HOOKS=1` to disable automatic wiring.

To generate a static config manually:

```sh
python -B .swe-loop/hook.py init claude --out -
```

### Codex CLI (project-local `.codex/hooks.json`)

Generate the project-local config from the checkout root using the Python environment that will run the hook.

```sh
# Linux and macOS
python3 -B .swe-loop/hook.py init codex

# Windows
python -B .swe-loop/hook.py init codex
```

The config records the absolute interpreter and hook script paths so Codex can start from a subdirectory. Regenerate it if either path moves.

Add `.codex/hooks.json` to `.git/info/exclude` if untracked, and trust it in Codex (or pass `--dangerously-bypass-hook-trust` only in vetted automated runs).

### GitHub Copilot CLI (project-local `.github/hooks/swe-loop.json`)

Generate the project-local config from the checkout root:

```sh
python -B .swe-loop/hook.py init copilot
```

Add `.github/hooks/swe-loop.json` to `.git/info/exclude` if untracked. The generated file provides both `bash` and `powershell` commands and fails open on unexpected internal hook errors so Copilot's fail-closed `preToolUse` never locks out normal work due to a hook bug.

## Environment variables

| Variable | Set by | Purpose |
| --- | --- | --- |
| `SWE_LOOP_TASK_DIR` | `loop.py` (auto) | Absolute path of the active task directory; gates hook activation so normal interactive sessions stay untouched. |
| `SWE_LOOP_SHARED_DIR` | `loop.py` (auto) | Absolute path of `<checkout>/.swe-loop/`; used to locate protected shared files (`loop.*`, `hook.py`). |
| `SWE_LOOP_SESSION_STARTED` | `loop.py` (auto) | Unix timestamp when the current fresh iteration launched; anchor for soft time-limit checks. |
| `SWE_LOOP_JOURNAL_DIR` | `loop.py` (auto) | Per-invocation private temp directory for hook state, dedupe receipts, and `tool_calls` stats. |
| `SWE_LOOP_ITER_SOFT_LIMIT_S` | User / Planner (optional) | Positive seconds after `SWE_LOOP_SESSION_STARTED` to inject a one-time wrap-up reminder (e.g., ~80% of `SWE_LOOP_ITER_TIMEOUT_S`). |
| `SWE_LOOP_ALLOW_GIT_PUSH` | User / Planner (optional) | Set `1` to disable the `git push`/`merge`/`reset --hard` pre-tool guard. |
| `SWE_LOOP_DISABLE_HOOKS` | User / Planner (optional) | Set `1` to stop `loop.py` from auto-wiring `--settings` for Claude Code. |
