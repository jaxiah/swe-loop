# swe-loop

**Human-guided design. Task-local state. Fresh agent sessions.**

[中文设计文档](DESIGN_zh.md) | [English design](DESIGN.md)

swe-loop combines an interactive Human + Planner Control Plane with the simple, file-backed coding-agent loop disclosed by Chen Lequn in the Lotus talk. It standardizes communication, not the workflow. This is a minimal experimental harness, not a runtime framework or an autonomous software engineering guarantee.

## 1. Install / 安装

### Codex Planner Skill

Choose the shell you use. Run one installer from the repository root. 三套脚本各自独立，选择当前环境对应的一行即可。

| Shell | Install / 安装 | Update / 升级 | Custom skills parent / 自定义父目录 |
|---|---|---|---|
| Bash | `bash install.sh` | `bash install.sh --update` | `--skills-dir DIR` |
| Nushell | `nu install.nu` | `nu install.nu --update` | `--skills-dir DIR` |
| PowerShell 7 | `pwsh -NoProfile -File install.ps1` | `pwsh -NoProfile -File install.ps1 -Update` | `-SkillsDir DIR` |

The installer copies the skill entry point, UI metadata, planner, both designs, the local protocol and all three launchers under `$CODEX_HOME/skills/swe-loop` (default `~/.codex/skills/swe-loop`). An identical install is a no-op. Updates check the installed hashes and refuse to overwrite unmanaged or locally edited files. Existing task copies stay pinned. The three shells share the same manifest. Updates preserve the installed directory, stage and verify files, then replace changed files with rollback on failure. Installation makes no network calls. Bash uses standard utilities and either `sha256sum` or `shasum`.

在目标项目的新会话中输入 `$swe-loop 和我讨论这项任务，确认验收方式、执行模型和预算后再开始。` Planner 从 Skill 读取整体设计，将授权内容写入目标项目。执行会话只接收任务目录路径和本地的 `loop.md`，通过文件读取指令、进度与工程证据。升级 Skill 不会修改已有任务。若同一 CLI 自动发现全局 Skills，可在调用执行端时禁用该 Skill 或使用独立配置。协议本身不提供文件访问隔离。

### Manual use / 手动使用

Extract the `swe-loop/` directory anywhere accessible to your interactive Planner, for example `~/.swe-loop/`. Manual use needs no installation command. Use Bash, a recent Nushell or PowerShell 7 and an already installed, authenticated noninteractive coding-agent CLI. Keep this directory separate from the actual project-local `.swe-loop/` state.

解压到高能力 Planner 能访问的位置, 例如 `~/.swe-loop/`. 不需要安装 Python Runtime 或第三方库. 运行依赖 Bash、较新的 Nushell 或 PowerShell 7, 以及已经安装并完成认证的 Coding Agent CLI. 全局模板目录与项目内 `.swe-loop/` 是不同位置.

