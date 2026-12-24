# swe-loop

`swe-loop` is a lightweight, CLI-agnostic harness for long-running software engineering tasks. A human and an interactive Planner work in one project checkout, align on testing seams and binary acceptance criteria, and dispatch fresh coding-agent sessions in bounded batches backed by deterministic guardrails and a stop-boundary verifier.

[Design](docs/design.md) · [Planner protocol](docs/planner.md) · [Project-local hooks](docs/hooks.md)

## Install

Requires Python 3.10+ (stdlib only) on execution machines.

| Shell | Install | Update | Custom skills parent directory |
| --- | --- | --- | --- |
| Bash | `bash install.sh` | `bash install.sh --update` | `--skills-dir DIR` |
| PowerShell 7 | `pwsh -NoProfile -File install.ps1` | `pwsh -NoProfile -File install.ps1 -Update` | `-SkillsDir DIR` |
| Windows PowerShell 5.1 | `powershell.exe -NoProfile -File install.ps1` | `powershell.exe -NoProfile -File install.ps1 -Update` | `-SkillsDir DIR` |

Installs to `$CODEX_HOME/skills/swe-loop` (default `~/.codex/skills/swe-loop`) or any `--skills-dir`/`-SkillsDir` (e.g. `~/.claude/skills`). Uses a SHA-256 manifest, protects local edits, and rolls back failed updates. To upgrade an existing checkout after updating the skill, overwrite `<checkout>/.swe-loop/{loop.md,verify.md,loop.py,hook.py,loop.sh,loop.ps1}` while keeping `env.md`, `project.md`, `knowledge/`, and `task-*` intact.

## Layout

### Repository

```text
swe-loop/
├── SKILL.md, agents/openai.yaml, README.md, install.{sh,ps1}
├── docs/{design,planner,hooks}.md
├── templates/{loop.md,verify.md,loop.py,hook.py,loop.sh,loop.ps1}
└── tests/{install.sh,install.ps1,smoke.sh,smoke.ps1,test_hooks.py}
```

### Standard `<checkout>/.swe-loop/` workspace (excluded via `.git/info/exclude`)

```text
<checkout>/.swe-loop/
├── loop.md, verify.md          # Shared executor & stop-verifier protocols
├── loop.py, hook.py            # Loop engine & project-local lifecycle hook
├── loop.sh / loop.ps1          # Thin shell wrappers around loop.py
├── env.md                      # Optional: machine setup, fast/full & end-to-end verify commands
├── project.md                  # Optional: architecture, contracts, invariants (<=80 lines; deep topics in knowledge/)
└── task-<slug>/                # Flat serial task directory
    ├── instructions/           # Human/Planner-owned 01-goal.md & numbered follow-ups (02-...)
    ├── progress/               # Executor per-session factual checkpoints
    ├── notes/                  # Executor durable reusable findings (optional)
    ├── check.{py,sh,ps1}       # Optional runnable check for SWE_LOOP_CHECK_CMD
    ├── STOP.md                 # Present when stopped/parked (Status: done | Status: blocked | human pause)
    ├── ledger.jsonl            # Auto-written per-invocation record
    └── logs/                   # Auto-created runtime logs (last-check.log, verify-*.md, rejected-stop-*.md, .runner.lock)
```

## Start with a Planner

Open an interactive coding agent in the project checkout. With the installed skill:

```text
$swe-loop Explore this repo and help me clarify this task.
Align on testing seams, binary acceptance criteria, and out-of-scope boundaries.
Set up .swe-loop/ and a flat task directory, recommend a model, budget, and guardrails,
and wait for my authorization before running.
```

## Launch a batch

```text
TASK N AGENT [--yolo] [MODEL [EFFORT]] [-- BACKEND_ARG ...]
```

`TASK` accepts a bare directory name inside `.swe-loop/` (e.g. `task-01-pipe-io`) or an explicit path; `N` caps executor invocations in this batch.

```bash
# Bash (Linux, macOS, WSL, Git Bash)
bash .swe-loop/loop.sh task-01-pipe-io 6 codex gpt-6.2-sol high

# Direct Python 3.10+
python -B .swe-loop/loop.py task-01-pipe-io 6 claude --yolo sonnet high
```

