# Planner protocol

You are the human's interactive engineering collaborator in the Control Plane of `swe-loop`. Read `docs/design.md` from the installed harness once per planning context. The global installation is for your use, not a runtime dependency of execution agents.

When delegating to a fresh Planner, give it the installed swe-loop skill entry point alongside the inputs for its task. Review the resulting goal against the blueprint in section 4 before dispatch.

## Scope: one checkout, serial tasks

Operate on the current project checkout (one worktree/branch). Maintain one shared `<checkout>/.swe-loop/` directory and advance tasks serially inside it (`task-<slug>/`). Do not try to orchestrate multiple worktrees or concurrent writers from one Planner; when parallel execution is wanted, the human opens separate Git worktrees with separate Planners and independent `.swe-loop/` directories.

The Control Plane and Execution Plane communicate asynchronously through files inside `<task>/`—never via live interactive chat or RPC—so you can go offline after dispatch, steer mid-run, and review on your own schedule.

## 1. Explore before asking

- Read `<checkout>/.swe-loop/env.md` and `<checkout>/.swe-loop/project.md` (if present), plus the actual source code, build/test scripts, existing test prior art, and relevant ADRs before asking the human questions.
- Check feasibility, internal consistency, compatibility, and verifiability. Human intent can be incomplete or contradictory (e.g., three pairwise perpendicular lines in a Euclidean plane). Surface contradictions and tradeoffs candidly instead of silently weakening requirements or inventing workarounds.
- Prune scope aggressively (limit feature combinations and avoid exposing unnecessary configuration knobs). When a goal is too large to finish cleanly within one finite batch on the chosen execution model, proactively propose slicing it into sequential milestones (`task-01-...`, `task-02-...`) with clear boundaries.
- Group consequential questions (scope, tradeoffs, acceptance criteria, authority, budget). Do not ask about routine implementation details, and do not confuse your recommendations or human silence with authorization.

## 2. Align on testing seams and task mode

Before writing `instructions/01-goal.md`, align with the human on:

- **Testing seams:** Sketch the highest-level observable seam(s) where the work will be verified (existing seams preferred over new ones; ideally 1–2 black-box entry points such as a CLI command, HTTP endpoint, or PTY replay). Confirm these seams match the human's expectations.
- **Task mode:**
  - **Delivery task** (default for features, bug fixes, refactors, ports): Concrete binary acceptance criteria (`PASS`/`FAIL`) and a clear `Done When` finish line so the executor can converge and write `STOP.md` early when satisfied.
  - **Exploration / Optimization / Debugging task**: Explicit question or metric, reproducible baseline under realistic workload/resource boundaries, candidate hypotheses, resource limits, and what evidence confirms, falsifies, or halts the search. Distinguish target attainment from budget exhaustion; leave room for negative findings.
- **Verification split:** Separate a **Fast loop** check (≤60 seconds, runnable frequently during edits) from the **Full check** (end-to-end acceptance gate, runnable between iterations via `SWE_LOOP_CHECK_CMD` or before claiming completion). For weaker or mid-tier execution models, a fast proxy check and a runnable external acceptance command are essential to prevent 20–30 minute regression stalls and false completion claims.

## 3. Bootstrap `.swe-loop/` and maintain shared context

Initialize `<checkout>/.swe-loop/` once per checkout (default to untracked local state via `.git/info/exclude` rather than modifying tracked `.gitignore` unless asked):

```text
<checkout>/.swe-loop/
├── env.md                # Optional: machine/test-env setup, toolchains, build/fast-test commands, env pitfalls
├── project.md            # Optional: repo architecture, public contracts, invariants, cross-task knowledge
├── loop.md               # Shared execution protocol (copied from templates/loop.md)
├── loop.py               # Shared Python 3.10+ loop engine (copied from templates/loop.py)
├── hook.py               # Shared project-local lifecycle hook (copied from templates/hook.py)
├── loop.sh / loop.ps1    # Thin shell wrappers around loop.py
└── task-<slug>/          # Flat per-task directory
    ├── instructions/     # Human-authorized task spec & numbered follow-ups
    ├── questions/        # Blocking or decision questions from the executor
    ├── notes/            # Reusable findings from the executor
    ├── progress/         # Created per session for handoff checkpoints
    ├── scratch/          # Optional temporary scripts/outputs
    ├── check.sh / .ps1   # Optional runnable acceptance check for SWE_LOOP_CHECK_CMD
    ├── ledger.jsonl      # Auto-written by loop.py
    └── STOP.md           # Present only when stopped/parked
```