```text
swe-loop/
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

- `DESIGN.md` and `DESIGN_zh.md` are complete parallel explanations of the architecture, rationale, protocol, limitations and experiment method. 两份 DESIGN 是完整的中英文设计说明.
- `planner.md` is the Planner's operational instruction. 它指导交互式 Planner 使用这套 Harness.
- `templates/` is copied into each task workspace. 只复制局部执行所需的协议和 Launcher; Execution Agent 不读全局 DESIGN.

## 2. Start with a Planner / 通过 Planner 开始

Open your preferred high-capability interactive coding agent in the target project. Give it the path to the installed harness and ask it to read `planner.md` and either design document. Example first message:

```text
Use swe-loop. Read <harness-dir>/planner.md and DESIGN.md (or DESIGN_zh.md).
Work with me to clarify this task, create its local workspace and write the
instructions we agree on. Recommend a model, permissions and finite iteration
budget. Do not start the execution loop until I authorize the run.
```

中文示例:

```text
使用 swe-loop. 阅读 <harness-dir>/planner.md 和 DESIGN_zh.md.
与我讨论当前任务, 创建项目内的 Task Workspace, 将我们确认的目标, 
设计, 约束和验收要求写入 instructions/. 建议 Execution Model, 权限和
有限迭代预算. 我授权执行后再启动 Loop.
```

The Planner creates an independent workspace at `<checkout>/.swe-loop/tasks/<task-name>/`, copies `loop.md` and the appropriate launcher from `templates/`, and creates `instructions/`, `questions/`, `notes/`. It writes at least one authorized, actionable instruction. Other files such as `todo.md`, `decisions.md`, `progress/`, `scratch/`, and project-level `PROJECT.md` are optional or created as needed. No required INTENT/PLAN or approval state machine exists. A manual bootstrap is equally valid. Do not launch directly from the global template directory: the copied launcher derives its checkout from its own location, three levels up.

Planner 负责初始化任务, 不需要额外的 Task Management CLI. 每个长程任务拥有自己的局部协议, 指令和持久化状态. 可以通过 Planner 或 Human 手动创建. 不要直接运行全局 templates/ 中的 Launcher, 因为它依赖局部目录深度来定位 Checkout.

## 3. Launch / 启动

From the checkout, after the human has agreed to the instructions and budget, use one of the copied launchers. The syntax is `N AGENT [ARG ...]`; the launcher appends the local protocol and task path as the final prompt argument. It launches a fresh process each time and runs in the checkout regardless of the caller's current directory. The commands below assume the task is named `task-a`.

### Nushell (Windows, Linux, macOS)

```nu
nu .swe-loop/tasks/task-a/loop.nu 10 claude -p
nu .swe-loop/tasks/task-a/loop.nu 10 codex exec --sandbox workspace-write
```

### Bash (Linux, macOS, WSL, Git Bash)

```bash
bash .swe-loop/tasks/task-a/loop.sh 10 claude -p
bash .swe-loop/tasks/task-a/loop.sh 10 codex exec --sandbox workspace-write
```

### PowerShell 7 (Windows, Linux, macOS)

```powershell
pwsh -NoProfile -File .swe-loop/tasks/task-a/loop.ps1 10 claude -p
pwsh -NoProfile -File .swe-loop/tasks/task-a/loop.ps1 10 codex exec --sandbox workspace-write
```

Choose one command per run. These are examples of CLI invocation, not tested end-to-end model configurations. Add the model and permission arguments supported by your installed CLI before the appended prompt; avoid resume/continue flags. Configure sufficient permissions for unattended task-local file edits and authorized tests, without bypassing safety controls. Check `claude --help`, `codex exec --help` and your own CLI policy. If needed, adapt the local script or wrap a different noninteractive backend. A recent Nushell (e.g. 0.117 series) is recommended for wrapped arguments and `path self`.

每次运行选择一个 Launcher 和 Backend. 上述命令中的 `N=10` 是最多 10 次新的非交互式 Session, 不是 Tool Call 数, Token 限制或完成条件. 使用实际 CLI 支持的模型与权限选项, 不使用 Resume/Continue 模式. 示例本身尚未通过真实 Backend 的端到端验证, 请先在临时项目做一次小预算 Smoke Test. 不默认关闭 Sandbox 或权限检查.

The loop is foreground-only. To manage several tasks, run each in its own terminal or a deliberately chosen OS process/session. Do not run multiple writers in the same checkout or multiple loops against the same task. For concurrent writing tasks in one repository, use separate Git worktrees/checkouts manually, with a local workspace inside each. No global daemon, lock manager or auto-merge exists.

多个任务可以在不同终端独立运行. 同一 Repository 的并发写任务应手动隔离 Git Worktree/Checkout. State 目录的隔离不等于代码隔离. Planner 不需要保持在线.

## 4. Review, stop and resume / 审查, 停车, 恢复

Read `questions/`, `notes/` and `progress/` when convenient. The Planner can summarize them or help answer decisions; the human can also read them directly. Write agreed answers and corrections as follow-up files in `instructions/`, explicitly referring to old guidance and questions. Independent work can proceed while a question awaits input; the agent should park when nothing authorized remains.

阅读 State 不要求同步对话. Human 可以让 Planner 归纳进度, 证据和 Questions, 再将确认的回答写入 Instructions. 如果问题依然有效, Agent 在下一轮消费该反馈. 不要把沉默当作批准, 也不要在运行期间同时改写 Agent 的工作记录.

The optional `STOP.md` file is the only explicit stop signal. Either human or agent can create it with a reason. The launcher checks existence before each new invocation. It does not kill a currently running agent. Wait for the current loop to exit (or use OS controls in an emergency), inspect changes, resolve the reason, remove the file if authorized, and rerun with a new finite budget. If the child process fails or the budget is exhausted, inspect the actual state before rerunning. No automatic wakeup, timeout, retries or recovery is supplied.

All three launchers write a result line to stderr after each child returns and a batch summary on a normal stop or child failure. For example, a child that requests review on the last allowed call produces `[swe-loop] batch used=1/1 reason=stop_file`. The reasons are `backend_error` (nonzero child exit), `stop_file` (inspect STOP.md) and `budget` (no calls left), in that priority order. A pre-existing stop consumes zero calls. Elapsed seconds are approximate. Setup errors and externally interrupted processes can leave incomplete logs. A summary describes execution only. Acceptance still requires reviewing the artifacts.

`STOP.md` 用于声称完成等待验收, 全局阻塞或人工暂停. 它只阻止下一次 Session 启动, 不强制中断当前进程. 原 Loop 退出并处理原因后, 由 Human/Planner 移除文件, 使用新预算重新启动. 预算耗尽或进程失败也应检查实际状态. Agent 自称完成并不代表验收通过.

## 5. Test status / 测试状态

All tests use disposable directories and local mock processes. No model calls or credentials are required.

| Shell | Installer | Launcher |
|---|---|---|
| Bash | `bash tests/install.sh` | `bash tests/smoke.sh` |
| Nushell | `nu -n tests/install.nu` | `nu -n tests/smoke.nu` |
| PowerShell 7 | `pwsh -NoProfile -File tests/install.ps1` | `pwsh -NoProfile -File tests/smoke.ps1` |

The Bash smoke suite also exercises Nu and pwsh when available. Each launcher suite tests a bounded number of fresh processes, working directory and arguments, both stop paths, manual restart, child failure, invalid budget and missing protocol. Installer suites cover idempotency, upgrade, protected local files and independent task snapshots.

三套启动器在 Windows 上各通过 7 项模拟测试。安装测试覆盖首次安装、重复安装、显式升级、本地文件保护和已有任务副本独立性。三个安装器均已在本机通过旧版升级和文件锁定失败回滚测试。

The first Windows pilot (Nushell 0.116.1, Codex CLI 0.177.4) exercised real Nu invocations with an explicit model, native executable and workspace-write sandbox. Verify the effective sandbox and a disposable write when changing CLI settings. On this host, ignoring user configuration also dropped the Windows sandbox selection. A successful process exit alone did not prove a write succeeded.

第一轮工程实验用 Nu 启动了真实 Codex CLI。若测试框架无法写入默认临时目录，可在任务的 `scratch/` 下为每次运行分配新目录。工程质量和人工注意力收益仍需分别验收，详见设计文档第 11 节。

## 6. Philosophy / 设计原则

Keep the loop simple. Let the Planner and human decide the necessary level of design. Let execution sessions choose bounded useful work and record evidence. Preserve files, not conversation dependence. Evaluate task reliability and human attention before adding orchestration mechanisms.

让 Human 决定何时关注哪个任务, 而不是让 Agent 调度 Human Attention. 先跑任务, 收集真实证据, 再针对确实发生的问题增加机制.
