# swe-loop: design

[README](../README.md) · [Planner protocol](planner.md) · [Project-local hooks](hooks.md)

## 1. Purpose and design principles

`swe-loop` is a lightweight harness for long-running software engineering and research tasks. It targets two equal goals:

1. **Task Reliability**: deliver work backed by objective verification evidence while resisting scope drift, weakened tests, and premature completion claims.
2. **Human Attention Scalability**: let a human collaborate on design, boundaries, and final acceptance without staying synchronized with every turn of an execution process.

Three principles guide the harness:

- **Standardize communication, not the workflow**: stable local file contracts and short-lived execution units replace rigid multi-stage pipelines or schema validators.
- **Fresh sessions, bounded batches**: each execution iteration starts with a clean context window and relies on the coding agent's own inner loop under a finite invocation budget `N`.
- **Deterministic guardrails, not heavyweight orchestration**: thin, testable mechanisms—external checks, stall breakers, timeouts, project-local hooks, a per-task lock, and a stop-boundary verifier—help economical or mid-tier execution models converge without adding background daemons or LLM schedulers.

## 2. Architecture

```mermaid
flowchart LR
    H[Human] <--> P[Interactive Planner]
    subgraph CP[Control Plane]
        P
    end
    subgraph S[Checkout .swe-loop/ State]
        SH["Shared: env.md, project.md, loop.md, verify.md, loop.py, hook.py, wrappers"]
        T1[task-01-...]
        T2[task-02-...]
    end
    subgraph EP[Execution Plane]
        E[loop.py: locked fresh executor + stop-boundary verifier]
    end
    P <--> SH
    P <--> T1
    P <--> T2
    SH --> E
    T1 <--> E
```

- **Control Plane**: an interactive human and Planner working on one Git checkout/worktree, advancing tasks serially. The Planner stays aligned with human attention rather than supervising live execution. Parallel work uses separate Git worktrees with independent `.swe-loop/` directories and Planners.
- **Persistent State**: one local `.swe-loop/` directory per checkout (excluded via `.git/info/exclude`, never auto-editing `.gitignore`). Shared files hold cross-task context (`env.md`, `project.md`, `knowledge/`) and local copies of protocols/launchers; flat `task-<slug>/` siblings hold per-task state.
- **Execution Plane**: `loop.py` (via thin `loop.sh`/`loop.ps1` wrappers) runs fresh noninteractive sessions for one task (`TASK N AGENT ...`), guards concurrent launches with an advisory lock, flushes `ledger.jsonl`, wires Claude hooks automatically, and invokes a fresh stop-boundary verifier only when an executor claims completion.

See [README.md](../README.md) for repository layout, `.swe-loop/` tree, CLI shorthands, and full environment variable reference.

## 3. Files as the communication interface

| Path under `<task>/` | Ownership | Purpose |
|---|---|---|
| `instructions/` | Human/Planner write; agents read | Authorized goal (`01-goal.md`) and numbered async follow-ups (`02-...`) |
| `progress/` | Executor appends | Concise per-session factual handoff checkpoints (revision, verified cases, open gaps, replay cmd) |
| `notes/` | Executor writes (optional) | Short reusable findings (root causes, invariants, verification tips) so later sessions skip re-investigation |
| `logs/` | `loop.py` / disposable | Auto-created runtime outputs (`last-check.log`, `verify-*.md`, `rejected-stop-*.md`, `.runner.lock`) and raw temp logs |
| `check.{py,sh,ps1}` | Human/Planner (optional) | Runnable external acceptance check for `SWE_LOOP_CHECK_CMD` |
| `ledger.jsonl` | `loop.py` (auto) | Immediate-flush per-invocation objective record (exit, duration, hook counters, check/verifier outcomes) |
| `STOP.md` | Executor or Human | Park/stop marker (`Status: done`, `Status: blocked` with options/evidence, or human pause) |

Ownership is a protocol contract reinforced by `hook.py` for executors, not an OS ACL. Prefer appending numbered instruction files over rewriting history; publish complete files atomically and apply major scope pivots at a stopped boundary.