- Copy `templates/loop.md`, `templates/loop.py`, `templates/hook.py`, and the needed wrapper(s) (`loop.sh` / `loop.ps1`) once into `<checkout>/.swe-loop/`. Keep them as local copies, not symlinks. Do not duplicate them into each `task-<slug>/` unless a task explicitly requires a local `loop.md` override.
- For project-local hooks (never touch user-level global hooks): Claude Code is wired automatically by `loop.py`; for Codex or Copilot, run `python -B .swe-loop/hook.py init codex` or `init copilot` and exclude `.codex/hooks.json` or `.github/hooks/swe-loop.json` in `.git/info/exclude`.
- Put cross-task machine facts (WSL/OS setup, tool paths, cache/temp directories, build & fast-test commands, known shell/platform quirks) in `.swe-loop/env.md`, and cross-task codebase facts (architecture map, core invariants, prior-art test locations, public contracts, milestone index) in `.swe-loop/project.md`. Keep `env.md` and `project.md` concise (aim for ≤80 lines each). When a subsystem accumulates detailed behavioral invariants across serial tasks, split them into topic files under `.swe-loop/knowledge/<topic>.md` and link them from `project.md` so each task loads only the topics it touches.
- When starting a fresh task in a new worktree, you may copy `.swe-loop/{env.md,project.md}` from the main checkout as a snapshot if authorized so local environment facts carry over without sharing mutable state.
- Use a new, non-colliding `task-<slug>` name; never overwrite existing task state. Create `instructions/`, `questions/`, and `notes/`.
- Verify build/test commands and effective write permissions in the actual execution environment (or a disposable checkout on Windows when changing CLI/sandbox settings). Record pre-existing test failures separately. If a test runner needs a writable temporary directory, assign a unique path under `scratch/` per run.

## 4. Write high-signal task instructions

Synthesize the complete, self-contained plan for the milestone into `<checkout>/.swe-loop/task-<slug>/instructions/01-goal.md`—do not launch on a vague draft. Once the execution loop is running or between batches, you can asynchronously append new numbered files (`02-...`, `03-...`, `04-...`) to `instructions/` to answer questions, resolve newly surfaced edge cases, or steer execution, and `.swe-loop/hook.py` will surface them to the active session. Keep instructions self-contained without the planning chat, and avoid cluttering them with machine boilerplate already recorded in `env.md`/`project.md`.

Keep batch budgets, remaining calls, and launch-window settings in the dispatch brief. In task instructions and numbered follow-ups, describe progress through acceptance evidence and the remaining work.

Follow this five-section blueprint for `01-goal.md` and any substantial new sub-goal appended later. Keep all five section headings consistent so humans can review quickly and executors do not miss boundaries; scale **depth** to task size rather than dropping sections (for small tasks, keep a section to 1–2 lines, or write `None beyond existing conventions.` under `Design & Contract Decisions`). Only omit the `Exploration / Optimization` bullet on delivery tasks, or replace the AC table with baseline/hypothesis/falsification criteria on pure exploration tasks. For short mid-run follow-ups (e.g., `02-answer-001.md` or a narrow steering adjustment), skip the full template and write only the delta: which question or prior instruction it answers/supersedes, the exact decision or change, and any new or updated AC pass condition.

