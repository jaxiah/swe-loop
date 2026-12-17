# swe-loop

swe-loop is a lightweight harness for long-running software engineering tasks. A human and an interactive Planner agree on the work, then fresh coding-agent sessions execute it in bounded batches. Task-local files carry instructions, questions, and evidence between sessions.

[Design in English](DESIGN.md) · [Design in Chinese](DESIGN_zh.md) · [Planner protocol](planner.md)

## Architecture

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

- **Control Plane.** The human and Planner agree on goals, constraints, permissions, and acceptance criteria. They can review results and steer tasks through their files while execution is underway.
- **Persistent state.** Each task has a workspace inside its checkout. It holds the local protocol, instructions, questions, and evidence that later sessions need.
- **Execution Plane.** Each shell loop starts one fresh, noninteractive coding-agent process at a time. The agent reads local state, does useful work, and saves a checkpoint. The Planner can go offline after dispatch.

## Install

### Codex Planner skill

Run one installer from the repository root using your preferred shell.

| Shell | Install | Update | Custom skills parent directory |
| --- | --- | --- | --- |
| Bash | `bash install.sh` | `bash install.sh --update` | `--skills-dir DIR` |
| PowerShell 7 | `pwsh -NoProfile -File install.ps1` | `pwsh -NoProfile -File install.ps1 -Update` | `-SkillsDir DIR` |
| Windows PowerShell 5.1 | `powershell.exe -NoProfile -File install.ps1` | `powershell.exe -NoProfile -File install.ps1 -Update` | `-SkillsDir DIR` |

The installer copies the skill entry point, UI metadata, Planner protocol, both designs, and execution templates to `$CODEX_HOME/skills/swe-loop` (default `~/.codex/skills/swe-loop`). An identical install is a no-op. The Bash and PowerShell installers share a manifest. Updates verify installed hashes, protect unmanaged or locally edited files, and roll back failed replacements. Existing tasks keep their own copies. Installation runs locally. The Bash installer uses standard utilities and either `sha256sum` or `shasum`.

The skill provides the full design to the Planner. Execution sessions receive the task workspace path and its local `loop.md` in the launcher prompt. If the execution CLI automatically loads global skills, disable this skill for those invocations or use a separate configuration. Set filesystem access through the backend's sandbox.

### Manual use

Place the repository files where your interactive Planner can read them, for example in `~/.swe-loop/`. Keep that directory separate from the project-local `.swe-loop/` state. Manual use requires Bash, PowerShell 7, or Windows PowerShell 5.1, along with an installed and authenticated coding-agent CLI that can run noninteractively.

```text
swe-loop/
├── SKILL.md
├── agents/openai.yaml
├── install.sh / install.ps1
├── README.md
├── DESIGN.md
├── DESIGN_zh.md
├── planner.md
├── templates/
│   ├── loop.md
│   └── loop.sh / loop.ps1
└── tests/
    ├── install.sh / install.ps1
    └── smoke.sh / smoke.ps1
```

## Start with a Planner

Open an interactive coding agent in the target project. With the installed Codex skill, you can start with the following message.

```text
$swe-loop Help me clarify this task and agree on its acceptance criteria.
Create the local workspace and record the agreed instructions.
Recommend a model, permissions, and a finite invocation budget.
Start the execution loop after I authorize the run.
```

For manual use, give the Planner the path to the harness and ask it to read `planner.md` and either design document.

The Planner or human creates a workspace at `<checkout>/.swe-loop/tasks/<task-name>/`. Copy `loop.md` and the appropriate launcher from `templates/`, create `instructions/`, `questions/`, and `notes/`, and write at least one authorized, actionable instruction. Add working files such as `progress/`, `todo.md`, `decisions.md`, or `scratch/` as needed. The copied launcher locates the checkout three directories above its own directory.

## Launch a batch

After the human agrees to the instructions and budget, use one of the copied launchers. The shorthand is `N AGENT [--yolo] [MODEL [EFFORT]] [-- BACKEND_ARG ...]`. `N` limits how many fresh processes the batch can start. The launcher runs the backend from the task's checkout and supplies the task path and local protocol as the prompt. These commands assume a task named `task-a` and are run from the checkout.

### Bash (Linux, macOS, WSL, Git Bash)

```bash
bash .swe-loop/tasks/task-a/loop.sh 10 codex gpt-6.2-sol high
```

### PowerShell 7 and Windows PowerShell 5.1

Run this command with PowerShell 7.

```powershell
pwsh -NoProfile -File .swe-loop/tasks/task-a/loop.ps1 10 copilot gpt-5.3-codex xhigh
```

Run this command with Windows PowerShell 5.1.

```powershell
powershell.exe -NoProfile -File .swe-loop/tasks/task-a/loop.ps1 10 copilot gpt-5.3-codex xhigh
```

The launcher recognizes `codex`, `claude`, and `copilot`. It also recognizes command names with a hyphenated prefix, such as `team-codex`. The suffix selects the option mapping, and the launcher runs the command you supplied.

| Agent | Noninteractive invocation | Model | Effort |
| --- | --- | --- | --- |
| Codex | `exec` | `--model MODEL` | `-c model_reasoning_effort=EFFORT` |
| Claude Code | `-p` | `--model MODEL` | `--effort EFFORT` |
| GitHub Copilot CLI | `-p` | `--model MODEL` | `--reasoning-effort EFFORT` |

