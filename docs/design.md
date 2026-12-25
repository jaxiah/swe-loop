# swe-loop: design

[README](../README.md) · [Planner protocol](planner.md) · [Project-local hooks](hooks.md)

## 1. Purpose and design principles

`swe-loop` is a lightweight harness for long-running software engineering and research tasks. It targets two equal goals:

1. **Task Reliability**: deliver work backed by objective verification evidence while resisting scope drift, weakened tests, and premature completion claims.
2. **Human Attention Scalability**: let a human collaborate on design, boundaries, and final acceptance without staying synchronized with every turn of an execution process.

Three principles guide the harness:

- **Standardize communication, not the workflow**: stable local file contracts and short-lived execution units replace rigid multi-stage pipelines or schema validators.
- **Fresh sessions, bounded batches**: each execution iteration starts with a clean context window and relies on the coding agent's own inner loop under a finite invocation budget `N`.
- **Deterministic guardrails, not heavyweight orchestration**: thin, testable mechanisms—finite batch budget `N`, hard per-iteration timeout, project-local hooks, a per-task lock, and a stop-boundary verifier—help economical or mid-tier execution models converge without adding background daemons or LLM schedulers.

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
| `logs/` | `loop.py` / disposable | Auto-created runtime outputs (`verify-*.md`, `rejected-stop-*.md`, `status.json`, `.runner.lock`) and raw temp logs |
| `check.{py,sh,ps1}` | Human/Planner (optional) | Protected acceptance script run by executor and verifier as a tool |
| `ledger.jsonl` | `loop.py` (auto) | Immediate-flush per-invocation objective record (exit, duration, hook counters, check/verifier outcomes) |
| `STOP.md` | Executor or Human | Park/stop marker (`Status: done`, `Status: blocked` with options/evidence, or human pause) |

Ownership is a protocol contract reinforced by `hook.py` for executors, not an OS ACL. Prefer appending numbered instruction files over rewriting history; publish complete files atomically and apply major scope pivots at a stopped boundary.

## 4. Execution loop and stop-boundary verifier

```mermaid
flowchart TD
    S[Start finite batch N] --> C{Budget left and no STOP?}
    C -->|No| X[Exit batch]
    C -->|Yes| A[Fresh Executor session]
    A --> ST{Executor wrote completion STOP.md?}
    ST -->|No| C
    ST -->|Yes| V[Fresh same-model Verifier, hooks bypassed]
    V -->|ACCEPT| DONE[Keep STOP.md -> verified_done]
    V -->|REJECT <= 2| RJ[Archive STOP -> inject logs/verify-*.md]
    V -->|ESCALATE / limit / error / dirty tree| ESC[Fail-closed: keep STOP.md]
    RJ --> C
```

Key execution mechanics:

- **Process, `stdin`, & liveness hygiene**: `loop.py` passes `stdin=DEVNULL` whenever a child needs no stdin (preventing hangs when launched from non-TTY pipes), feeds Windows `.cmd`/`.bat` prompts via a temporary file so large prompts never deadlock on pipe buffers, updates `logs/status.json` at every phase transition with 5-minute stderr heartbeats during silent runs, and tears down child process trees on `SIGINT`/`SIGTERM` (`reason=interrupted`).
- **Execution guardrails (executor only)**: `hook.py` protects human/Planner-owned files (including `verify.md`), blocks `git push`/`merge`/`reset --hard`, blocks new shell commands once `STOP.md` exists, surfaces changed `instructions/`/`STOP.md` on tool returns, emits a non-blocking `progress/` checkpoint reminder after sustained uncheckpointed edits (every 80 tool calls or 20 minutes), and nudges once on `Stop` if code changed without updating `progress/`.
- **Stop-boundary verifier (`.swe-loop/verify.md`)**: active automatically whenever `verify.md` is present (omit `verify.md` to skip). It never runs on pre-existing `STOP.md`, human pauses (`Status: pause`/`human`/`abort`), or mid-run external pauses (free-form `STOP.md` not written by the executor with `stop_guard_blocks > 0`). It runs with the same backend/model as the executor, with executor hooks bypassed (`SWE_LOOP_HOOK_BYPASS=1` and no temporary Claude `--settings`), writing `VERDICT: ACCEPT | REJECT | ESCALATE` to `logs/verify-*.md`:
  - **`Stop claim: done`**: audits diffs and runs objective checks; up to 2 `REJECT`s archive `STOP.md` to `logs/rejected-stop-*.md` and continue within `N`; `ACCEPT` finishes (`verified_done`); `ESCALATE`, limit, error, timeout, missing verdict, or tracked worktree edits fail closed.
  - **`Stop claim: blocked`**: fast 5-minute (`min(--timeout, 300s)`) read-only triage to distinguish genuine blockers (`ESCALATE` → `verified_blocked`) from solvable false blockers (`REJECT` with concrete workaround, capped at **1** rejection per batch before fail-closed `verify_blocked_reject_limit`). Any verifier timeout, error, or accidental `ACCEPT` parks fail-closed with `STOP.md` intact (never `verified_done`).

## 5. What the harness enforces and non-goals

| Mechanism | Enforcement | Boundary |
|---|---|---|
| Finite batch & concurrency | `loop.py` loop cap `N` + per-task advisory lock (`logs/.runner.lock`) | Local single-machine advisory lock |
| Timeouts & interrupts | Optional `--timeout SECONDS` + `SIGINT`/`SIGTERM` process-tree kill | Opt-in timeout; best-effort cleanup |
| Executor hook guardrails | Project-local `hook.py` (Claude auto-wired; Codex/Copilot init) | Not an OS sandbox; bypassed for Planner & Verifier |
| Stop-boundary verification | Fresh same-model verifier via `verify.md` (`VERDICT:` file contract) | Runs on claimed `done` (≤2 rejects) and `blocked` (5m triage, ≤1 reject); fail-closed on errors/edits/limits |
| Human authority | Approval before launch; explicit review before merge/push/restart | Protocol + hook guardrails, not remote access control |

**Explicit non-goals:** do not add per-iteration Implementor/Verifier pipelines, mandatory YAML/JSON spec validators or approval state machines, background daemons, live TUI wakeup channels, global hook edits, auto-commit/merge/push, or cross-worktree orchestrators.
