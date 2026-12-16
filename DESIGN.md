# swe-loop: design

[中文设计文档](DESIGN_zh.md) | [Planner protocol](planner.md)

## 1. Purpose and design stance

swe-loop is a protocol-based harness for long-running software engineering and research tasks. It combines a human-guided, interactive Control Plane with a task-local, file-backed Execution Plane. It is intended to be used and evaluated, not to claim a proven autonomous software development system.

Two objectives have equal priority:

1. **Task Reliability**: deliver useful work that satisfies the real requirements, is supported by evidence, and does not create excessive regressions, design drift or rework.
2. **Human Attention Scalability**: enable one person to steer several useful tasks without spending the day responding to frequent synchronous prompts from one coding-agent session.

The second objective is not simply making agents faster or running more agents. A task that writes a large amount of unreviewable code can create more human work than it saves. The human should be able to design a task, authorize a bounded run, switch to another task, inspect the first task when convenient, answer its questions and decide when to accept the result.

Human participation and human-agent synchronization are distinct. A human can participate extensively, even frequently, without having to be continuously available to a specific agent process. We want to preserve decision authority and necessary review while reducing forced waiting, attention fragmentation and repetitive operator work. Full autonomy is not a design goal.

The design principle is **standardize communication, not the workflow**. The project and task determine how much planning, documentation and experimentation are necessary. The harness supplies a stable communication convention and a short-lived execution unit, not a prescribed software development process.

## 2. Inspiration and design principles

### 2.1 Chen Lequn's disclosed approach

The direct inspiration is Chen Lequn's AgentSys talk about building Lotus, a large-model training framework, with coding agents. The talk took place on November 17, 2026; the written material is dated December 10, 2026. Our interest here is the agent loop, not Lotus's distributed-training architecture or performance claims.