```powershell
# PowerShell 7 / Windows PowerShell 5.1
pwsh -NoProfile -File .swe-loop/loop.ps1 task-01-pipe-io 6 copilot gpt-5.3-codex xhigh
```

Recognized backends (`codex`, `claude`, `copilot`, plus hyphenated prefixes like `team-codex`):

| Agent | Noninteractive | Model | Effort |
| --- | --- | --- | --- |
| Codex | `exec` | `--model MODEL` | `-c model_reasoning_effort=EFFORT` |
| Claude Code | `-p` | `--model MODEL` | `--effort EFFORT` |
| GitHub Copilot CLI | `-p` | `--model MODEL` | `--reasoning-effort EFFORT` |

Use `-` in the model slot to set only effort; put `--yolo` immediately after `codex` (`--yolo`) or `claude` (`--dangerously-skip-permissions`; unsupported on `copilot`); pass extra flags after `--`, or use `AGENT --raw ARG ...`. Windows `.cmd`/`.bat` wrappers receive prompts via a temporary file on UTF-8 stdin; other invocations receive `DEVNULL` stdin so non-TTY pipes never hang.

## Guardrails & environment variables

| Variable | Effect |
| --- | --- |
| `SWE_LOOP_CHECK_CMD` | External acceptance command run from `<checkout>` after each `exit 0` invocation (in the launcher's shell). Writes full output to `<task>/logs/last-check.log`, reads optional `SWE_LOOP_METRIC=...` (for stall comparison) and `SWE_LOOP_CHECK_SUMMARY=...` (for next prompt `Check status:`), and carries forward failed results on restart. |
| `SWE_LOOP_CHECK_TIMEOUT_S` | Positive seconds (default `300`) bounding `SWE_LOOP_CHECK_CMD`; kills check process tree and records `exit=124`. |
| `SWE_LOOP_STOP_ON_CHECK_PASS` | `1` (default) writes `STOP.md` and exits `reason=check_passed` on check exit `0`; set `0` to continue. |
| `SWE_LOOP_MAX_STALL` | Positive integer. Writes `STOP.md` (`reason=stalled`) after this many consecutive repeats of an identical failing `(exit, metric)` following its first occurrence. |
| `SWE_LOOP_ITER_TIMEOUT_S` | Positive seconds. Hard per-invocation wall-clock timeout for executor and verifier; kills process tree and exits `124` (`reason=iter_timeout`). |
| `SWE_LOOP_ITER_SOFT_LIMIT_S` | Positive seconds. Emits a one-time wrap-up reminder via `hook.py` at tool return boundaries. |
| `SWE_LOOP_DISABLE_VERIFY` | Set `1` to disable the stop-boundary verifier even when `verify.md` is present. Otherwise, executor-claimed completion `STOP.md` files are checked (deterministically if `SWE_LOOP_CHECK_CMD` failed, else by a fresh same-model verifier with executor hooks bypassed); `REJECT` archives `STOP.md` to `logs/rejected-stop-*.md` and continues within budget `N` (max 2 rejections); `ACCEPT`, `ESCALATE`, `Status: blocked`, human pauses, or verifier failures park fail-closed. |
| `SWE_LOOP_DISABLE_HOOKS` | Set `1` to disable automatic `--settings` hook wiring for Claude Code. |
| `SWE_LOOP_ALLOW_GIT_PUSH` | Set `1` to allow `git push` / `merge` / `reset --hard` through `hook.py`. |

`loop.py` acquires `<task>/logs/.runner.lock` to prevent overlapping runners on the same task, flushes `ledger.jsonl` after every invocation, and cleans up child process trees on `SIGINT`/`SIGTERM` (`reason=interrupted`).

## Tests

All tests use disposable directories and local mocks (no model calls or credentials):

| Runtime | Installer | Launcher / Hooks |
| --- | --- | --- |
| Bash | `bash tests/install.sh` | `bash tests/smoke.sh` |
| PowerShell 7 | `pwsh -NoProfile -File tests/install.ps1` | `pwsh -NoProfile -File tests/smoke.ps1` |
| Windows PowerShell 5.1 | `powershell.exe -NoProfile -File tests/install.ps1` | `powershell.exe -NoProfile -File tests/smoke.ps1` |
| Python 3.10+ | — | `python -B -m unittest discover -s tests -p 'test_hooks.py'` |