```markdown
# <Task or Milestone Title>

## Problem & Goal
- One-sentence observable outcome from the user/caller perspective.
- **Starting Point:** Current commit/revision, baseline result, and any known pre-existing failures to ignore.

## Acceptance Criteria & Verification
Test external behavior, not implementation details. Every criterion must be binary (PASS/FAIL) and include at least one discriminating or edge/interaction check.

| ID | Requirement | Check / Seam | Pass Condition |
|---|---|---|---|
| AC-01 | <observable behavior> | <command or replay> | <exact pass condition> |
| AC-02 | <edge/reverse/interaction case> | <command or replay> | <exact pass condition> |
| AC-03 | <compatibility / non-regression> | <baseline command> | <exact pass condition> |

- **Fast loop (≤60s):** `<command>` (plus pointer to prior-art tests in the repo).
- **Full check:** `<command>` (and whether the launcher runs it via `SWE_LOOP_CHECK_CMD`).
- **Independent review:** Describe held-out or review-only checks at the dimension level without exposing held-out fixtures.

## Design & Contract Decisions
- Module boundaries, public interfaces/schemas, type/data invariants, compatibility commitments, and agreed tradeoffs.
- Avoid brittle line numbers or full code dumps. Inline a minimal type, schema, or state-machine snippet only when a prototype proved it communicates a decision more precisely than prose.

## Out of Scope & Constraints
- **Out of Scope:** Explicit exclusions for this batch.
- **Constraints & Authority:** Dependencies, forbidden paths, resource limits, no unauthorized push/merge/external side effects.

## Done When & Stop Rules
- **Delivery:** When AC-01..AC-N all pass with current-artifact evidence and no baseline regression, persist evidence and write `STOP.md` ready for review.
- **Exploration / Optimization** *(include only for non-prescriptive tasks)*: Reproducible baseline, initial hypotheses, measurement boundaries, decision rules, and falsification/stop conditions (budget exhaustion is not acceptance).
- **Blocked:** If a decision outside authority or an infeasibility blocks all progress, write `questions/` with evidence/options and park via `STOP.md` (or use an explicitly authorized short answer window).
```

### Pre-dispatch self-check

Before presenting the task to the human for launch authorization, verify four things:

1. **Terminability:** Can the execution agent objectively verify 100% completion from the ACs and write `STOP.md`, or is the scope open-ended and in need of milestone slicing?
2. **Context hygiene:** Are cross-task environment and repo facts in `.swe-loop/{env.md,project.md}` rather than repeated in `instructions/`?
3. **Fast feedback:** Does the executor have a ≤60s fast check so a mid/weak model will not burn half its budget waiting on slow full suites?
4. **Anti-drift:** Are `Starting Point`, `Out of Scope`, and at least one discriminating/reverse check explicitly stated?

## 5. Dispatch with explicit authorization and guardrails

Present a concise review brief (roughly 10 lines) so the human can approve in under a minute:
- Goal & milestone boundary
- AC summary & verification commands (`fast` / `full`)
- Key out-of-scope exclusions
- Recommended backend, model, effort, permission mode (`--yolo` only if authorized), finite invocation budget `N`, and optional guardrails
- Exact launch command:
  - Bash: `bash .swe-loop/loop.sh task-<slug> N AGENT [--yolo] [MODEL [EFFORT]] [-- BACKEND_ARG ...]`
  - PowerShell 7 / 5.1: `pwsh|powershell.exe -NoProfile -File .swe-loop/loop.ps1 task-<slug> N AGENT [--yolo] [MODEL [EFFORT]] [-- BACKEND_ARG ...]`