Primary material: [Chinese talk transcript](https://abcdabcd987.com/2026/12/10/lotus-2611-agentsys/), [English transcript](https://le.qun.ch/en/blog/2026/12/10/lotus-2611-agentsys/), [Slide 27](https://abcdabcd987.com/images/20261210-lotus-2611-agentsys/slide_27.png), [Slide 28](https://abcdabcd987.com/images/20261210-lotus-2611-agentsys/slide_28.png).

Slide 27 shows this explicitly simplified outer loop:

```bash
for iteration in $(seq 1 "$N"); do
    claude -p "$(cat loop.md)"
    # record, commit, sync
done
```

The slide gives three short principles: "Fresh session.", "One useful next item.", "State lives in files." The difficult part, as the talk emphasizes, is the task and its feedback, not the loop. A single session can use the coding agent's existing internal reasoning/tool/test loop; it is not one model inference or one tool call.

Slide 28 depicts the following directory (example filenames retained):

```text
loop/
├── loop.sh
├── loop.md
├── instructions/
│   ├── 01-project-goal.md
│   └── 02-followup-iter-100.md
├── questions/
│   └── 002-bf16-grad-reduce.md
├── notes/
│   └── 21-m6-bf16-grad-reduce.md
├── todo.md
├── decisions.md
├── progress/
│   └── iter-101.md
└── scratch/
```

The speaker describes `instructions/` as human input, `questions/` as requests to the human for answers or decisions, and `notes/` as material for the human and later sessions. The remaining files are agent bookkeeping. He reports using this small setup for substantial framework construction and research. The example follow-up filename suggests that guidance can be added after many iterations.

What is **not** established by these slides and the quoted explanation: the actual `loop.md` text; exact launch, logging, commit and sync behavior; termination, budget and failure policy beyond the simplified slide; how questions expire or are resolved; whether workspaces are per task; the amount or frequency of human work; whether a separate interactive planner exists; how verification and production integration are handled for each iteration. We do not infer hidden mechanisms as facts, or claim to reproduce unreleased code. A human alone, or a human assisted by an interactive model, could perform the control activities outside such a loop.

For swe-loop we deliberately take the disclosed mechanism as a sufficient initial Execution Plane hypothesis: one general-purpose fresh session at a time, a finite invocation budget, one useful next item, local files as the shared state, and no role scheduler. Our locally authored protocol and tiny stop convention are implementation choices, not quotations from Chen's actual prompt.

### 2.2 Control Plane design principles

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
    subgraph S[Persistent State]
        A[Task A Workspace]
        B[Task B Workspace]
        C[Task C Workspace]
    end
    subgraph EP[Execution Plane]
        EA[Task A Shell Loop]
        EB[Task B Shell Loop]
        EC[Task C Shell Loop]
    end
    P <--> A
    P <--> B
    P <--> C
    A <--> EA
    B <--> EB
    C <--> EC
```

**Control Plane**: an interactive human and a Planner (typically a capable coding-agent session). They discuss goals, tradeoffs, technical design, resource limits and acceptance, initialize workspaces, and review or steer tasks. This is a logical responsibility, not a separate server, daemon or compulsory model call. The human can also read/write the files directly. The Planner can go offline after dispatch; it does not have to wait for or launch each execution iteration.

**Persistent State**: one task-local workspace per long-running task, inside the checkout it operates on. It is the durable interface between planes and between successive sessions. It also contains the local execution protocol and launcher. Task state supplements the real project code, test results, experiment outputs and environment; Markdown alone is not a replacement for those artifacts.

**Execution Plane**: an ordinary shell repeats one noninteractive fresh coding-agent invocation. A session chooses work, uses tools, tests, records state, and exits. The next session discovers the updated state. No dedicated implementor/verifier, LLM orchestration layer or semantic scheduler is required. The launcher itself does not interpret tasks or feedback.

The boundaries are intentional. The Planner is harness-aware and task/project-aware; the execution agent is task-aware and needs only the local protocol, workspace, actual code and tools. The shell is not an intelligent component. Logical separation does not enforce OS permissions; model settings and ordinary sandbox/checkout policies still matter.

## 4. Installation and workspace layout

For Codex, run `bash install.sh`, `nu install.nu` or `pwsh -File install.ps1` in the source checkout to install the control plane as the user-level `$swe-loop` skill. It contains the Planner, full designs and execution templates. The Planner copies templates from the skill directory. Execution sessions need only the project and local task workspace. For updates use `--update` in Bash or Nu and `-Update` in PowerShell. Existing tasks retain their copies. The source layout below supports manual deployment.

The global harness directory is a library of instructions and templates for the Control Plane (a different installation path is fine):

```text
~/.swe-loop/
├── SKILL.md
├── agents/openai.yaml
├── install.sh / install.nu / install.ps1
├── README.md
├── DESIGN.md
├── DESIGN_zh.md
├── planner.md
├── templates/
│   ├── loop.md
│   └── loop.sh / loop.nu / loop.ps1
└── tests/
    ├── install.sh / install.nu / install.ps1
    └── smoke.sh / smoke.nu / smoke.ps1
```

The Planner creates an executable workspace under the actual project checkout:

```text
project/
├── src/                         # actual project, any layout
└── .swe-loop/
    ├── PROJECT.md               # optional strategic memory for Planner
    └── tasks/
        ├── task-a/
        │   ├── loop.md          # copied local protocol
        │   ├── loop.nu          # or loop.sh or loop.ps1, copied launcher
        │   ├── instructions/    # human-authorized guidance
        │   │   └── 01-goal.md
        │   ├── questions/
        │   ├── notes/
        │   ├── todo.md          # optional working state
        │   ├── decisions.md     # optional
        │   ├── progress/        # created on first iteration if needed
        │   ├── scratch/         # optional
        │   └── STOP.md          # present only when parked/stopped
        ├── task-b/
        └── task-c/
```

Minimum bootstrap: `loop.md`, one launcher, `instructions/` with at least one actionable human-authorized brief, `questions/`, and `notes/`. The Planner may initialize more state; the agent can create working files when needed. A brief per-session progress record is recommended by the local protocol; no parser enforces it or any record format. Additional documents and experiments may be stored as appropriate. The name and depth `.swe-loop/tasks/<task>` are a concrete launcher convention; keep them, or intentionally adapt the launcher. There is no prescribed design-document hierarchy, status JSON, configuration JSON or approval database.

The Planner copies the protocol and shell script, not a symlink to the global installation. The protocol is generic in its source but local in its instance. A task continues even if the global harness changes or disappears. Upgrading the global templates affects newly created tasks only; changing a running task's protocol is an explicit human/Planner decision made at a stopped boundary. The workspace is self-contained with respect to harness instructions, not a copy of the coding-agent executable, project, credentials or compute environment.

Default project state is local, not tracked by Git. Nothing in the harness automatically modifies `.gitignore`, commits, pushes, or uploads anything. The Planner can use `.git/info/exclude` or another appropriate local exclusion after discussing it; choose a storage/backup policy consciously. A separate shared project knowledge file is optional, is read primarily by the Planner, and is not injected into every execution session. Put the relevant project-wide constraints or references in the task's own instructions.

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

For a small task, `instructions/01-goal.md` may be all that is needed. For a larger architectural task it can contain `01-goal.md`, `02-design.md`, `03-test-strategy.md`, and other documents. The Planner can add an explicit approval step when a task warrants one; there is no programmatic gate. The only requirement is that the execution agent can recover the authorized objective, scope, constraints, necessary context, expected evidence, decision boundary and relevant resource limits from local instructions. A discussion in the Planner's chat is not yet persistent authorization. Do not launch on draft or contradictory instructions.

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

A Planner can be a long-lived session for a related workstream. Strategic context (architecture, project constraints, long-term preferences and prior decisions) is valuable across tasks; detailed implementation tool traces often are not. Distill critical project knowledge into project docs or optional `PROJECT.md`, and task knowledge into the relevant workspace. Change Planner when workstreams diverge or context becomes stale. Fresh Planner recovery may not be identical to its old reasoning, but the task should not depend on it staying online.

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

The local `loop.md` template explains the behavior and termination convention. The launcher provides the absolute task path and protocol text as the prompt. It starts the external executable in the checkout (three directories above the task directory). No global design docs, other task state, or persistent Planner conversation are passed. The coding CLI may still load its own repo/user-level instructions and configuration; swe-loop does not disable them. Fresh means a new noninteractive invocation without resume/continue flags, not erasing a provider's caches, memories or system prompt. The selected backend must actually honor this convention.

The essential shell logic is only:

```bash
for ((i=1; i<=n; i++)); do
    [[ ! -e "$task/STOP.md" ]] || break
    prompt=$(printf 'Task workspace: %s\n\n' "$task"; cat -- "$task/loop.md")
    "$@" "$prompt"
done
```

The Bash, Nushell, and PowerShell 7 launchers validate arguments, locate the checkout, report invocations on stderr, and stop on a nonzero child exit. For Codex, Claude Code, and GitHub Copilot CLI, `N AGENT [MODEL [EFFORT]] [-- BACKEND_ARG ...]` maps those choices to native CLI arguments. For example, run `bash .swe-loop/tasks/task-a/loop.sh 10 codex gpt-6.2-sol high`. A hyphenated command prefix is allowed. The suffix selects the mapping, and the supplied command is the one invoked.

Omit model and effort to use the backend's defaults. Use `-` for the model to specify only the effort. Shorthand sends the prompt through stdin when launching a Windows `.cmd` or `.bat` wrapper. Existing full commands and custom executables can supply native arguments directly. For a recognized backend, `--raw` explicitly selects that form. Native arguments keep the final prompt argument convention. The backend's normal configuration and permissions apply in either form.

`N` counts attempted agent invocations in this batch; it is not a measure of work, a cost/time/turn limit or a completion condition. A subsequent run starts a new budget, not a continuation of a chat. The printed counter resets; historical progress lives in uniquely named files, not the counter. Set per-session limits with the CLI or OS if needed. A session that never exits can stall the batch; no timeout or process-tree manager is built in. Logs are ordinary terminal output unless the user elects to capture them. The launcher does not perform the original slide's omitted record/commit/sync operations; recording is part of the agent protocol, and any Git operation must respect explicit instructions.

The launcher can check an optional start and deadline at each fresh launch. The host or backend owns any required deadline for a running process, and the task environment owns access to its resources. See [the launcher contract](README.md#review-stop-and-resume) for the environment variables and recorded outcomes.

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

`STOP.md` is a tiny local addition to the disclosed directory pattern. Its content is for humans and agents, not the shell. Reasons include claimed completion awaiting review, global blocker, insufficient authority or human pause. Include evidence and the requested next action. The launcher uses the file’s existence **before starting the next session** to gate launches and records its presence alongside a nonzero child exit. A file created during a session does not kill it. The protocol asks the agent to respect a stop at safe checkpoints, but it may not see it immediately. Avoid changing material instructions while the previous process is active; for urgent stopping use OS controls, then inspect partial changes. After the prior loop has exited, only the human/Planner should remove `STOP.md`, and only after handling its reason and authorizing another run. No polling or event-driven wakeup, no automatic spin while parked. If the agent fails to write STOP despite a blocker, it can still waste the remaining budget. This is an acknowledged experimental limitation.

The shell returning success merely says the invocations finished normally or no more were launched. It does not mean tests passed or task accepted. A nonzero child exit stops the batch; inspect working changes and notes before retrying. Interrupted writes and partial changes can survive, so recover from actual code and records, not assumptions. If the batch ran out of budget, review the state before authorizing another one. Count all fresh starts, including interrupted sessions, against the task’s total authorization.

## 9. Human attention, concurrency and model heterogeneity

```mermaid
sequenceDiagram
    participant H as Human + Planner
    participant A as Task A workspace/loop
    participant B as Task B workspace/loop
    participant C as Task C workspace/loop
    H->>A: Agree instructions and dispatch N
    H->>B: Agree instructions and dispatch N
    A->>A: Work, record blocker, park
    H->>C: Agree instructions and dispatch N
    B->>B: Complete and record evidence
    H->>A: Review and write answer
    H->>A: Remove STOP after exit and resume
    H->>B: Review and accept when convenient
```

Each task is scoped independently and can have different budgets and execution models. A parked task consumes no further invocations until restarted; unrelated tasks need not wait. Use a high-capability model for high-uncertainty design and decision support, and experiment with less expensive models for execution. Good instructions and objective feedback reduce the reasoning burden, but cheap models are not guaranteed adequate. Change model/backend manually between batches if necessary. The two planes need not use the same provider or CLI. There is no automatic escalation policy.

Workspace state isolation is distinct from code isolation. Do not run concurrent writing agents in the same checkout, or two loops against the same task, unless deliberately coordinated. There is no lock manager or worktree manager. For concurrent writing tasks in one repo, manually create separate branches/checkouts/worktrees with Git, place `.swe-loop/tasks/...` inside each actual checkout, and initialize each local workspace there. The Planner can keep track of their locations. Multiple unrelated repositories also work. Merge conflicts, dependency order, shared GPU memory, disk, service capacity, credentials and rate limits are still real constraints. Review integration separately; never assume independent branches imply semantic compatibility. Keep the execution agent within its own scope; the local protocol is not a security sandbox.

## 10. What the harness enforces and what it does not

| Mechanism | Actual mechanism in this package | Boundary |
|---|---|---|
| Finite iteration budget | Shell `for` loop | Counts invocations only |
| Early stop | Shell tests `STOP.md` at boundaries | Not an immediate interrupt |
| Process failure | Bash fail-fast / Nu and pwsh exit checks | No semantic failure detection |
| Fresh invocation | New external CLI process per iteration | Backend flags/config can change semantics |
| State recovery | Task-local files and prompt | No schema/required-field validator |
| Human authority | Planner/agent protocol and actual CLI permissions | No hard approval gate or ACL |
| Task verification | Agent tests/evidence and final review | No independent in-loop Verifier |
| Concurrency | Separate task directories, manual checkouts | No locks, process management or conflict resolution |

Do not add mechanisms merely because they are theoretically desirable. There is deliberately no Python runtime, dedicated role dispatcher, orchestration agent, task DAG, fixed artifact hierarchy, validator, handoff ID, structured feedback database, global task dashboard, auto-commit/merge/push, background daemon or automatic model routing. These may be useful if an observed problem justifies them, but are not required for the experiment. The package includes smoke tests of the launcher, not software proving LLM compliance.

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

## 12. Implementation status and provenance

The package implements a task-local `loop.md`, Bash, Nushell and PowerShell 7 launchers, a Planner protocol and documentation. It is an independent implementation inspired by Chen Lequn's disclosed mechanism, not a reproduction of his unpublished implementation. The launcher applies a finite batch budget, the stop/fail convention and any configured launch window. The human/Planner creates workspaces rather than a task-management application. See `README.md` for invocation and smoke-test status. Validate the real CLI, permission behavior, Nushell/Windows environment and task quality locally before allocating substantial budgets.

CLI reference links for local compatibility checks: [Claude Code CLI reference](https://code.claude.com/docs/en/cli-reference), [Codex CLI reference](https://developers.openai.com/codex/cli/reference), [Nushell external commands](https://www.nushell.sh/book/running_externals.html), [Nushell custom commands](https://www.nushell.sh/book/custom_commands), [Nushell path self](https://www.nushell.sh/commands/docs/path_self.html). CLI options may change. Choose a real backend that supports the noninteractive fresh-session contract. The shell protocol has no dependency on these websites at runtime.
