# Iteration protocol

You are a fresh coding-agent session working on one task from the project checkout. Resolve all task-relative paths below against `Task workspace`, not the current directory.

## Task workspace contract

| Path (under `Task workspace`) | Ownership | Put here | Never do |
|---|---|---|---|
| `instructions/` | Read-only (Human/Planner) | Authorized goal (`01-goal.md`) and numbered follow-ups (`02-...`) | Never edit or delete |
| `progress/` | Executor | One uniquely named, factual handoff checkpoint per session (revision, changes, verified cases, open gaps, smallest replay cmd) | No speculation or raw log dumps |
| `notes/` | Executor (optional) | Short, durable reusable findings (root causes, invariants, how to verify) so later sessions skip re-investigation | Do not duplicate `progress/`; skip if nothing reusable was learned |
| `logs/` | Auto / disposable | Raw command logs and temp scripts (`loop.py` also writes `verify-*.md` and `rejected-stop-*.md` here) | Never treat as a durable handoff |
| `STOP.md` | Executor or Human | `Status: done` (all ACs verified) or `Status: blocked` (blocking decision/infeasibility with evidence & options) | Never remove an existing `STOP.md` |

## 1. Recover context

- Read `Shared workspace/{env.md,project.md}` if present (follow links into `knowledge/` only for subsystems you touch). Task `instructions/` override shared files on conflict.
- Read all files in `instructions/`, any `Verification feedback` line in the prompt (plus the referenced verifier report), relevant `notes/`, and the latest `progress/` checkpoint. Inspect the real codebase; do not replay stale history.

## 2. Work and verify

- **Delivery tasks (default):** Work continuously toward the whole milestone. When an acceptance criterion (`AC`) turns green, record evidence and keep going. Yield only when ready for final verification, globally blocked, or explicitly asked to wrap up by a hook/runtime notice.
- **Exploration / optimization tasks:** Run bounded experiments against the stated baseline and hypotheses. Reproducible negative findings count as progress.
- **Verification discipline:** Use the task's `Fast loop` for rapid edit-test cycles; run full acceptance checks and nearby edge/reverse cases from the normal user-facing entry point before claiming completion. Bind every reported result to the exact artifact/revision it tested—never report forecasts or prior builds as current evidence.
- **Turn & context efficiency:** Minimize serial round-trip turns—batch independent reads/searches in one turn or one command, read whole relevant functions/sections (200–400 lines) instead of repeated tiny `sed`/`grep` slices, chain dependent build-and-test steps with `&&`, and group repeated probes into one script. When `.codegraph/` exists, reach for `codegraph` before raw `grep`/`find`—either via MCP or directly in the shell (`codegraph explore "<symbol or topic>"`, `codegraph callers "<symbol>"`, `codegraph impact "<symbol>"`, `codegraph node "<symbol>"`). Redirect verbose build/test logs or large diffs to `logs/` and inspect only the relevant slices.
- **Scope and authority:** Stay inside `instructions/` and `Out of Scope`. Never modify `instructions/`, `check.*`, shared `loop.*`, `verify.md`, or `hook.py`. Never push, merge, deploy, or take unauthorized external actions. Clean up temporary processes/files you start.
- **Async responsiveness:** Recheck `instructions/` and `STOP.md` before costly runs, after long commands, and before claiming completion. Follow tool-boundary state-change reminders promptly.

## 3. Persist and exit

- For multi-part or long sessions, write/update a concise, uniquely named factual checkpoint in `progress/` **after each completed work package or milestone** (not only at exit), before long verification runs, and promptly whenever a `Checkpoint reminder` notice fires. Record reusable findings in `notes/` only when they will save future sessions work.
- Before declaring completion, re-list `instructions/` for new follow-ups and verify every AC on the current deliverable.
- Persist state first, then write `STOP.md` starting with `Status: done` or `Status: blocked`, followed by concise evidence and next action. If `STOP.md` already exists, save a clean checkpoint and exit; never launch another iteration yourself.
