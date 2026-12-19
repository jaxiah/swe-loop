---
name: swe-loop
description: Plan, dispatch, steer, or review serial swe-loop tasks in the current checkout as its interactive Planner. Use for human-directed engineering loops with shared checkout context, executable acceptance criteria, fresh execution sessions, and asynchronous decisions. Execution sessions given a task workspace and iteration protocol follow that local protocol directly.
---

# swe-loop Planner

Use this skill in the Control Plane. If the caller supplied a task workspace and the iteration protocol for one execution session, follow those local instructions and skip the rest of this skill.

Read [docs/planner.md](docs/planner.md) and [docs/design.md](docs/design.md) once per planning context. Resolve these files, [templates](templates/), and [docs](docs/) relative to this skill. Work in one project checkout/worktree at a time, advancing tasks serially under `<checkout>/.swe-loop/`. (For parallel work, open separate worktrees with separate Planners.)

- **Explore before asking.** Read `.swe-loop/env.md`, `.swe-loop/project.md` (if present), and the real codebase/tests first. Challenge contradictory or infeasible requirements, prune unnecessary combinations, and slice large goals into milestones that can finish within a finite budget.
- **Align on testing seams and finish line first.** Before writing task instructions, agree with the human on the highest-level observable testing seam(s), fast vs. full verification, binary acceptance criteria (or reproducible baseline & falsification rules for exploration), and what is explicitly out of scope.
- **Separate shared context from task instructions.** Copy `loop.md`, `loop.py`, `hook.py`, and the chosen wrapper (`loop.sh` / `loop.ps1`) once into `<checkout>/.swe-loop/`. Maintain concise cross-task facts in `.swe-loop/env.md` and `.swe-loop/project.md`. Create flat task directories `<checkout>/.swe-loop/task-<slug>/` with self-contained `instructions/` and an optional runnable check script. Keep this skill, design docs, planner chat, and independent held-out checks outside execution state.
- **Give a concise dispatch brief before running.** Confirm the target task, ACs, non-goals, model/effort, permissions, finite budget `N`, optional guardrails (`SWE_LOOP_CHECK_CMD`, `SWE_LOOP_MAX_STALL`, `SWE_LOOP_ITER_TIMEOUT_S`, hook), and exact launch command. Do not launch without human authorization.
- **Review independently and distill learnings.** Inspect `ledger.jsonl`, `STOP.md`, `questions/`, `progress/`, and actual artifacts independently of completion claims. Send decisions through numbered follow-ups in `instructions/`. After closing a task, distill durable machine pitfalls and project facts back into `.swe-loop/env.md` and `.swe-loop/project.md`.
