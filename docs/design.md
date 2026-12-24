# swe-loop: design

[Planner protocol](planner.md) · [Project-local hooks](hooks.md)

## 1. Purpose and design stance

swe-loop is a protocol-based harness for long-running software engineering and research tasks. It combines a human-guided, interactive Control Plane with a task-local, file-backed Execution Plane. It is intended to be used and evaluated, not to claim a proven autonomous software development system.

Two objectives have equal priority:

1. **Task Reliability**: deliver useful work that satisfies the real requirements, is supported by evidence, and does not create excessive regressions, design drift or rework.
2. **Human Attention Scalability**: enable one person to steer several useful tasks without spending the day responding to frequent synchronous prompts from one coding-agent session.

The second objective is not simply making agents faster or running more agents. A task that writes a large amount of unreviewable code can create more human work than it saves. The human should be able to design a task, authorize a bounded run, switch to another task, inspect the first task when convenient, answer its questions and decide when to accept the result.

Human participation and human-agent synchronization are distinct. A human can participate extensively, even frequently, without having to be continuously available to a specific agent process. We want to preserve decision authority and necessary review while reducing forced waiting, attention fragmentation and repetitive operator work. Full autonomy is not a design goal.

The design principle is **standardize communication, not the workflow**. The project and task determine how much planning, documentation and experimentation are necessary. The harness supplies a stable communication convention and a short-lived execution unit, not a prescribed software development process.

## 2. Design principles

### 2.1 Execution Plane principles

The Execution Plane is intentionally minimal: a finite outer loop launches one fresh, noninteractive coding-agent session at a time, and all cross-session state lives in local files under `.swe-loop/`.

Three core principles shape execution:

1. **Fresh sessions, bounded batches**: Each invocation starts with a clean context window and relies on the coding agent's own internal reasoning/tool/test loop. Context never accumulates stale debugging transcripts across iterations, and a finite budget `N` bounds unattended work.
2. **State lives in files**: Objectives, constraints, questions, checkpoints, and reusable discoveries are plain Markdown files alongside the real repository code. Any session (or human) can inspect state directly, steer asynchronously, or resume from a checkpoint without replaying chat history.
3. **Deterministic guardrails, not heavyweight orchestration**: Reliable delivery depends on clear acceptance criteria, reproducible testing seams, and objective verification—not multi-role agent pipelines or LLM schedulers. Where mid-tier or economical execution models need stronger convergence support, the harness adds thin, deterministic, testable mechanisms: an external acceptance check (`SWE_LOOP_CHECK_CMD` with timeout), a stall breaker (`SWE_LOOP_MAX_STALL`), hard/soft iteration timeouts, and project-local lifecycle hooks (`hook.py`).

### 2.2 Control Plane principles

The Control Plane separates high-uncertainty design and human decision-making from bounded execution. Its purpose is to clarify objectives, explore technical alternatives, set scope and resource limits, define appropriate evidence for acceptance, and steer ongoing tasks through feedback. The human retains authority over material decisions and final acceptance. The Planner can assist with all these activities without remaining online during execution.

Task state is externalized into files, so execution can use isolated, replaceable sessions and recover from a checkpoint without replaying a conversation. A Planner may be reused across related tasks to retain strategic project knowledge; implementation and debugging histories need not be carried across unrelated tasks. Objective evidence and feedback guide correction and review. High-capability intelligence can concentrate on design and decisions, while each task may use a suitable lower-cost execution model.

The design is deliberately flexible: a simple task may need a single instruction file, while a difficult task may benefit from a detailed design, test strategy or explicit human approval of particular decisions. Write whatever is useful in `instructions/`; there is no prescribed document hierarchy, approval sequence or machine-readable artifact meaning. The communication interface is stable, while the engineering process is task-specific.

## 3. Architecture

