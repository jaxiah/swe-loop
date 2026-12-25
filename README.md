# swe-loop

`swe-loop` is a lightweight, CLI-agnostic harness for long-running software engineering tasks. A human and an interactive Planner work in one project checkout, align on testing seams and binary acceptance criteria, and dispatch fresh coding-agent sessions in bounded batches backed by deterministic guardrails and a stop-boundary verifier.

[Design](docs/design.md) · [Planner protocol](docs/planner.md) · [Project-local hooks](docs/hooks.md)

## Install

Requires Python 3.10+ (stdlib only) on execution machines.

| Shell | Install | Update | Custom skills parent directory |
| --- | --- | --- | --- |
| Bash | `bash install.sh` | `bash install.sh --update` | `--skills-dir DIR` |
| PowerShell | `powershell.exe -NoProfile -File install.ps1` | `powershell.exe -NoProfile -File install.ps1 -Update` | `-SkillsDir DIR` |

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
    ├── check.{py,sh,ps1}       # Optional runnable acceptance script (used by executor & verifier, protected by hook.py)
    ├── STOP.md                 # Present when stopped/parked (Status: done | Status: blocked | human pause)
    ├── ledger.jsonl            # Auto-written per-invocation record
    └── logs/                   # Auto-created runtime logs (verify-*.md, rejected-stop-*.md, status.json, .runner.lock)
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
[--timeout SECONDS] TASK N AGENT [--yolo] [MODEL [EFFORT]] [-- BACKEND_ARG ...]
```

- `--timeout SECONDS` *(optional, placed before `TASK`)*: hard per-invocation wall-clock timeout. On executor timeout, `loop.py` kills the timed-out process tree, records `exit=124` (`reason=iter_timeout`) in `ledger.jsonl`, and **continues to the next fresh session** within budget `N` (with a handoff notice); if budget is exhausted or `STOP.md` is present, the batch exits `124`. Verifier timeouts always fail closed (`verify_escalated`).
- `TASK`: bare directory name inside `.swe-loop/` (e.g. `task-01-pipe-io`) or an explicit path.
- `N`: maximum executor invocations in this batch.

```bash
# Bash (Linux, macOS, WSL, Git Bash)
bash .swe-loop/loop.sh --timeout 3600 task-01-pipe-io 6 codex gpt-6.2-sol high

# Direct Python 3.10+
python -B .swe-loop/loop.py task-01-pipe-io 6 claude --yolo sonnet high
```

```powershell
# PowerShell
powershell.exe -NoProfile -File .swe-loop/loop.ps1 --timeout 3600 task-01-pipe-io 6 claude --yolo
```

Recognized backends (`codex`, `claude`, `copilot`, plus hyphenated prefixes like `team-codex`):

| Agent | Noninteractive | Model | Effort |
| --- | --- | --- | --- |
| Codex | `exec` | `--model MODEL` | `-c model_reasoning_effort=EFFORT` |
| Claude Code | `-p` | `--model MODEL` | `--effort EFFORT` |
| GitHub Copilot CLI | `-p` | `--model MODEL` | `--reasoning-effort EFFORT` |

Use `-` (or `default` in PowerShell, where `-File` rejects a standalone `-`) in the model slot to set only effort; put `--yolo` immediately after `codex` (`--yolo`) or `claude` (`--dangerously-skip-permissions`; unsupported on `copilot`); pass extra flags after `--`, or use `AGENT --raw ARG ...`. Windows `.cmd`/`.bat` wrappers receive prompts via a temporary file on UTF-8 stdin; other invocations receive `DEVNULL` stdin so non-TTY pipes never hang.

## Automatic guardrails (zero user environment variables)

- **Stop Verifier**: active whenever `.swe-loop/verify.md` (or `<task>/verify.md`) exists. Runs a fresh same-model verifier (with executor hooks bypassed) on executor-written `STOP.md` files: full verification on `Status: done` (up to 2 `REJECT`s) and a fast 5-minute triage on `Status: blocked` (at most 1 `REJECT` with a concrete workaround before fail-closed parking). Pre-existing `STOP.md`, human pauses (`Status: pause`/`human`/`abort`), or external pauses skip verification; verifier errors, timeouts, or dirty worktrees always fail closed with `STOP.md` intact.
- **Hooks, locking & liveness**: `.swe-loop/hook.py` is auto-wired for Claude Code executor runs (and initialized per project for Codex/Copilot); `loop.py` acquires `<task>/logs/.runner.lock`, tracks live phase/tool counts in `logs/status.json` (plus periodic 5-minute heartbeats on silent runs), flushes `ledger.jsonl` after every invocation, and cleans up child process trees on `SIGINT`/`SIGTERM` (`reason=interrupted`).

## Tests

All tests use disposable directories and local mocks (no model calls or credentials):

| Runtime | Installer | Launcher / Hooks |
| --- | --- | --- |
| Bash | `bash tests/install.sh` | `bash tests/smoke.sh` |
| PowerShell | `powershell.exe -NoProfile -File tests/install.ps1` | `powershell.exe -NoProfile -File tests/smoke.ps1` |
| Python 3.10+ | — | `python -B -m unittest discover -s tests -p 'test_hooks.py'` |
