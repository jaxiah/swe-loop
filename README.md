# swe-loop

`swe-loop` is a lightweight harness for long-running software engineering tasks. A human and an interactive Planner work in one project checkout, align on testing seams and binary acceptance criteria, and dispatch fresh coding-agent sessions serially in bounded batches. Checkout-shared files carry environment and project knowledge; flat task directories carry task instructions, questions, checkpoints, and evidence.

[Design](docs/design.md) · [Planner protocol](docs/planner.md) · [Project-local hooks](docs/hooks.md)

## Architecture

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

- **Control Plane.** The human and Planner operate on one checkout/worktree, exploring the codebase first, aligning on testing seams and binary acceptance criteria, and reviewing or steering tasks asynchronously. For parallel tasks, open separate Git worktrees with separate Planners.
- **Persistent state.** `<checkout>/.swe-loop/` holds one shared protocol (`loop.md`), one Python 3.10+ loop engine (`loop.py`) with thin shell wrappers (`loop.sh` / `loop.ps1`), one project-local hook (`hook.py`), and optional cross-task context (`env.md`, `project.md`). Each task is a flat sibling directory `<checkout>/.swe-loop/task-<slug>/`.
- **Execution Plane.** `loop.py` starts fresh, noninteractive coding-agent sessions for one target task (`TASK N AGENT ...`), flushes `ledger.jsonl`, auto-wires Claude hooks, and enforces optional deterministic guardrails (external acceptance check, stall breaker, per-iteration timeout). The Planner can go offline after dispatch.

## Install

### Codex Planner skill

Run one installer from the repository root using your preferred shell. Requires Python 3.10+ on execution machines.

| Shell | Install | Update | Custom skills parent directory |
| --- | --- | --- | --- |
| Bash | `bash install.sh` | `bash install.sh --update` | `--skills-dir DIR` |
| PowerShell 7 | `pwsh -NoProfile -File install.ps1` | `pwsh -NoProfile -File install.ps1 -Update` | `-SkillsDir DIR` |
| Windows PowerShell 5.1 | `powershell.exe -NoProfile -File install.ps1` | `powershell.exe -NoProfile -File install.ps1 -Update` | `-SkillsDir DIR` |

The installer copies the skill entry point, UI metadata, Planner protocol, design doc, hook documentation, and execution templates (`loop.md`, `loop.py`, `hook.py`, `loop.sh`, `loop.ps1`) to `$CODEX_HOME/skills/swe-loop` (default `~/.codex/skills/swe-loop`), or any other agent skills directory passed via `--skills-dir` / `-SkillsDir` (for example `~/.claude/skills`). An identical install is a no-op. Both installers share a SHA-256 manifest, protect local edits, and roll back failed updates. Existing project checkouts keep their own copies in `<checkout>/.swe-loop/`; to upgrade a checkout after updating the skill, copy the updated `templates/{loop.md,loop.py,hook.py,loop.sh,loop.ps1}` over `<checkout>/.swe-loop/` while keeping `env.md`, `project.md`, `knowledge/`, and `task-*` untouched.

### Repository layout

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

## Start with a Planner

Open an interactive coding agent in the target project checkout. With the installed Codex skill, start with:

```text
$swe-loop Explore this repo and help me clarify this task.
Align on testing seams, binary acceptance criteria, and out-of-scope boundaries.
Set up .swe-loop/ (shared env.md/project.md and a flat task directory),
recommend a model, budget, and guardrails, and wait for my authorization before running.
```

The Planner initializes `<checkout>/.swe-loop/` once per checkout:
- Copy `templates/loop.md`, `templates/loop.py`, `templates/hook.py`, and `templates/loop.sh` / `templates/loop.ps1` into `<checkout>/.swe-loop/`.
- Record cross-task machine/test-env setup in `.swe-loop/env.md` and repo architecture/contracts in `.swe-loop/project.md` (optional, concise).
- Create a flat task directory `<checkout>/.swe-loop/task-<slug>/` containing `instructions/`, `questions/`, and `notes/`, plus `instructions/01-goal.md` (and an optional `check.sh` / `check.ps1`).

## Launch a batch

Run either thin wrapper or `loop.py` directly:

```text
TASK N AGENT [--yolo] [MODEL [EFFORT]] [-- BACKEND_ARG ...]
```