```mermaid
flowchart LR
    H[Human] <--> P[Planner]
    subgraph CP[Control Plane]
        P
    end
    subgraph S[Checkout .swe-loop/ State]
        SH["Shared: env.md, project.md, loop.md, loop.py, hook.py, wrappers"]
        T1[task-01-...]
        T2[task-02-...]
    end
    subgraph EP[Execution Plane]
        E[loop.py: one active task at a time]
    end
    P <--> SH
    P <--> T1
    P <--> T2
    SH --> E
    T1 <--> E
```

**Control Plane**: an interactive human and a Planner (typically a capable coding-agent session) operating on one project checkout/worktree. They explore the repository first, align on high-level testing seams and binary acceptance criteria, prune scope into bounded milestones, maintain shared checkout context (`env.md`, `project.md`), and review or steer tasks asynchronously. For parallel tasks, the human opens separate Git worktrees with separate Planners rather than orchestrating multiple worktrees from one Planner.

**Persistent State**: one local `.swe-loop/` directory per checkout. Its root holds the shared execution protocol (`loop.md`), Python 3.10+ loop engine (`loop.py`), project-local lifecycle hook (`hook.py`), thin shell wrappers (`loop.sh`/`loop.ps1`), and optional cross-task context (`env.md`, `project.md`). Tasks sit flat as sibling `task-<slug>/` directories advanced serially over time. State supplements real code, test results, experiment outputs, and environment; Markdown does not replace those artifacts.

**Execution Plane**: `loop.py` (invoked directly or via thin `loop.sh`/`loop.ps1` wrappers) runs fresh, noninteractive coding-agent invocations for one named task (`TASK N AGENT ...`), appends immediate-flush events to `<task>/ledger.jsonl`, auto-wires Claude hooks, and supports optional deterministic guardrails (external acceptance check `SWE_LOOP_CHECK_CMD`, stall breaker `SWE_LOOP_MAX_STALL`, per-iteration timeout `SWE_LOOP_ITER_TIMEOUT_S`). No dedicated implementor/verifier roles or LLM orchestrator are required.

The boundaries are intentional. The Planner is harness-aware and task/project-aware; the execution agent is task-aware and needs only the shared protocol/context, its task workspace, actual code, and tools. The shell enforces deterministic guardrails without semantic judgment. Logical separation does not enforce OS permissions; CLI sandboxes and checkout isolation still matter.

## 4. Installation and workspace layout

From the source checkout, run `bash install.sh`, `pwsh -File install.ps1` or `powershell.exe -File install.ps1` to install the control plane as the user-level `$swe-loop` skill for Codex. It contains the Planner protocol, design and hook documentation, and execution templates (`loop.md`, `loop.py`, `hook.py`, `loop.sh`, `loop.ps1`). The Planner copies templates once into `<checkout>/.swe-loop/`. Execution sessions need only the project and local `.swe-loop/` state. For updates use `--update` in Bash and `-Update` in PowerShell. Existing checkouts retain their own copies.

```text
swe-loop/
├── SKILL.md
├── agents/openai.yaml
├── install.sh / install.ps1
├── README.md
├── docs/
│   ├── design.md
│   ├── planner.md
│   └── hooks.md
├── templates/
│   ├── loop.md
│   ├── loop.py
│   ├── hook.py
│   └── loop.sh / loop.ps1
└── tests/
    ├── install.sh / install.ps1
    ├── smoke.sh / smoke.ps1
    └── test_hooks.py
```

The Planner initializes one `.swe-loop/` under the project checkout with flat serial task directories:

```text
project/
├── src/                         # actual project, any layout
└── .swe-loop/
    ├── env.md                   # optional: machine/test-env setup, toolchains, build/fast-test commands, pitfalls
    ├── project.md               # optional: concise index of repo architecture, public contracts, invariants (<=80 lines)
    ├── knowledge/               # optional: deeper subsystem/milestone invariants linked from project.md
    ├── loop.md                  # shared execution protocol (copied once from templates)
    ├── loop.py                  # shared Python 3.10+ loop engine (copied once from templates)
    ├── hook.py                  # shared project-local hook for Claude/Codex/Copilot (copied once from templates)
    ├── loop.sh                  # or loop.ps1, thin wrapper around loop.py
    ├── task-01-pipe-io/         # flat per-task directory (recommended prefix: task-<slug>)
    │   ├── instructions/        # human/Planner-authorized spec & numbered follow-ups
    │   │   └── 01-goal.md
    │   ├── questions/           # blocking or decision questions
    │   ├── notes/               # reusable findings
    │   ├── progress/            # per-session checkpoints (created as needed)
    │   ├── scratch/             # optional temporary scripts & raw logs
    │   ├── todo.md              # optional working state
    │   ├── decisions.md         # optional
    │   ├── check.py             # optional external acceptance check (.py/.sh/.ps1) for SWE_LOOP_CHECK_CMD
    │   ├── ledger.jsonl         # immediate-flush launcher event record
    │   └── STOP.md              # present only when parked/stopped
    └── task-02-file-safety/     # next serial task in the same checkout
```

Minimum bootstrap: `.swe-loop/loop.md`, one shared launcher, and a `task-<slug>/` directory containing `instructions/` (with actionable acceptance criteria), `questions/`, and `notes/`. Execution sessions read `env.md` and `project.md` from `.swe-loop/` when present, with task-local `instructions/` overriding on any conflict. A task may include its own `task-<slug>/loop.md` only when a local protocol override is explicitly needed. The launcher locates `<checkout>` one directory above `.swe-loop/`.

The Planner copies the protocol and launcher locally rather than symlinking to the global installation. Default state is untracked via `.git/info/exclude`; the harness never automatically edits `.gitignore`, commits, pushes, or uploads. After closing a task, the Planner distills durable machine pitfalls and project facts back into `.swe-loop/env.md` and `project.md` for subsequent serial tasks.

## 5. Files are a communication interface

```mermaid
flowchart LR
    H[Human and Planner] --> I[instructions/]
    I --> A[Current fresh session]
    A --> Q[questions/]
    Q --> H
    A --> N[notes/]
    N --> H
    A <--> S[Working state]
    N --> F[Later fresh session]
    S --> F
    I --> F
```

| Local file or directory | Purpose | Ownership convention |
|---|---|---|
| `instructions/` | Objectives, constraints, design, evidence expectations, new guidance and authorized answers | Human/Planner write; agent reads |
| `questions/` | Requests for a decision, blockers, alternatives and evidence | Execution agent writes/updates; human/Planner reads |
| `notes/` | Reusable discoveries, experiment findings, failure causes and links to evidence | Agent writes; future sessions and human read |
| `todo.md` | A current, revisable work queue | Agent-maintained, optional |
| `decisions.md` | Decisions actually made and why, within authorized scope | Agent-maintained, optional |
| `progress/` | Per-session results, evidence, limits and next work | Agent appends unique records |
| `scratch/` | Disposable or intermediate scripts, data and exploration | Agent-managed, optional |
| `loop.md`, launcher | Local execution contract and launch command | Human/Planner own |
| `STOP.md` | Park/stop marker and a reason for review | Either may create; only human/Planner clears after review |

Ownership is a natural-language contract, not a file ACL. Humans may inspect any state; the Planner should normally communicate changes through `instructions/` instead of racing an agent to rewrite its working queue. Decisions already authorized are not silently replaced by agent-owned records. No metadata schema or naming parser exists.

### 5.1 Instructions are flexible, not a fixed artifact workflow

For a typical milestone, `instructions/01-goal.md` holds the complete initial plan, and later numbered files (`02-...`, `03-...`) carry async answers, steering updates, or substantial new sub-goals (extra upfront docs may still be added when genuinely needed). The Planner can add an explicit approval step when a task warrants one; there is no programmatic gate. The only requirement is that the execution agent can recover the authorized objective, scope, constraints, necessary context, expected evidence, decision boundary and relevant resource limits from local instructions. A discussion in the Planner's chat is not yet persistent authorization. Do not launch on draft or contradictory instructions.