Omit model and effort to use the backend's configured defaults. Use `-` in the model position to specify only the effort, as in `codex - high`. The backend determines which model IDs and effort levels it supports.

In a Windows PowerShell 5.1 session, invoke the script directly when passing a standalone `-`, as in `& ./.swe-loop/tasks/task-a/loop.ps1 10 codex - high`. Windows PowerShell's `-File` entry point parses that argument before the launcher runs.

For an authorized unattended batch, put `--yolo` immediately after `codex` or `claude`. Codex receives `--yolo`, which bypasses approvals and its sandbox. Claude Code receives `--dangerously-skip-permissions`, which bypasses its permission prompts. The process runs with the access granted by its environment.

```powershell
pwsh -NoProfile -File .swe-loop/tasks/task-a/loop.ps1 5 claude --yolo 'deepseek-flash[1m]' high
```

Put extra backend options after `--`. This PowerShell command sets the sandbox for one batch.

```powershell
pwsh -NoProfile -File .swe-loop/tasks/task-a/loop.ps1 10 codex gpt-6.2-sol high -- --sandbox workspace-write
```

The backend loads its configuration and skills and applies the effective permissions for the invocation. Verify those permissions in a disposable checkout before allocating a larger budget.

In shorthand mode, Windows `.cmd` and `.bat` wrappers receive the prompt on stdin. For other executables, the prompt is a single final argument.

Existing full commands such as `codex exec --sandbox workspace-write` and `claude -p` continue to work. Use `AGENT --raw ARG ...` to pass an explicit command line to a recognized backend. Other executables receive their arguments directly. In these cases, supply any noninteractive flags yourself and let the launcher append the prompt.

### Execution loop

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

Each launcher runs in the foreground. Run one loop per task. Use separate Git worktrees or checkouts for concurrent writing tasks in the same repository, with a task workspace in each. The local protocol scopes task-state reads and writes to that workspace. Filesystem access follows the execution environment and any sandbox enforced by the backend.

## Review, stop, and resume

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

Read `questions/`, `notes/`, and `progress/` when convenient. Write agreed answers and corrections as new files in `instructions/` and reference the relevant question or earlier guidance. A running session can read and act on an applicable answer within its authority. A preauthorized short answer window lets a blocked session wait once after saving its checkpoint.

The human or agent can create `STOP.md` with a reason. The launcher checks for it before starting another invocation. The current session exits at its own safe boundary. To restart, wait for the batch to exit, inspect the state, resolve the reason, and remove `STOP.md` if authorized. Rerun with a new finite budget. After a process failure or budget exhaustion, inspect the actual state before deciding whether to rerun.

Both launchers write an invocation line with `started_epoch` just before attempting to start the backend, a result line with the child exit code and elapsed seconds when it returns, and a batch summary. The summary can report `backend_error`, `stop_file`, `budget`, or a launch-window reason. When a nonzero child exit coincides with a stop file, the launcher reports both facts and returns the child code. A pre-existing stop consumes zero calls. Setup errors and external interruptions can leave incomplete logs. Check an unmatched invocation against host evidence before classifying it. Review the artifacts independently of process exit and backend output.

Optional environment variables `SWE_LOOP_NOT_BEFORE` and `SWE_LOOP_DEADLINE` accept positive Unix seconds (up to ten digits, with start strictly before end if both are set). Empty values omit a bound. Before each fresh invocation, the launcher checks `STOP.md` and the window. An invocation before the start or at/after the deadline returns a batch summary with `before_window` or `window_closed` and exits normally without consuming that invocation. Invalid bounds fail before launch. The deadline governs launch eligibility. Use a backend or host supervisor if already-running work must stop at the deadline.

## Optional Claude Code reminder

The [Claude Code reminder](docs/claude-state-reminder.md) can notify an active session of changes to its task files when a Bash or PowerShell tool returns. The core loop runs with task files and a shell launcher.

## Tests

All tests use disposable directories and local mock processes. They run without model calls or credentials.

| Shell | Installer | Launcher |
| --- | --- | --- |
| Bash | `bash tests/install.sh` | `bash tests/smoke.sh` |
| PowerShell 7 | `pwsh -NoProfile -File tests/install.ps1` | `pwsh -NoProfile -File tests/smoke.ps1` |
| Windows PowerShell 5.1 | `powershell.exe -NoProfile -File tests/install.ps1` | `powershell.exe -NoProfile -File tests/smoke.ps1` |

Launcher tests cover bounded fresh invocations, argument forwarding, shorthand mappings, both stop paths, manual restart, child failure, invalid budgets, and a missing protocol. Installer tests cover repeated installation, updates, local file protection, and independent task snapshots.

Run `python -B -m unittest discover -s tests -p 'test_claude_state_hook.py'` to test the optional reminder with local fixtures.

On Windows, verify the effective sandbox and an actual write in a disposable checkout whenever you change CLI settings. If a test runner needs a writable temporary directory, give each run a separate directory under the task's `scratch/`.

## Design principles

swe-loop draws on the file-backed coding-agent loop Chen Lequn described in the Lotus talk. The human and Planner choose how much design a task needs. Each execution session chooses bounded work and saves enough evidence for review and handoff. Evaluate [task reliability and human attention](DESIGN.md#11-how-to-evaluate-the-experiment) before adding orchestration.