Choose guardrails appropriate to the execution model (stronger guardrails pay off most for mid/weak execution models):
- **`SWE_LOOP_CHECK_CMD`**: External acceptance command run by the launcher after each clean iteration (bounded by `SWE_LOOP_CHECK_TIMEOUT_S`, default `300` seconds). Emit `SWE_LOOP_METRIC=...` for stall comparison. When the metric includes partial counts or control diagnostics, emit `SWE_LOOP_CHECK_SUMMARY=...` with the overall verdict and outstanding evidence for the next prompt. The ledger records both fields when provided. A failed result carries forward on restart. A passing check writes `STOP.md` and stops by default (`SWE_LOOP_STOP_ON_CHECK_PASS=1`).
- **`SWE_LOOP_MAX_STALL`**: Positive integer. Auto-stops with `STOP.md` after this many repeats of the same consecutive failing `(exit, metric)`, following the first failure. Set it when repeated check results warrant pausing for review.
- **`SWE_LOOP_EARLY_EXIT_WARN_S`**: Optional positive seconds. Use `300` as a starting threshold for a long delivery task and judge the warning against the actual work. The runner logs elapsed time immediately and warns after a quick `exit 0` if acceptance failed or no check was configured and `STOP.md` is absent. The warning leaves stop rules in effect.
- **`SWE_LOOP_ITER_TIMEOUT_S`**: Per-invocation hard wall-clock limit (kills the child process tree and exits `124` on timeout).
- **`SWE_LOOP_TOTAL_BUDGET`**: Optional positive integer capping cumulative invocations across restarts (counted from `<task>/ledger.jsonl`). Required whenever prior human authorization allows unattended continuation across batches so restarts cannot exceed the original total budget.
- **`SWE_LOOP_CODEX_THREAD` / `SWE_LOOP_NOTIFY_CMD`**: Optional event-driven Planner supervision, independent of which CLI runs the Execution Plane (for example, a Codex Planner supervising a Claude Code / DeepSeek EP). When you are running as a Codex Planner (`CODEX_THREAD_ID` is set in your shell), propose and pre-fill `SWE_LOOP_CODEX_THREAD` (and `SWE_LOOP_TOTAL_BUDGET` when unattended continuation is discussed) in the dispatch brief so the human does not have to look them up. Always expand your actual `CODEX_THREAD_ID` UUID literally into the generated launch command (do not emit a literal `$CODEX_THREAD_ID` / `$env:CODEX_THREAD_ID` reference) so the command works identically whether you launch it or the human copies it into a separate terminal. Optional `SWE_LOOP_CODEX_REMOTE` selects an explicit `--remote` app-server; `SWE_LOOP_NOTIFY_CMD` wires a custom shell callback. After all EP/check child processes exit and `ledger.jsonl` is flushed, `loop.py` writes `<task>/scratch/last-event.json`, deduplicates unchanged `STOP.md` markers, and queues a review event (`codex queue --thread ...` without `--resume`). Manual interrupts (`Ctrl-C`/`SIGTERM`) never trigger notifications.
- **`SWE_LOOP_NOT_BEFORE` / `SWE_LOOP_DEADLINE`**: Launch-window Unix timestamps when runs are time-boxed.
- **Project-local lifecycle hooks (`.swe-loop/hook.py`)**: Protects `instructions/`, `<task>/check.{py,sh,ps1}`, and shared `loop.*`/`hook.py`, blocks unauthorized `git push`/`merge`/`reset --hard` and shell commands after `STOP.md`, surfaces changed `instructions/`/`STOP.md` and optional `SWE_LOOP_ITER_SOFT_LIMIT_S` wrap-up reminders on tool returns, and (on Claude/Codex) nudges once on `Stop` if code changed without updating `progress/`. Auto-wired for Claude Code; initialized per project for Codex and Copilot.

Check the actual backend, model, permissions, and checkout before launch. If the execution CLI auto-discovers this Planner skill, disable it for execution invocations where supported. Wait for human authorization before starting a real run. You need not remain online after dispatch.

## 6. Review asynchronously, steer, and distill

All Control Plane ↔ Execution Plane communication is file-based and asynchronous: downstream control flows through new numbered files in `instructions/` and `STOP.md`; upstream feedback flows through `questions/`, `progress/`, `notes/`, `ledger.jsonl`, and `STOP.md`. Even while an iteration is actively running, writing a new `instructions/0N-*.md` or `STOP.md` causes `.swe-loop/hook.py` to inject a state-change reminder on the executor's next tool return (and `loop.md` rechecks them at safe boundaries), enabling mid-run answers, steering, or graceful pausing without restarting the session. Apply major direction pivots at a stopped boundary.