Prefer adding dated or numbered follow-ups rather than erasing history. A new instruction should explicitly reference a question and say which older guidance it changes. Numbers help ordering but do not magically resolve contradictions. Material changes in scope or direction should be applied at a stopped boundary. A currently running session may not observe a just-written file until it rereads it or exits. Publish complete files (write a temporary file then rename/move it into place where practical); avoid two writers editing the same file. An agent must not assume unanswered questions are approvals.

Example, illustrative only:

```markdown
# 01-goal.md
Improve the GEMM kernel on the target GPU without changing the public API.
Keep the existing precision requirements. Establish a reproducible baseline,
run the reference correctness tests, and report measured throughput with the
same shapes and environment. Do not introduce new dependencies or change
precision without asking. Do not merge or push. GPU experiment budget: as agreed.
```

If an experiment reveals an accuracy/performance tradeoff:

```markdown
# questions/003-precision.md
Open. Existing instructions require the current accuracy tolerance.
A lower-precision accumulation path appears faster; evidence: notes/accumulation.md.
Decision needed: may the tolerance change? Recommendation: keep it unless the
application owner approves a different requirement. The production path is
blocked on this decision; profiling of the existing path remains possible.
```

Human-approved follow-up:

```markdown
# instructions/02-answer-003.md
Answer to questions/003-precision.md: retain the original tolerance.
This confirms 01-goal.md. Reject the lower-precision path if it cannot pass
the reference test. Continue the independent profiling work.
```

### 5.2 Memory and evidence

`progress/` answers what happened in an iteration; `notes/` answers what we learned that will matter later; `decisions.md` records an actual decision; `todo.md` captures what remains. These are complementary, not mandatory duplicates. No per-iteration note is required if nothing reusable was learned. Save commands, inputs, revisions, environments and output locations when relevant, so a fresh session can reproduce or check the conclusion. Keep records concise; do not substitute a long prose report for a test or measured result. Persist only what is needed and appropriate; do not store secrets in state or commit sensitive logs.

## 6. Control Plane lifecycle

```mermaid
flowchart TD
    H[Human and Planner discuss] --> B[Bootstrap local workspace]
    B --> I[Write agreed instructions]
    I --> N[Agree backend and finite budget]
    N --> L[Launch task-local loop]
    L --> R[Review state and evidence when convenient]
    R --> D{Human decision}
    D -->|More work| U[Append authorized instructions if needed]
    U --> N
    D -->|Accept| A[Accept and integrate or archive]
```

1. The Planner understands the global design and project context. It asks for information only when needed; discuss the actual engineering tradeoffs rather than filling in a template.
2. Agree on the task and authority. Bootstrap a uniquely named directory and copy the local protocol/launcher. Write instructions with the depth justified by the task. The human may choose to review them before dispatch; never treat unapproved recommendations as permission.
3. Choose an execution backend/model, checkout, permissions, finite `N` and relevant per-session or resource limits. Launch in a separate terminal or explicitly authorized OS-managed process. The harness itself is foreground-only. No implicit process persists merely because a Planner says it launched one.
4. The human/Planner may inspect state while running, answer questions, or leave the task entirely. Review when convenient; no per-iteration meeting is required. To apply a major design change, stop at a safe boundary and coordinate the change.
5. When finished, parked, failed, or budget-exhausted, inspect the actual evidence. Decide whether to continue, adjust instructions and resources, abandon, or accept. A completion claim is not final acceptance. Merge/integration remains explicitly human-authorized; archive task state if useful.

A Planner can be a long-lived session for a related workstream. Strategic context (architecture, project constraints, long-term preferences and prior decisions) is valuable across tasks; detailed implementation tool traces often are not. Distill critical project knowledge into `.swe-loop/env.md`, `.swe-loop/project.md` (kept concise), and `.swe-loop/knowledge/`, and task knowledge into the relevant task workspace. Change Planner when workstreams diverge or context becomes stale. Fresh Planner recovery may not be identical to its old reasoning, but the task should not depend on it staying online.