- `TASK` is either a bare directory name inside `.swe-loop/` (e.g., `task-01-pipe-io`) or an explicit path (e.g., `.swe-loop/task-01-pipe-io`).
- `N` limits how many fresh invocations this batch can start.
- `loop.py` locates `<checkout>` one directory above `.swe-loop/` and runs the backend from `<checkout>`.

```bash
# Bash (Linux, macOS, WSL, Git Bash)
bash .swe-loop/loop.sh task-01-pipe-io 6 codex gpt-6.2-sol high

# Direct Python 3.10+
python -B .swe-loop/loop.py task-01-pipe-io 6 claude --yolo sonnet high
```

```powershell
# PowerShell 7 / Windows PowerShell 5.1
pwsh -NoProfile -File .swe-loop/loop.ps1 task-01-pipe-io 6 copilot gpt-5.3-codex xhigh
powershell.exe -NoProfile -File .swe-loop/loop.ps1 task-01-pipe-io 6 copilot gpt-5.3-codex xhigh

# Example: Codex Planner supervising a Claude Code (e.g. DeepSeek API) execution loop
# (Use the expanded Codex session UUID when launching from a separate terminal)
$env:SWE_LOOP_CODEX_THREAD = '<PLANNER_CODEX_THREAD_ID>'
$env:SWE_LOOP_TOTAL_BUDGET = '12'
pwsh -NoProfile -File .swe-loop/loop.ps1 task-01-pipe-io 6 claude --yolo
```

Recognized backends (`codex`, `claude`, `copilot`, plus hyphenated prefixes like `team-codex`):

| Agent | Noninteractive invocation | Model | Effort |
| --- | --- | --- | --- |
| Codex | `exec` | `--model MODEL` | `-c model_reasoning_effort=EFFORT` |
| Claude Code | `-p` | `--model MODEL` | `--effort EFFORT` |
| GitHub Copilot CLI | `-p` | `--model MODEL` | `--reasoning-effort EFFORT` |

Omit model and effort for defaults, or pass `-` in the model position to specify only effort. Put `--yolo` immediately after `codex` (`--yolo`) or `claude` (`--dangerously-skip-permissions`); `--yolo` with `copilot` exits with usage error `2`. Put extra backend flags after `--`, or use `AGENT --raw ARG ...` for native arguments. Windows `.cmd`/`.bat` wrappers receive the prompt on UTF-8 stdin in shorthand mode.

## Optional guardrails & hooks

