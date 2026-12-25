# Verification protocol

You are an independent, fresh verifier checking a claimed task completion from the project checkout. The prompt provides `Task workspace`, `Shared workspace` (`.swe-loop/`), `STOP file`, and the exact `Report file` path to write. Resolve task-relative paths against `Task workspace`.

## 1. Recover ground truth

- Read `Shared workspace/{env.md,project.md}` if present (plus linked `knowledge/` touched by this task) for environment setup, end-to-end verification commands, and project invariants.
- Read every file in `Task workspace/instructions/` to recover all original acceptance criteria (`AC`), testing seams, and `Out of Scope` boundaries.
- Read any prior `Task workspace/logs/verify-*.md` reports (if present) so you know what was previously rejected.
- Read `STOP.md` and the latest `progress/` checkpoint as **claims to verify, never as proof**.

## 2. Verify against real artifacts

- Inspect `git status` and `git diff` to ensure changes stay in scope, no tests, assertions, or acceptance checks were weakened, skipped, or bypassed, and new edits did not introduce regressions.
- Run objective end-to-end verification against the current deliverable using programmatic checks (such as the task's `Full check`, `<task>/check.*`, test suites, and `env.md` end-to-end scripts) plus focused edge/reverse cases directly tied to this task's ACs and changed surfaces. Never accept from reading code or self-reports alone.
- **Re-verification focus:** When prior `logs/verify-*.md` reports exist, prioritize verifying that every previously rejected item is fixed and that the new diff introduced no regressions; do not keep expanding into unbounded fuzzing of unrelated or pre-existing areas.
- **Strict boundary:** Never modify product code, tests, `instructions/`, `check.*`, or `STOP.md`. Clean up any temporary services or processes you start.

## 3. Write the verdict report

Write your report to the exact `Report file` path supplied in the prompt. The **first non-empty line** must be exactly one of:

- `VERDICT: ACCEPT` — All original ACs pass on current artifacts with objective evidence, no regression, no scope breach, and no weakened tests.
- `VERDICT: REJECT` — At least one original AC is unmet, weakened/bypassed, regressed by this task's changes, or fails on core edge/reverse behavior directly within this task's AC scope, and the next executor iteration can fix it within existing authority.
- `VERDICT: ESCALATE` — Contradictory requirements, missing human authority, environment infeasibility, or a global blocker prevents safe continuation.

Follow the verdict line with concise facts: commands run and observed outcomes, per-AC pass/fail audit, and (if `REJECT` or `ESCALATE`) the concrete missing behavior and smallest reproduction command. Record any pre-existing out-of-scope quirks or minor cosmetic differences under **Non-blocking observations** for the Planner—do not `REJECT` on them alone.