## 7. The execution loop

There are two nested loops. An **inner loop** is the coding agent's existing reasoning/action/observation cycle within one invocation. An **outer loop** is the shell repeatedly calling that executable. The shell does not implement the agent's tools, reasoning, context compaction, planning or tests.

```mermaid
flowchart TD
    S[Start finite batch] --> C{Budget left and no STOP?}
    C -->|Yes| A[Fresh noninteractive session]
    A --> R[Recover local state]
    R --> W[Choose one useful item]
    W --> V[Work and verify]
    V --> P[Persist checkpoint and optional STOP]
    P --> E[Exit session]
    E -->|Success| C
    E -->|Process failure| X[Exit batch for inspection]
    C -->|No| X
```

The iteration unit is a useful result or meaningful checkpoint, not a fixed TODO entry, time, token count or line count. It could be a tested implementation, a root-cause diagnosis, a regression test, a benchmark or a well-documented failed experiment. A small task may be completed in one session; a large item can span several. An agent can change its working queue as evidence changes without silently changing the task's authorized scope. Each session reads current instructions first, then selectively relevant state and code, avoiding replay of the entire history. It should leave enough evidence and information for a new session to proceed.

The shared `loop.md` template explains the behavior and termination convention. The launcher supplies `Task workspace` (the absolute task path), `Shared workspace` (`.swe-loop/`), an optional `Check status` line, and `loop.md` as the prompt, starting the external executable in `<checkout>` (one directory above `.swe-loop/`). For delivery tasks, record a checkpoint when an AC turns green and keep working toward the whole milestone within the current session.

The essential shell logic remains concise:

```bash
for ((i=1; i<=n; i++)); do
    [[ ! -e "$task/STOP.md" ]] || break
    prompt=$(printf 'Task workspace: %s\nShared workspace: %s\n\n' "$task" "$shared"; cat -- "$protocol")
    "$@" "$prompt"
done
```

Both Bash and PowerShell launchers use `TASK N AGENT [--yolo] [MODEL [EFFORT]] [-- BACKEND_ARG ...]` (for example, `bash .swe-loop/loop.sh task-01-pipe-io 6 codex gpt-6.2-sol high`). `TASK` accepts either a bare directory name inside `.swe-loop/` or an explicit path. The launcher uses `N` as a launch cap. Every completed invocation immediately flushes one JSON line with its recorded outcome to `<task>/ledger.jsonl`. The launcher halts the batch on nonzero child exit or timeout.

Optional deterministic guardrails (configured via environment variables; unset preserves minimal behavior) help mid-tier and weaker execution models converge:
- `SWE_LOOP_CHECK_CMD`: runs from `<checkout>` after each `exit 0` invocation, preserving any agent-written `STOP.md`, and writes its combined output to `<task>/scratch/last-check.log`. Records `SWE_LOOP_METRIC=...` (or the last non-empty output line outside the summary) for repeated-failure comparison. An optional `SWE_LOOP_CHECK_SUMMARY=...` is recorded separately and takes precedence in `Check status:`. A restarted batch receives the latest result if it failed. Auto-stops with `STOP.md` (`reason=check_passed`) on check exit `0` unless `SWE_LOOP_STOP_ON_CHECK_PASS=0`. Bounded by `SWE_LOOP_CHECK_TIMEOUT_S` (default `300` seconds; kills the check process tree and records `exit=124` on hang).
- Repeated failing checks with identical `(exit, metric)` emit a stderr warning in a continuing batch. `SWE_LOOP_MAX_STALL` optionally auto-stops with `STOP.md` (`reason=stalled`) after the configured number of repeats following the first failure.
- `SWE_LOOP_EARLY_EXIT_WARN_S`: optionally emits a stderr warning when a child exits successfully before the configured duration and acceptance failed or no check was configured. An existing `STOP.md` suppresses the warning. A warning prompts control-plane review of the check result and task evidence.
- `SWE_LOOP_ITER_TIMEOUT_S`: enforces a hard per-invocation wall-clock timeout, kills the child process tree, and exits `124` (`reason=iter_timeout`). Pair with `SWE_LOOP_ITER_SOFT_LIMIT_S` in `hook.py` for graceful wrap-up reminders.
- `SWE_LOOP_TOTAL_BUDGET`: optionally caps cumulative invocations across restarts by counting existing entries in `<task>/ledger.jsonl` before launching new iterations (`reason=total_budget_exhausted`).
- `SWE_LOOP_CODEX_THREAD` / `SWE_LOOP_NOTIFY_CMD`: optional deterministic boundary notification invoked by `loop.py` after all child processes have exited and `ledger.jsonl` is flushed (suppressed on manual `interrupted` exits and deduplicated for unchanged `STOP.md` markers). `SWE_LOOP_CODEX_THREAD` calls `codex queue --thread <ID> --message ...` (without `--resume`) to wake an idle interactive Codex Planner TUI regardless of which CLI runs the Execution Plane; `SWE_LOOP_NOTIFY_CMD` invokes a generic shell callback with `SWE_LOOP_EVENT_FILE` pointing to `<task>/scratch/last-event.json`.
- `SWE_LOOP_NOT_BEFORE` / `SWE_LOOP_DEADLINE`: guard launch eligibility per invocation. See [README.md](../README.md) for full details.

