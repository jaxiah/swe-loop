# Project-local lifecycle hooks (Claude Code, Codex CLI, GitHub Copilot CLI)

`templates/hook.py` (copied into `<checkout>/.swe-loop/hook.py`) is a single project-local lifecycle hook for Claude Code, Codex CLI, and GitHub Copilot CLI. It never touches user-level global hooks (`~/.claude/`, `~/.codex/`, `~/.copilot/`) and stays completely silent (`exit 0`) outside `swe-loop` executor sessions (including interactive Planners and stop-boundary Verifiers).

## What it enforces (executor runs only)

1. **Protected files & authority (`PreToolUse` / `preToolUse`)**:
   - Blocks edits/shell writes to `<task>/instructions/**`, `<task>/check.{py,sh,ps1}`, `<task>/{loop,verify}.md`, and shared `loop.*`, `verify.md`, `hook.py`.
   - Blocks `git push`, `git merge`, and `git reset --hard` unless `SWE_LOOP_ALLOW_GIT_PUSH=1`.
   - Blocks new shell commands once `<task>/STOP.md` exists (still allows file reads and writing `progress/`), recording `stop_guard_blocks` so `loop.py` treats mid-run external stops fail-closed.
2. **Async reminders & stats (`PostToolUse` / `postToolUse`)**:
   - Watches `instructions/**` and `STOP.md` and injects a reminder on the next tool return when they change.
   - Emits a one-time wrap-up reminder after `SWE_LOOP_ITER_SOFT_LIMIT_S` seconds from `SWE_LOOP_SESSION_STARTED`.
   - Records `tool_calls` and non-zero guard counters for `ledger.jsonl`.
3. **Checkpoint nudge (`Stop`, Claude Code & Codex CLI)**:
   - If repository code outside `.swe-loop/` changed (working tree or `HEAD`) without updating `<task>/progress/`, blocks exit **at most once** to request a brief handoff checkpoint.

## Project-local setup

- **Claude Code (automatic)**: `loop.py` generates a temporary `--settings` file for each executor batch and removes it on exit (opt out via `SWE_LOOP_DISABLE_HOOKS=1`). Verifier runs never receive this `--settings` file.
- **Codex CLI**: run `python -B .swe-loop/hook.py init codex` from `<checkout>` (generates `.codex/hooks.json` with absolute Python/hook paths), exclude it in `.git/info/exclude`, and trust it in Codex.
- **GitHub Copilot CLI**: run `python -B .swe-loop/hook.py init copilot` from `<checkout>` (generates `.github/hooks/swe-loop.json`, fail-open on internal hook errors) and exclude it in `.git/info/exclude`.

## Hook environment variables

| Variable | Set by | Purpose |
| --- | --- | --- |
| `SWE_LOOP_TASK_DIR` / `SWE_LOOP_SHARED_DIR` | `loop.py` (auto) | Active task and `.swe-loop/` paths; gates hook activation. |
| `SWE_LOOP_SESSION_STARTED` / `SWE_LOOP_JOURNAL_DIR` | `loop.py` (auto) | Iteration start epoch and private per-run hook state/stats directory. |
| `SWE_LOOP_HOOK_BYPASS` | `loop.py` (auto for Verifier) | Set `1` to force `hook.py` silent (`exit 0`) during verifier invocations. |
| `SWE_LOOP_ITER_SOFT_LIMIT_S` | User / Planner | Optional soft wrap-up reminder threshold in seconds. |
| `SWE_LOOP_ALLOW_GIT_PUSH` / `SWE_LOOP_DISABLE_HOOKS` | User / Planner | Set `1` to allow dangerous git commands or disable auto Claude `--settings`. |
