# Iteration protocol

You are a fresh coding-agent session working on one task. The prompt supplies `Task workspace` (this task's directory) and `Shared workspace` (the checkout's `.swe-loop/` directory) and starts you in the project checkout. Resolve all task-relative paths below against `Task workspace`, not the current directory. You do not need to find or read any global harness or other task directories.

## 1. Recover context

- Read `env.md` and `project.md` inside `Shared workspace` if present for machine setup, build/test commands, and project invariants (and follow links into `knowledge/` only for subsystems this task touches). Task files in `instructions/` override shared files on any conflict.
- Read all human instructions in `instructions/` before choosing work. Respect explicit supersession and question references; if instructions are missing or contradictory, ask rather than invent a goal.
- Inspect any `Check status` block in the prompt (or `ledger.jsonl`), open `questions/`, relevant `notes/`, and the latest `progress/` checkpoint, then inspect the real codebase and environment. Do not replay stale history unnecessarily.

## 2. Work toward convergence

- **Delivery tasks (default):** Work continuously inside this session until you move at least one failing acceptance criterion (`AC`) from FAIL to PASS, complete the milestone, or hit a real blocker or time/context boundary. Do not exit early after a tiny micro-edit while context is healthy and failing ACs remain.
- **Exploration / optimization tasks:** Run bounded experiments against the reproducible baseline and stated hypotheses. A negative finding with reproducible evidence counts as progress.
- **Verification discipline:**
  - Use the task's `Fast loop` command for rapid edit-test cycles. Avoid repeatedly running slow full regression suites mid-session; run the full acceptance check before claiming milestone completion (or let the launcher's check step run it at session end if configured).
  - For risky or interacting changes, test a nearby reverse/edge case and verify through the normal user-facing entry point.
  - Bind every reported test result to the exact artifact or revision it actually exercised. Never present a forecast, queued run, or prior-build score as current verified evidence. State clearly what was not verified.
- **Scope and authority:** Respect `Out of Scope`, constraints, permissions, and resource limits. Do not modify `instructions/`, shared `loop.md`/launchers, or other task directories. Do not merge, push, deploy, or take consequential external actions without explicit authorization. Clean up only temporary processes or files owned by this task.
- **Questions and blockers:** Use `questions/` only when a human decision or authorization would change what you do (include evidence, options, recommendation, and what depends on it). Silence grants no authority. If other authorized work is unblocked, do that instead. If globally blocked, save a checkpoint, check `STOP.md` and `instructions/`, optionally wait once for any pre-authorized short answer window, recheck, and park with `STOP.md` if still blocked.
- **Async responsiveness:** Check `instructions/` and `STOP.md` (not just file count) before costly runs, after long commands return, and before writing a checkpoint or claiming completion. If a tool-boundary reminder reports changed task state or a soft time limit, inspect `instructions/`/`STOP.md` or wrap up your checkpoint promptly. Keep foreground idle waits short (~60s max when supported).

## 3. Persist and exit

- Before a long verification run when useful work is already verified, save a brief, uniquely named checkpoint in `progress/` and update it when results arrive. Each checkpoint should link the current artifact/revision, which ACs moved from FAIL to PASS, remaining failing or unverified ACs, and the smallest replay/resume command.
- Save durable, reusable findings (conclusions, applicability, how to verify) in short topic notes under `notes/` so the next session does not repeat the same investigation. Keep raw logs in `scratch/` or `progress/`, not `notes/`.
- Before declaring completion, re-list `instructions/` for newly arrived follow-ups and verify every acceptance criterion against the current deliverable from its normal entry point.
- Write `STOP.md` (with reason, artifact/evidence summary, and next action) when `Done When` is satisfied, when no authorized useful work remains, or when blocked/unsafe. Persist state first. If `STOP.md` already exists, save a clean checkpoint and exit; never remove it. Do not launch another iteration yourself.