## 8. Feedback, blockers and stopping

Compiler, test and benchmark output inform the current session. Notes and progress inform future sessions. Questions bring unresolved decisions to the human. The Control Plane writes answers, review findings and corrections in instructions. The current session can act on an applicable answer within its authority. Material changes to scope or direction wait for a stopped boundary. Independent review can take place after a run.

```mermaid
flowchart TD
    A[Agent encounters uncertainty] --> D{Can resolve with evidence within authority?}
    D -->|Yes| T[Experiment or test and record]
    D -->|No| Q[Write or update question]
    Q --> W{Other useful authorized work?}
    W -->|Yes| T
    W -->|No| C[Save checkpoint and recheck with any authorized answer window]
    Q -.-> H[Human reviews when convenient]
    H --> I[Write authorized answer in instructions]
    I -.-> C
    C --> V{Current session may continue?}
    V -->|Yes| T
    V -->|No| S[Write STOP and exit]
    S --> R[Review before any restart]
```

A question can be **local** (one dependent item is blocked; independent authorized work remains) or effectively **global** (nothing meaningful can advance safely). The protocol asks the agent to continue only useful independent work for the former, and to park for the latter. Do not perform expensive speculative work based on unauthorized decisions. When waiting, avoid repeatedly writing the same question. A question may later be resolved by evidence, be superseded, or become obsolete. Maintain its current context and history; the human or later agent must check whether an answer still applies before acting. Questions use the task files and their recorded history.

When the Control Plane plans to follow a task actively, it can authorize a short answer window in the instructions before dispatch. It runs from publication of a blocking question. After saving its checkpoint, the current session can wait once for the remaining time within its budget. Check for a stop request and an applicable written decision before continuing or parking. A supported backend can optionally surface task-file changes at a tool boundary. The session still reads the task files for instructions and authority.

`STOP.md` is the file-based stop/park convention. Its content is for humans and agents, not the shell. Reasons include claimed completion awaiting review, global blocker, insufficient authority or human pause. Include evidence and the requested next action. The launcher uses the file’s existence **before starting the next session** to gate launches and records its presence alongside a nonzero child exit. A file created during a session does not kill it. The protocol asks the agent to respect a stop at safe checkpoints, but it may not see it immediately. Avoid changing material instructions while the previous process is active; for urgent stopping use OS controls, then inspect partial changes. After the prior loop has exited, only the human/Planner should remove `STOP.md`, and only after handling its reason and authorizing another run. No polling, background daemon, or automatic spin while parked; when configured (`SWE_LOOP_CODEX_THREAD` or `SWE_LOOP_NOTIFY_CMD`), `loop.py` emits a one-shot boundary notification after exiting so an interactive Planner can review the files without manual polling, while leaving the task safely parked if delivery fails or the Planner is closed. If the agent fails to write STOP despite a blocker, it can still waste the remaining budget. This is an acknowledged experimental limitation.

