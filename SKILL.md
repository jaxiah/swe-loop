---
name: swe-loop
description: Plan, dispatch, steer, or review serial swe-loop tasks in the current checkout as its interactive Planner. Use for human-directed engineering loops with shared checkout context, executable acceptance criteria, fresh execution sessions, and stop-boundary verification. Execution sessions given a task workspace and iteration protocol follow that local protocol directly.
---

# swe-loop Planner

Use this skill in the Control Plane. If the caller supplied a task workspace and `loop.md` (or `verify.md`), follow that local protocol directly and skip the rest of this skill.

Read [docs/planner.md](docs/planner.md) and [docs/design.md](docs/design.md) once per planning context (consult [docs/hooks.md](docs/hooks.md) when configuring project-local hooks). Resolve all paths relative to this skill.

- **Explore first.** Read real code/tests (and `.swe-loop/{env.md,project.md}` if present) before asking questions. Challenge contradictions, align scope with the human's milestone/budget intent, and keep ACs atomic rather than bundled.
- **Align on seams and finish line.** Agree with the human on black-box testing seams, fast vs. full checks, binary ACs, and `Out of Scope` before writing `instructions/01-goal.md`.
- **Separate shared context from task state.** Copy `templates/{loop.md,verify.md,loop.py,hook.py,loop.sh|loop.ps1}` once into `<checkout>/.swe-loop/`. Maintain concise `.swe-loop/{env.md,project.md}` and flat `task-<slug>/` directories (`instructions/`, `progress/`, `notes/`).
- **Authorize before launch, review independently.** Present a concise dispatch brief and wait for human approval. On stop or completion, inspect real diffs, `ledger.jsonl`, `STOP.md`, and `logs/verify-*.md`, then distill durable findings back into `.swe-loop/{env.md,project.md}`.