## 4. Execution loop and stop-boundary verifier

```mermaid
flowchart TD
    S[Start finite batch N] --> C{Budget left and no STOP?}
    C -->|No| X[Exit batch]
    C -->|Yes| A[Fresh Executor session]
    A --> K{CHECK_CMD set?}
    K -->|Yes| R[Run external check -> logs/last-check.log]
    K -->|No| ST
    R --> ST{Executor wrote completion STOP.md?}
    ST -->|No| C
    ST -->|Yes, check failed| RJ1[Deterministic REJECT -> archive STOP, continue]
    ST -->|Yes, check passed/unset| V[Fresh same-model Verifier, hooks bypassed]
    V -->|ACCEPT| DONE[Keep STOP.md -> verified_done]
    V -->|REJECT <= 2| RJ2[Archive STOP -> inject logs/verify-*.md]
    V -->|ESCALATE / limit / error / dirty tree| ESC[Fail-closed: keep STOP.md]
    RJ1 --> C
    RJ2 --> C
```

Key execution mechanics:

- **Process & `stdin` hygiene**: `loop.py` passes `stdin=DEVNULL` whenever a child needs no stdin (preventing hangs when launched from non-TTY pipes) and feeds Windows `.cmd`/`.bat` prompts via a temporary file so large prompts never deadlock on pipe buffers. `SIGINT`/`SIGTERM` tears down the child process tree and records `reason=interrupted`.
- **Execution guardrails (executor only)**: `hook.py` protects human/Planner-owned files (including `verify.md`), guards `git push`/`merge`/`reset --hard`, blocks new shell commands once `STOP.md` exists, surfaces changed `instructions/`/`STOP.md` and soft time limits on tool returns, and nudges once on `Stop` if code changed without updating `progress/`.
- **Stop-boundary verifier (`.swe-loop/verify.md`)**: active automatically whenever `verify.md` is present (opt out via `SWE_LOOP_DISABLE_VERIFY=1`). It never runs on pre-existing `STOP.md`, `Status: blocked` / human pauses, or mid-run external stops (`stop_guard_blocks > 0`). It runs with the same backend/model as the executor, with executor hooks bypassed (`SWE_LOOP_HOOK_BYPASS=1` and no temporary Claude `--settings`), writing `VERDICT: ACCEPT | REJECT | ESCALATE` to `logs/verify-*.md`. Up to 2 rejections archive `STOP.md` to `logs/rejected-stop-*.md` and pass feedback into the next iteration; any `ESCALATE`, verifier error, timeout, missing verdict, or tracked worktree modification fails closed with `STOP.md` intact.

## 5. What the harness enforces and non-goals

| Mechanism | Enforcement | Boundary |
|---|---|---|
| Finite batch & concurrency | `loop.py` loop cap `N` + per-task advisory lock (`logs/.runner.lock`) | Local single-machine advisory lock |
| External check & stall breaker | `SWE_LOOP_CHECK_CMD` (`logs/last-check.log`) + `SWE_LOOP_MAX_STALL` | Deterministic exit/metric check only |
| Timeouts & interrupts | `SWE_LOOP_ITER_TIMEOUT_S` + `SIGINT`/`SIGTERM` process-tree kill | Opt-in timeout; best-effort cleanup |
| Executor hook guardrails | Project-local `hook.py` (Claude auto-wired; Codex/Copilot init) | Not an OS sandbox; bypassed for Planner & Verifier |
| Stop-boundary verification | Fresh same-model verifier via `verify.md` (`VERDICT:` file contract) | Runs only on claimed completion; fail-closed on errors/edits/>2 rejections |
| Human authority | Approval before launch; explicit review before merge/push/restart | Protocol + hook guardrails, not remote access control |

**Explicit non-goals:** do not add per-iteration Implementor/Verifier pipelines, mandatory YAML/JSON spec validators or approval state machines, background daemons, live TUI wakeup channels, global hook edits, auto-commit/merge/push, or cross-worktree orchestrators.