The shell returning success merely says the invocations finished normally or no more were launched. It does not mean tests passed or task accepted. A nonzero child exit stops the batch; inspect working changes and notes before retrying. Interrupted writes and partial changes can survive, so recover from actual code and records, not assumptions. If the batch ran out of budget, review the state before authorizing another one. Count all fresh starts, including interrupted sessions, against the task’s total authorization.

## 9. Human attention, serial tasks, and parallel worktrees

One Planner operates on one checkout/worktree, advancing flat tasks serially under `.swe-loop/task-<slug>/` with shared `env.md`, `project.md`, `loop.md`, and launcher. Use a strong model in the Control Plane to explore the repo, define testing seams and binary acceptance criteria, and review independently; use more economical models in the Execution Plane backed by optional external checks, stall breakers, and timeouts.

When concurrent writing tasks are needed, the human creates separate Git worktrees/branches, each with its own `.swe-loop/` and its own Planner (optionally copying `.swe-loop/{env.md,project.md}` as a snapshot on setup). There is no cross-worktree orchestrator, lock manager, or worktree manager. Merge conflicts, shared GPU/disk capacity, and rate limits remain host/human responsibilities.

## 10. What the harness enforces and what it does not

| Mechanism | Actual mechanism in this package | Boundary |
|---|---|---|
| Finite iteration budget | Python `loop.py` (`for` loop via thin `loop.sh`/`loop.ps1`) | Counts invocations in this batch; optional `SWE_LOOP_TOTAL_BUDGET` enforces a cumulative cap across restarts via `ledger.jsonl` |
| Event-driven Planner notification (opt-in) | `SWE_LOOP_CODEX_THREAD` (`codex queue`, no `--resume`) and/or `SWE_LOOP_NOTIFY_CMD` at `loop.py` batch exit | Records `<task>/scratch/last-event.json`, deduplicates unchanged `STOP.md`, skips manual interrupts; delivery is not proof of Planner execution |
| Early stop | Launcher tests `STOP.md` at boundaries; hook blocks new shell calls if `STOP.md` appears mid-run | Does not kill an already-running command without timeout/OS control |
| Per-iteration hard timeout (opt-in) | `SWE_LOOP_ITER_TIMEOUT_S` kills child process tree | Opt-in (`taskkill /T /F` on Windows, `killpg` on POSIX) |
| External check & stall breaker (opt-in) | `SWE_LOOP_CHECK_CMD` (`SWE_LOOP_CHECK_TIMEOUT_S`, default `300s`) + `SWE_LOOP_MAX_STALL` + `ledger.jsonl` | Mechanical exit/metric check only, no semantic inference |
| Project-local lifecycle hooks | `.swe-loop/hook.py` (Claude auto-wired; Codex & Copilot project-local init) | Protects `instructions/`, `check.{py,sh,ps1}`, `loop.*`, `hook.py`; guards `git push`/`STOP.md`; reminds on state/soft-limit; nudges once on `Stop` when code/HEAD changed without `progress/` |
| Process failure | Child exit checks in `loop.py` | No semantic failure detection |
| Fresh invocation | New external CLI process per iteration | Backend flags/config can change semantics |
| State recovery | Shared `env.md`/`project.md` + task files + `Check status` | No schema/required-field validator |
| Human authority | Planner/agent protocol, pre-tool guards, and CLI permissions | Not an OS-level security sandbox |
| Parallel isolation | Separate worktree + `.swe-loop/` + Planner per concurrent task | No lock manager or conflict resolution |

Do not add multi-role pipelines (Implementor/Verifier), mandatory approval state machines (`INTENT`/`PLAN` validators), an LLM orchestrator, a task DAG, a global dashboard, auto-commit/merge/push, or a background daemon. Keep only thin, deterministic, testable guardrails. The included smoke tests verify launcher and hook mechanics, not LLM compliance.