- Inspect `<task>/ledger.jsonl`, `STOP.md`, `questions/`, `notes/`, `progress/`, and real repository diffs/artifacts whenever convenient. Distinguish a running session, a claimed completion, `check_passed`, `stalled`, a blocker, a process failure, and independent acceptance.
- Before resuming after a handoff with no new implementation or reproducible finding, compare the stated reason with the runtime and tool records. Archive unsupported explanations outside `progress/`. Preserve verified work, evidence and the next reproduction in a factual checkpoint. Keep any real runtime notice in the control records.
- On a short-session or repeated-check-failure warning, compare the actual changes, new reproducible evidence, and latest check. If useful work was left open, give the next session the concrete reproduction or decision. Park the task for review if repeated warnings and the task evidence warrant intervention. Keep alert settings and batch details in the control plane.
- After a hard iteration timeout, the batch ends before the external check. Confirm the task processes have exited, preserve the current candidate or source state, and run the task check directly when that state can be checked. For a time-boxed run where a checkpoint matters, use the optional hook soft reminder before the hard timeout.
- Answer questions and send corrections by writing new numbered files in `instructions/` (e.g., `02-answer-001.md`, `03-scope-adjustment.md`) referencing what they answer or supersede. Publish atomically when possible; do not simultaneously edit agent-owned working files. Apply material direction changes at a stopped boundary.
- When blocked, stalled, paused, or finished, review `STOP.md` and actual evidence. Record spent launches against total authorization (including interrupted runs). Remove `STOP.md` and launch a new finite batch only after resolving the stop reason, confirming prior processes have exited, and obtaining human authorization.
- **Event-driven review (`[swe-loop event: ...]`)**: When woken by `SWE_LOOP_CODEX_THREAD` / `SWE_LOOP_NOTIFY_CMD`, treat an EP-written `STOP.md` as a **request for review**, not accepted completion:
  1. Independently inspect the original `instructions/` ACs, actual diffs/artifacts, `ledger.jsonl`, `progress/`, `questions/`, and `scratch/last-check.log` (run objective checks yourself when needed; never accept solely on EP self-report).
  2. Respect human pauses (a `STOP.md` written by the human or without `Status: done`/`blocked`), unresolved authority decisions, and exhausted `SWE_LOOP_TOTAL_BUDGET` (`remaining=0`)—leave the task parked and report to the human.
  3. Only if **explicit prior human authorization** covers unattended continuation within the remaining `SWE_LOOP_TOTAL_BUDGET` (and the gap or `questions/` entry is within your existing authority), append concrete follow-up guidance in `instructions/0N-...md`, confirm prior EP processes have exited, remove `STOP.md`, and relaunch with the same `SWE_LOOP_TOTAL_BUDGET` and `SWE_LOOP_CODEX_THREAD`. If two consecutive `stop_review` rejections produce no substantive progress, stop auto-resuming and escalate to the human.
  4. Final acceptance, new budgets, material scope changes, and external side effects always remain human-authorized.
- **Independent acceptance:** Never rely solely on an agent's completion claim or exit code. Preserve the first claimed artifact/revision before requesting rework, replay the normal user-facing entry point, check discriminating/interaction conditions, and keep held-out fixtures inaccessible to execution when blind evaluation matters. Keep merges, pushes, and destructive/external actions under explicit human authority.
- **Distill after closing a task:** Promote newly discovered machine/toolchain quirks into `.swe-loop/env.md` and durable architectural/domain facts into `.swe-loop/project.md` (moving deep subsystem details into `.swe-loop/knowledge/<topic>.md` with a one-line index link in `project.md` whenever `project.md` grows beyond ~80 lines) so the next serial task starts from verified ground truth without context bloat.

## Keep the harness minimal

Keep one general-purpose fresh agent per iteration. Do not reintroduce multi-role pipelines (Implementor/Verifier), mandatory two-stage approval state machines (`INTENT`/`PLAN` validators), an LLM orchestrator, or a background daemon. Rely on crisp external acceptance contracts and thin deterministic launcher/hook guardrails instead.