| Variable | Set by | Effect |
| --- | --- | --- |
| `SWE_LOOP_CHECK_CMD` | User / Planner | External acceptance command run from `<checkout>` after each `exit 0` invocation (including when preserving an existing `STOP.md`). Runs in the launcher's shell (PowerShell for `loop.ps1`, Bash for `loop.sh`, or the OS default shell when invoking `loop.py` directly), writes full output to `<task>/scratch/last-check.log`, records the check verdict and metric in `ledger.jsonl`, and supplies `Check status:` to the next invocation. A restarted batch carries forward the last result if it failed. |
| `SWE_LOOP_CHECK_TIMEOUT_S` | User / Planner | Positive seconds (default `300`). Hard wall-clock timeout for `SWE_LOOP_CHECK_CMD`; kills the check process tree and records `exit=124`, `metric=check_timeout(Ns)`. |
| `SWE_LOOP_STOP_ON_CHECK_PASS` | User / Planner | `1` (default) writes `STOP.md` and exits `reason=check_passed` when check exits `0`. Set `0` to continue. |
| `SWE_LOOP_MAX_STALL` | User / Planner | Positive integer. Writes `STOP.md` (`reason=stalled`) after this many consecutive repeats of an identical failing `(exit, metric)` following its first occurrence. |
| `SWE_LOOP_EARLY_EXIT_WARN_S` | User / Planner | Optional positive seconds, for example `300` for a long delivery task. After the check, emits `warning=short_session` on stderr when the agent exits below this threshold and acceptance failed or no check was configured. An existing `STOP.md` suppresses the warning. |
| `SWE_LOOP_ITER_TIMEOUT_S` | User / Planner | Positive seconds. Hard per-invocation wall-clock timeout; kills child process tree, records `reason=iter_timeout`, and exits `124`. |
| `SWE_LOOP_TOTAL_BUDGET` | User / Planner | Positive integer. Cumulative invocation cap across restarts (counted from `ledger.jsonl`). Stops with `reason=total_budget_exhausted` once reached without launching extra sessions. |
| `SWE_LOOP_CODEX_THREAD` | User / Planner | Interactive Codex Planner session UUID or exact name (e.g. `$CODEX_THREAD_ID`). After all EP/check children exit, writes `<task>/scratch/last-event.json` and runs `codex queue --thread ...` (without `--resume`) to wake an idle Codex TUI regardless of which CLI runs the EP. Deduplicates unchanged `STOP.md` markers and suppresses manual `interrupted` exits. Optional `SWE_LOOP_CODEX_REMOTE` / `SWE_LOOP_CODEX_EXE` override `--remote` or binary path. |
| `SWE_LOOP_NOTIFY_CMD` | User / Planner | Optional shell callback run on the same batch-exit events with `SWE_LOOP_EVENT_FILE` (`<task>/scratch/last-event.json`), `SWE_LOOP_EVENT_KIND`, `SWE_LOOP_EVENT_ID`, and `SWE_LOOP_EVENT_MESSAGE`. |
| `SWE_LOOP_ITER_SOFT_LIMIT_S` | User / Planner | Positive seconds. Emits a one-time wrap-up reminder via `hook.py` at tool return boundaries. |
| `SWE_LOOP_NOT_BEFORE` / `SWE_LOOP_DEADLINE` | User / Planner | Ordered positive Unix seconds guarding launch eligibility (`before_window` / `window_closed`). |
| `SWE_LOOP_DISABLE_HOOKS` | User / Planner | Set `1` to disable automatic `--settings` wiring for Claude Code. |
| `SWE_LOOP_ALLOW_GIT_PUSH` | User / Planner | Set `1` to allow `git push`/`merge`/`reset --hard` through `hook.py`. |

`N` bounds launches in the current batch. The runner reports `i/N` on stderr for operators, and `ledger.jsonl` records the batch-local invocation index. The execution agent receives the task protocol and check feedback. Runner-only settings stay in the launcher. The external check receives the task and session context and the batch-local `SWE_LOOP_ITER`. To name check logs, use `SWE_LOOP_SESSION_STARTED` as a timestamp and create a unique file, for example with `mktemp`. The timestamp has one-second resolution.

An external check can print two single-line fields. `SWE_LOOP_METRIC=...` supplies the recorded metric for diagnostics and repeated-failure comparison. The fallback is the last non-empty output line outside the summary. `SWE_LOOP_CHECK_SUMMARY=...` optionally supplies the next prompt's `Check status:` and is stored separately as `check_summary`. Without a summary, the prompt uses the metric. Keep the summary focused on the overall verdict and what remains, such as “Full acceptance failed. Product coverage is incomplete. Baseline regressions passed.”

A repeated failing check within a continuing batch emits `warning=repeated_check_failure` on stderr. Both warnings are operator signals. A short session can deliver a complete change, and a repeated check result can coexist with useful edits or new evidence. Compare the checkout, checkpoints, and check results before steering. The configured stop rules control whether the batch pauses.

`loop.py` injects `SWE_LOOP_TASK_DIR`, `SWE_LOOP_SHARED_DIR`, `SWE_LOOP_SESSION_STARTED`, and `SWE_LOOP_JOURNAL_DIR` into execution subprocesses to activate `.swe-loop/hook.py` during runs. See [docs/hooks.md](docs/hooks.md) for Claude, Codex, and Copilot setup.

## Tests

All tests use disposable directories and local mocks (no model calls or credentials):

| Runtime | Installer | Launcher / Hooks |
| --- | --- | --- |
| Bash | `bash tests/install.sh` | `bash tests/smoke.sh` |
| PowerShell 7 | `pwsh -NoProfile -File tests/install.ps1` | `pwsh -NoProfile -File tests/smoke.ps1` |
| Windows PowerShell 5.1 | `powershell.exe -NoProfile -File tests/install.ps1` | `powershell.exe -NoProfile -File tests/smoke.ps1` |
| Python 3.10+ | — | `python -B -m unittest discover -s tests -p 'test_hooks.py'` |