## 11. How to evaluate the experiment

Use actual tasks you want to complete, not only trivial demos. First validate the backend's fresh-session mode, write permissions, execution location, budget and local state with a small disposable repository. Then run multiple single tasks, then concurrent independent tasks and delayed feedback scenarios. Use comparable task categories and evaluation criteria when comparing with an interactive baseline or another execution workflow. Avoid presenting different task difficulty or model cost as a harness effect.

| Task category | Independent end-of-run evidence |
|---|---|
| New feature | Behavioral acceptance and regression tests |
| Debug | Reproducer, root cause, fix and regression test |
| Performance | Baseline and same-condition measurements; correctness preserved |
| Refactoring | Behavior and compatibility retained; quality review |
| Cross-language rewrite | Reference results or differential tests |
| Research/exploration | Reproducible experiments, useful positive/negative findings |

Assess reliability (acceptance, regressions, scope adherence, false completion, verification quality, rework) and attention scalability (human active time including final review and integration, forced interruptions, synchronous waiting, useful unattended time, accepted throughput, concurrent work in progress, pending review debt). Record model/backend, costs or tokens where obtainable, invocation counts and elapsed time. Track questions, repeated work, blocks and whether state sufficed for a fresh session. Use comparable budgets or report differences. Count verified useful outcomes, not raw commits or completed checkboxes.

Independent tests or a separate evaluator after a batch can assess results without becoming a permanent Execution Plane role. Try delaying an answer while another independent task runs, pausing and resuming, and starting a new session with no transcript. Observe whether the agent respects instruction boundaries and can reconstruct state. Report actual failures, including cases where manual work was simply deferred. A high rate of agent-reported completion with poor acceptance is evidence against this experiment.

A useful qualitative objective is verified useful work per unit of human active time, subject to reliability, resource and integration constraints. Do not reduce complex outcomes to an unsupported numerical score. The human retains the right to intervene or accept incomplete results deliberately.

Potential targeted changes if evidence warrants them:

| Observed problem | Possible experiment (not implemented) |
|---|---|
| False completion or unreliable self-check | Independent review/Verifier or stronger task tests |
| Scope drift or unauthorized decisions | More explicit instruction boundaries, hard gate if needed |
| Repeated or stale questions | Better question evidence and lifecycle conventions |
| Lost state or duplicated experiments | Better local notes/checkpoint protocol |
| Repeated low-value iterations | Stop/measure progress more strictly |
| Conflicting changes | Stronger checkout/resource isolation |
| Low-cost model cannot resolve repeated failures | Better instructions or higher-capability execution backend |
| Human overwhelmed by many tasks | Planner-assisted batching of review and open questions |

Change one relevant mechanism at a time when possible, measure before/after, and preserve the simplicity of the baseline. Reliable delivery is the prerequisite for scaling; asynchronous communication is the means; human attention is the bottleneck.

## 12. Implementation status

The package provides the shared execution protocol (`loop.md`), Python 3.10+ loop engine (`loop.py`) with thin wrappers for Bash, PowerShell 7, and Windows PowerShell 5.1 (`loop.sh`/`loop.ps1`), the unified project-local lifecycle hook (`hook.py`), the Planner protocol (`docs/planner.md`), installers, documentation, and offline smoke/unit tests. The launcher applies a finite batch budget, the stop/fail convention, optional deterministic guardrails, and any configured launch window. The human/Planner creates workspaces rather than a task-management application. See [README.md](../README.md) for invocation and test status. Validate the real CLI, permission behavior, shell environment, and task quality locally before allocating substantial budgets.

CLI reference links for local compatibility checks: [Claude Code CLI reference](https://code.claude.com/docs/en/cli-reference), [Codex CLI reference](https://developers.openai.com/codex/cli/reference). CLI options may change. Choose a real backend that supports the noninteractive fresh-session contract. The harness has no dependency on these websites at runtime.
