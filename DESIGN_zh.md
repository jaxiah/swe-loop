# swe-loop: 设计文档

[English design](DESIGN.md) | [Planner 协议](planner.md)

## 1. 设计目标与基本立场

swe-loop 是一套面向长程软件工程及研究任务的 Protocol-based Harness. 它由 Human 主导的交互式 Control Plane 和以局部文件状态为基础的 Execution Plane 组成. 这是用于真实任务实验的架构, 而不是一套已经证明能够完全自主开发软件的系统.

两个目标具有同等优先级:

1. **Task Reliability**: 可靠地完成有实际价值的任务, 满足真实需求, 提供可检查的证据, 控制回归, 方向偏离和返工.
2. **Human Attention Scalability**: 让一个人能够同时管理多个有意义的任务, 而不是在单项任务中与 Coding Agent 频繁进行同步交互, 耗尽注意力.

第二个目标不等同于让 Agent 更快或者同时启动更多 Agent. 如果 Agent 产生大量难以审查的代码, 反而可能制造更多人工负担. 理想方式是 Human 设计任务, 授权有限执行预算, 然后切换到另一个任务. Human 在方便的时候回来看前一个任务的进度, 回答问题, 决定是否继续或验收.

Human Participation 和 Human-Agent Synchronization 是两个独立维度. 人仍然可以大量参与, 甚至高频参与, 但不必持续在线等待某个 Agent Session. 我们希望保留决策权和必要审查, 同时减少被迫等待, 注意力碎片化和重复操作. 最大化 Agent Autonomy 不是设计目标.

核心原则是 **Standardize the communication, not the workflow.** 标准化通信, 而不是标准化整个工作流. 任务和项目决定需要多少 Planning, Documentation 和 Experimentation. Harness 提供稳定的通信约定和可反复启动的短生命周期执行单元, 不规定一套固定的软件工程过程.

## 2. 设计灵感与基本原则

### 2.1 陈乐群公开披露的 Agent Loop

直接灵感来自陈乐群在 AgentSys 上介绍如何使用 Coding Agent 构建大模型训练框架 Lotus 的演讲. 演讲于 2026 年 11 月 17 日进行, 文字材料日期为 2026 年 12 月 10 日. 本项目关注的是其中的 Agent Loop, 不讨论 Lotus 的分布式训练架构和性能结论.

原始资料: [中文演讲全文](https://abcdabcd987.com/2026/12/10/lotus-2611-agentsys/), [英文演讲全文](https://le.qun.ch/en/blog/2026/12/10/lotus-2611-agentsys/), [Slide 27](https://abcdabcd987.com/images/20261210-lotus-2611-agentsys/slide_27.png), [Slide 28](https://abcdabcd987.com/images/20261210-lotus-2611-agentsys/slide_28.png).

Slide 27 展示的明确标为 simplified 的 Outer Loop 如下:

```bash
for iteration in $(seq 1 "$N"); do
    claude -p "$(cat loop.md)"
    # record, commit, sync
done
```

其三个核心原则是 Fresh Session, One Useful Next Item, State Lives in Files. 这段演讲强调真正困难的是任务本身及其 Feedback, 而不是循环. 一次 Claude Session 可以使用 Coding Agent 内建的推理, 工具调用和测试循环, 并非一次模型推理或者一次 Tool Call.

Slide 28 展示了以下目录结构, 此处保留原始示例文件名:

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

讲者解释了 `instructions/` 是 Human Input, `questions/` 用于 Agent 向 Human 提问或请求决策, `notes/` 供 Human 和后续 Agent Session 阅读. 其余文件用于 Agent 自己的 Bookkeeping. 他报告这种简单配置对从零构建训练框架和深入研究课题都很有效. Follow-up 文件名表明 Human 可以在多轮迭代后补充指导.

以下细节**不能从这两页 Slides 和文字说明中确定**: 实际 `loop.md` 的内容, 省略的 record/commit/sync 如何实现, 如何处理终止和失败, Questions 如何过期或关闭, 是否一个长程任务一个 Workspace, Human 参与的工作量及频率, 是否有另外一个交互式 Planner, 每轮验证及最终代码集成的具体方式. 我们不把隐藏机制的猜测当成事实, 也不声称复刻了未公开源码. Control Activities 可以由 Human 单独承担, 也可能由 Human 借助交互式 Agent 完成.

swe-loop 刻意将已经披露的机制作为初始 Execution Plane 的充分性假设: 使用通用 Agent, 每次 Fresh Session, 有限 Invocation Budget, One Useful Next Item, 文件作为状态载体, 不引入 Role Scheduler. 我们自己编写的局部协议和微小的停止约定属于本项目设计, 不是陈乐群原始 Prompt 的引文.

### 2.2 Control Plane 的设计原则

Control Plane 将高不确定性的设计和 Human 决策与有限授权范围内的执行分离. 其职责是澄清任务目标, 讨论技术方案及权衡, 确定范围和资源限制, 明确适当的验收证据, 并通过反馈调整正在推进的任务. Human 保留关键决策和最终验收权. Planner 可以辅助这些活动, 但无需在 Execution Loop 运行期间持续在线.

任务状态外部化到文件, 使执行可以使用相互隔离且可替换的 Session, 从 Checkpoint 恢复而无需重放对话. 相关任务可以复用 Planner, 以保留 Strategic Context; 不相关任务无需继承大量 Implementation/Debug 历史. 通过客观证据和反馈纠正错误并进行审查. 高能力智能可以集中用于设计和决策, 每个任务则按需要使用合适的较低成本 Execution Model.

设计刻意保持灵活: 简单任务可能只需要一份指令, 复杂任务则可能需要详细技术设计, 测试策略或特定决策的人工审批. 将实际有用的内容写入 `instructions/` 即可, 不规定文档层级, 审批序列或 Machine-readable Artifact 语义. 通信接口保持稳定, 工程工作流由具体任务决定.

## 3. 总体架构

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

**Control Plane**: 交互式 Human + Planner, Planner 通常是高能力 Coding Agent Session. 两者讨论目标, 技术权衡, 架构, 资源和验收, 初始化 Workspace, 审查和调整任务. Control Plane 是逻辑上的职责集合, 不是必须存在的 Server, Daemon 或每轮 Model Call. Human 也可以直接读写 State. Planner 在 Dispatch 后可以离线, 无需等待和启动每一轮执行.

**Persistent State**: 每个长程任务对应一个局部 Workspace, 位于实际执行任务的 Checkout 中. 它是两层 Plane 之间以及不同 Agent Session 之间的持久化接口, 同时包含局部 Execution Protocol 和 Launcher. State 与真实代码, 测试结果, 实验输出及环境共同构成任务状态, Markdown 不替代这些真实 Artifact.

**Execution Plane**: 普通 Shell 循环重复启动非交互式 Fresh Coding Agent. 每次 Session 选择工作, 调用工具, 测试, 记录 State 并退出. 下一个 Session 读取更新后的 State. 不需要专职 Implementor/Verifier, 不需要额外 LLM Orchestrator 或 Semantic Scheduler. Launcher 不理解任务和反馈的语义.

职责边界非常重要. Planner 是 Harness-aware 和 Task/Project-aware 的; Execution Agent 是 Task-aware 的, 只需要局部协议, 当前 Workspace, 实际代码及工具. Shell 不承担智能判断. 这种隔离是逻辑上的, 不意味着操作系统级文件权限隔离, 仍需依靠实际 CLI 的权限策略和 Checkout 隔离.

## 4. 安装位置与 Task Workspace

使用 Codex 时可从源码目录任选 `bash install.sh`、`nu install.nu` 或 `pwsh -File install.ps1`，将 Control Plane 安装为用户级 `$swe-loop` Skill。安装版含 Planner、完整设计和执行模板。Planner 从 Skill 所在目录复制模板，执行会话只需要项目和本地任务目录。更新安装副本时，Bash 和 Nu 使用 `--update`，PowerShell 使用 `-Update`，进行中的任务继续使用自己的副本。下图展示手动部署所用的源码布局。

全局 Harness 是供 Control Plane 使用的协议和模板库, 可以放在其他指定位置:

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

Planner 在实际项目 Checkout 下创建可独立执行的 Workspace:

```text
project/
├── src/                         # 实际项目, 不限制布局
└── .swe-loop/
    ├── PROJECT.md               # 可选, 主要供 Planner 保存战略知识
    └── tasks/
        ├── task-a/
        │   ├── loop.md          # 从模板复制的局部协议
        │   ├── loop.nu          # 也可用 loop.sh 或 loop.ps1，从模板复制
        │   ├── instructions/    # Human 授权的任务指导
        │   │   └── 01-goal.md
        │   ├── questions/
        │   ├── notes/
        │   ├── todo.md          # 可选工作状态
        │   ├── decisions.md     # 可选
        │   ├── progress/        # 可在首次迭代时按需创建
        │   ├── scratch/         # 可选
        │   └── STOP.md          # 仅在停车/停止时存在
        ├── task-b/
        └── task-c/
```

最小 Bootstrap 包含 `loop.md`, 一个 Launcher, 含至少一份已获 Human 授权且可执行的任务指导的 `instructions/`, 以及 `questions/` 和 `notes/`. Planner 可初始化更多工作状态, Agent 可以按需创建工作文件. 局部协议要求每轮留下简短 Progress Record, 但没有程序解析或强制其格式. 可根据实际任务添加其他文档和实验记录. `.swe-loop/tasks/<task>` 的名称及目录深度是 Launcher 的具体约定, 应保持此布局或主动修改 Launcher. 不规定设计文档层级, 不需要 Status JSON, Config JSON 或审批数据库.

Planner 将模板协议和 Launcher 复制进去, 不使用指向全局 Harness 的 Symbolic Link. Protocol 的内容可以是 Task-agnostic 的, 但其实例是 Task-local 的. 全局 Harness 改变或被移除后, 已有任务仍能依据局部协议运行. 更新模板只自动影响新建任务; 修改现有任务协议需要 Human/Planner 在停止边界明确决定. Workspace 对 Harness 协议自包含, 并不意味着它也包含 Coding Agent 可执行文件, 真实项目, 凭据和计算环境.

默认将项目状态保存在本地, 不纳入 Git 版本控制. Harness 不会自动修改 `.gitignore`, Commit, Push 或 Upload. Planner 可讨论后使用 `.git/info/exclude` 或其他合适的本地排除规则; 按需要选择备份策略. Project-level `PROJECT.md` 是可选知识文档, 主要供 Planner 阅读, 不会注入每个 Execution Session. 将任务真正需要的项目约束或本地引用写进该任务的 Instructions 即可.

## 5. 文件系统就是通信接口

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

| 局部文件/目录 | 用途 | 写入约定 |
|---|---|---|
| `instructions/` | 目标, 约束, 技术设计, 预期证据, 补充指导, 已授权的回答 | Human/Planner 写, Agent 读 |
| `questions/` | 需要决策的问题, 阻塞点, 备选方案及证据 | Agent 写/更新, Human/Planner 读 |
| `notes/` | 可复用的发现, 实验结论, 失败原因, 证据位置 | Agent 写, 后续 Session 和 Human 读 |
| `todo.md` | 当前可调整的工作队列 | Agent 维护, 可选 |
| `decisions.md` | 授权范围内实际做出的决策及原因 | Agent 维护, 可选 |
| `progress/` | 每轮的结果, 证据, 限制及后续工作 | Agent 追加唯一记录 |
| `scratch/` | 临时脚本, 数据和探索产物 | Agent 管理, 可选 |
| `loop.md`, Launcher | 局部执行协议和启动命令 | Human/Planner 所有 |
| `STOP.md` | 停止/停车信号及原因 | 双方可创建, 仅 Human/Planner 在审查后移除 |

这里的 Ownership 是自然语言协议, 不是文件 ACL. Human 可以检查任何 State; Planner 通常应通过 `instructions/` 传递修改要求, 而非与运行中的 Agent 同时改写工作队列. Agent-owned Record 不能默默替换已有授权. 不设置元数据 Schema 或文件命名解析器.

### 5.1 Instructions 是灵活的, 不是固定 Artifact 流程

对小任务, 一份 `instructions/01-goal.md` 可能就够了. 对架构重构任务, 可以自然形成 `01-goal.md`, `02-design.md`, `03-test-strategy.md` 等. 如果任务确实需要明确的审批点, Planner 可以引入, 但不存在程序化 Gate. 唯一要求是 Execution Agent 能够从局部 Instructions 恢复已经授权的目标, 范围, 约束, 必要背景, 预期证据, 决策边界和相关资源限制. Planner 的聊天历史并不等同于持久化授权. 不应对草稿或相互矛盾的 Instructions 启动执行.

建议使用编号或时间标记追加 Follow-up, 不覆盖全部历史. 新指令应明确对应哪个 Question, 替代哪些旧指导. 编号只帮助排序, 不会自动解决矛盾. 重大范围或技术方向变更应在停止边界进行. 当前 Session 未必会立刻看到新写入的文件, 可能要等它重新读取或退出. 尽可能一次性发布完整文件, 例如先写临时文件再重命名; 避免双方同时编辑同一文件. 沉默不是批准.

以下是示意性案例, 不是必需的文件模板:

```markdown
# 01-goal.md
优化目标 GPU 上的 GEMM Kernel, 不改变公共 API.
保持现有精度要求. 建立可复现 Baseline, 运行数值正确性测试,
在相同 Shape 和环境下报告实测吞吐量. 不得擅自引入依赖或降低精度.
不 Merge 或 Push. GPU 实验预算按已商定的范围执行.
```

发现精度和性能之间的权衡后:

```markdown
# questions/003-precision.md
Open. 现有指令要求保持当前数值容差.
一种低精度累积路径可能更快, 证据见 notes/accumulation.md.
需要决策: 是否允许改变容差? 建议保持原容差, 除非应用负责人批准.
正式实现依赖该决定, 但现有路径的 Profiling 可以继续.
```

Human 授权的 Follow-up:

```markdown
# instructions/02-answer-003.md
回答 questions/003-precision.md: 保持原容差.
确认 01-goal.md 的约束. 如果低精度路径不能通过参考测试, 则放弃它.
继续不依赖此决策的 Profiling 工作.
```

### 5.2 记忆与证据

`progress/` 回答某轮发生了什么; `notes/` 回答从中学到了什么且未来还需要知道; `decisions.md` 记录实际决策; `todo.md` 表达剩余工作. 它们互相补充, 无需重复记录. 如果没有可复用知识, 不需要为了形式每轮写一篇 Note. 适当保存实验命令, 输入, Revision, 环境, 输出位置, 让新的 Session 可以复现或检查结论. 记录应简洁, 不能用长篇文字替代真正的测试或测量. 只持久化必要且合适的信息, 不在 State 中记录秘密或提交敏感日志.

## 6. Control Plane 的 Task Lifecycle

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

1. Planner 理解全局 Harness 及项目背景. 根据实际需要提问, 重点讨论真实工程决策, 而不是完成固定表格.
2. 与 Human 确认任务和授权边界. 创建唯一命名的 Task Directory, 复制局部协议和 Launcher. Instructions 详细程度由任务决定. Human 可在 Dispatch 前检查它们; 不把尚未批准的建议当作授权.
3. 选择 Execution Backend/Model, 实际 Checkout, 权限, 有限预算 `N` 和所需的单 Session/资源限制. 在单独终端或明确授权的 OS 进程中启动. Launcher 本身是前台程序, 不提供后台服务; Planner 说已经启动不等于真实进程存在.
4. Human/Planner 可以在运行过程中检查 State, 回答问题, 或完全离开当前任务. 何时审查由 Human 决定, 不需要每轮召开一次会议. 重大设计调整时, 先让 Loop 到达安全停止边界, 再协调修改.
5. 任务完成声明, 停车, 失败或者预算耗尽后, 检查实际证据, 决定继续, 调整指令和资源, 放弃或者验收. Agent 声称完成不等于最终验收. Merge/Integration 仍需要明确 Human 授权. 有价值的任务状态可归档.

Planner 可以在同一 Workstream 的相关任务间长期复用. Strategic Context 包括架构, 项目约束, 长期偏好及历史决策, 对跨任务的一致性有帮助; 而大量工具调用和实施细节则可能成为噪声. 将关键项目知识提炼到项目文档或可选 `PROJECT.md`, 将任务知识保存在各自 Workspace. Workstream 明显变化或 Context 陈旧时可更换 Planner. Fresh Planner 不保证完全恢复旧会话的思维细节, 但任务的继续运行不应该依赖旧 Planner 持续在线.

## 7. Execution Loop 的具体机制

这里有两层 Loop. **Inner Loop** 是 Coding Agent 自带的 Reasoning/Action/Observation 循环; **Outer Loop** 是 Shell 重复启动该可执行程序. Shell 不需要重新实现 Agent 的工具, 推理, Context Compaction, Planning 或测试能力.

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

一次 Iteration 对应一个有价值的结果或有意义的 Checkpoint, 不是固定 TODO 项, 时间, Token 数或代码行数. 例如通过测试的实现, 根因分析, 回归测试, Benchmark, 能够排除一条错误路线的实验. 小任务可以在一轮完成, 大工作项可以跨多轮. Agent 可以根据新证据改变工作队列, 但不能无声扩大已授权范围. 每次先阅读当前 Instructions, 再选择性加载相关状态和代码, 不必重放所有历史. Session 结束前应留下足够信息和证据, 让完全新的 Session 可以继续.

局部 `loop.md` 定义行为及结束约定. Launcher 将绝对 Task Workspace 路径和局部协议文本作为 prompt, 在实际 Checkout (Task 目录向上三级) 启动外部 Agent. 不传入全局设计文档, 其他 Task State 或 Planner 的对话历史. 实际 Coding CLI 仍可能加载自身的用户级/项目级指令和配置, swe-loop 不负责禁用它们. Fresh 指每次新的非交互式调用, 不使用 Resume/Continue 参数; 不表示清除服务端缓存, 模型记忆或 System Prompt. Backend 必须实际支持这一约定.

真正核心的 Shell Logic 只有几行:

```bash
for ((i=1; i<=n; i++)); do
    [[ ! -e "$task/STOP.md" ]] || break
    prompt=$(printf 'Task workspace: %s\n\n' "$task"; cat -- "$task/loop.md")
    "$@" "$prompt"
done
```

Bash、Nushell 和 PowerShell 7 启动器会检查参数、定位 checkout、把调用记录写到 stderr，并在子进程非零退出时停止。Codex、Claude Code 和 GitHub Copilot CLI 可以用 `N AGENT [MODEL [EFFORT]] [-- BACKEND_ARG ...]` 简写启动。比如 `bash .swe-loop/tasks/task-a/loop.sh 10 codex gpt-6.2-sol high`。带连字符前缀的命令按末尾的 agent 名称选用参数映射，启动时使用调用者提供的命令。

省略模型和推理档位时，使用后端默认设置。只指定档位时，模型位置用 `-`。简写启动 Windows 的 `.cmd` 或 `.bat` 包装器时，prompt 通过 stdin 传递。已有的完整命令和自定义可执行程序可以直接传入原生参数。对能识别的后端，可以用 `--raw` 显式选择这种写法，prompt 仍作为最后一个参数。两种写法都沿用后端自身的配置和权限。

`N` 只计算本批次尝试启动的 Agent Invocation 数量, 不代表完成的工作数, 费用限制, 时间限制, Tool Call/Turn 限制或完成条件. 新一轮执行使用新的有限预算, 不是恢复对话; 终端 Counter 会重置, 历史 Progress 由唯一命名的文件表示. 如有需要, 由 CLI 或 OS 设置单 Session 资源限制. 一个永不退出的 Session 可能卡住整批任务, Harness 没有内建 Timeout 和 Process-tree Manager. 日志为普通终端输出, 可自行捕获. Launcher 不实现原始 Slide 中省略的 record/commit/sync, 记录由协议负责, Git 操作必须遵守实际授权.

Launcher 可在每次 Fresh Invocation 前检查可选的开始时间和截止时间。已启动进程的硬截止由 Host 或 Backend 执行，任务资源的访问由任务环境管理。环境变量和日志约定见 [Launcher 使用说明](README.md)。

## 8. Feedback, Blocker 和停止恢复

编译器、测试和 Benchmark 为当前会话提供反馈，Notes 和 Progress 为后续会话保留证据。Questions 把未解决的决策反馈给 Human。控制面在 Instructions 写入答复、审查结果和纠正意见。当前会话读取适用答复后，可在已授权的范围内继续。范围或方向的重大调整在停车边界进行。执行结束后可以独立复验。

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

Question 可能是 Local Blocker, 即部分依赖该决策的工作被阻塞, 但还有其他有意义的独立工作; 也可能是 Global Blocker, 即没有安全且合法的工作可以继续. 协议要求在前一种情况选择独立工作, 在后一种情况停车. 不基于未经授权的决策进行代价高昂的 Speculative Execution. 等待时不要反复产生相同问题. 后续实验可能解决问题, 问题也可能被替代或过期; 应维护问题的最新背景并保留历史, Human 或后续 Agent 在使用答案之前检查其适用性. 问题状态以任务文件和保留的历史为准。

控制面准备主动跟进任务时，可在派发前通过指令授权短暂答复窗口，从阻塞问题写入时计时。保存检查点后，当前会话可在预算内等待一次剩余时间。停车或继续前，检查停车请求和适用的书面决定。支持的执行后端可以选择在工具调用边界提醒任务文件有变更，具体授权和指令仍以任务文件为准。

`STOP.md` 是对原始公开目录模式的一个微小扩展. 文件内容供人和 Agent 阅读, Shell 不解释其语义. 原因可以是任务声称完成等待审查, Global Blocker, 缺少授权或者人工暂停. 说明证据和下一步需要做什么. Launcher 在**启动下一次 fresh session 前**用文件是否存在决定是否放行。子进程非零退出时，如果文件存在，会额外记录这个事实。 运行中创建文件并不会 Kill 当前 Session. 协议要求 Agent 在安全 Checkpoint 尊重 Stop, 但它可能不会立即读取到该文件. 不要在旧进程仍运行时实质性修改 Instructions; 紧急停止时使用 OS 控制并检查部分修改. 前一个 Loop 已经退出, Human/Planner 处理完停止原因并授权新批次后, 才移除 `STOP.md` 并重新启动. 不设置轮询或 Event-driven Wakeup, 停车后不会启动 LLM 空转. 如果 Agent 已被阻塞却没有写 STOP, 仍可能浪费剩余预算. 这是当前实验的明确限制.

Shell 成功退出只意味着调用正常结束或不再有新调用, 不表示测试通过或任务验收. 子进程非零退出会停止批次; 重新运行前应检查代码修改和记录. 中断写入和不完整修改可能保留下来, 因此恢复时以实际代码和证据为准, 不能假设事务完整性. 批次预算耗尽后，由 Human 检查状态再决定是否授权下一批。任务累计预算按已启动的 fresh session 计，包括被中断的会话。

## 9. Human Attention, 并发任务和异构智能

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

每个 Task 独立定义范围, 可具有不同预算和 Execution Model. 停车任务不再产生 Agent Invocation, 其他无依赖任务无需等待. 高能力智能用于高不确定性的设计和关键决策, 较低成本模型用于执行实验. 良好的指令和客观 Feedback 可以降低推理负担, 但不保证低成本模型足够. 需要时可以在批次之间手动更换模型或 Backend. 两个 Plane 不需要来自同一厂商或同一种 CLI. 没有自动模型升级策略.

State 隔离不同于代码隔离. 不要在同一个 Checkout 中并发运行多个写代码的 Agent, 也不要针对同一个 Task 启动两个 Loop, 除非刻意协调. 没有 Lock Manager 和 Worktree Manager. 同一 Repository 的并发写任务应手动通过 Git 创建独立 Branch/Checkout/Worktree, 在各自实际 Checkout 中初始化 `.swe-loop/tasks/...`; Planner 可以记录其位置. 独立 Repository 同样适用. Merge Conflict, 依赖顺序, 共享 GPU 显存, 磁盘, 服务容量, 凭据及 Rate Limit 仍然存在. 独立 Branch 不意味着语义兼容, 需要单独审查集成结果. 局部协议不是安全 Sandbox, Execution Agent 的权限和任务边界仍需合理设置.

## 10. 哪些约束是真正由程序落实的?

| 机制 | 包中的实际落实 | 边界 |
|---|---|---|
| 有限 Iteration Budget | Shell `for` 循环 | 只计算 Invocation |
| 提前停止 | Shell 在边界检查 `STOP.md` | 不立即打断 Session |
| 进程失败 | Bash Fail-fast / Nu 和 pwsh 退出码检查 | 不判断语义失败 |
| Fresh Invocation | 每轮创建外部 CLI 进程 | Backend 参数和配置可能改变语义 |
| State Recovery | 局部文件及 Prompt | 没有 Schema 或必填项 Validator |
| Human Authority | Planner/Agent 协议及实际 CLI 权限 | 没有强制 Approval Gate 或 ACL |
| Task Verification | Agent 测试/证据与最终审查 | 没有独立 In-loop Verifier |
| 并发 | 独立任务目录, 手动隔离 Checkout | 没有锁, 进程管理, 冲突解决 |

不要因为某个机制理论上有价值就预先引入. 本项目没有 Python Runtime, Role Dispatcher, Orchestrator Agent, Task DAG, 固定 Artifact 层级, Validator, Handoff ID, 结构化 Feedback Database, 全局 Dashboard, 自动 Commit/Merge/Push, 后台 Daemon 或模型路由. 如果实际观察到的问题证明它们必要, 可以再做针对性实验. 包含的 Smoke Test 验证 Launcher 行为, 不是对 LLM 遵守协议的证明.

## 11. 实验与评价方法

使用真实想完成的任务, 不要只跑 Toy Demo. 先在可丢弃的 Repository 中验证真实 Backend 的 Fresh Session 模式, 写权限, 运行目录, 预算和局部状态. 再跑多种单项任务, 最后跑并发独立任务和延迟反馈场景. 与传统交互式工作方式或其他执行工作流对比时, 尽量选择可比任务类别和验收标准. 不要把任务难度和模型成本差异直接当成 Harness 的效果.

| 任务类型 | 执行结束后的独立验收证据 |
|---|---|
| 新功能 | 行为验收与回归测试 |
| Debug | 可复现问题, 根因, 修复及回归测试 |
| 性能优化 | Baseline 与相同条件实测, 保持正确性 |
| 重构 | 行为与兼容性保持, 工程质量审查 |
| 跨语言改写 | Reference Result 或 Differential Test |
| Research/Exploration | 可复现实验, 有价值的正负结果 |

可靠性方面记录 Acceptance, Regression, Scope Adherence, False Completion, Verification Quality 和 Rework. Attention Scalability 方面记录 Human Active Time (包括最终审查及集成), 被迫中断次数, 同步等待时间, 有效 Unattended Time, 验收通过的吞吐量, Concurrent WIP 以及待审查的 Attention Debt. 在可获得时记录 Model/Backend, Token 或费用, Invocation 数和总耗时. 记录 Questions, 重复劳动, 阻塞, Fresh Session 是否获得足够 State. 使用可比预算, 或明确报告预算差异. 衡量经过验证的有用结果, 不要只数 Commit 和勾选的 TODO.

批次结束后可以运行独立测试或引入单次评价 Agent, 而不把它变成 Execution Plane 的常驻角色. 实验可以故意延迟一个问题的回答, 同时让另一个独立任务运行; 测试暂停/恢复和无 Transcript 的 Fresh Session. 观察指令边界是否得到遵守, 任务能否从持久化状态恢复. 真实记录失败, 包括只是推迟人工工作而未真正减少注意力负担的情况. 高 Agent-reported Completion Rate 而低验收率, 是当前实验方案不足的证据.

一个有用的定性优化目标是在可靠性, 资源及集成约束下, 提高单位 Human Active Time 的 Verified Useful Work. 不要把复杂成果硬压成未经验证的单个数值. Human 保留随时干预和有意识地接受不完整结果的权利.

根据证据决定是否增加机制:

| 实际观察到的问题 | 可尝试的改进 (当前未实现) |
|---|---|
| False Completion 或自检不可靠 | 独立审查/Verifier 或更好的任务测试 |
| 目标漂移, 未经授权的决定 | 更明确的指令边界, 必要时硬 Gate |
| 重复或过期 Questions | 改善问题证据和生命周期约定 |
| State 丢失或重复实验 | 改善 Notes/Checkpoint 协议 |
| 连续低价值迭代 | 更严格地衡量 Progress 和停车 |
| 代码冲突 | 更强的 Checkout/资源隔离 |
| 低成本模型反复解决不了问题 | 改善指导或更强 Execution Backend |
| 多任务审查使 Human 过载 | Planner 辅助集中汇总 Questions 和待审查事项 |

尽可能一次只改变一个相关机制, 测量变化前后的效果, 保留极简 Baseline. 可靠性是 Scale 的前提, 异步性是 Scale 的手段, Human Attention 是 Scale 的瓶颈.

## 12. 当前实现状态与来源说明

此包实现了局部 `loop.md`, Bash/Nushell/PowerShell 7 Launcher, Planner Protocol 和中英文设计文档. 它是受陈乐群公开机制启发的独立实现, 不是对其未公开实现的精确复刻. 除有限预算及调用机制外, 唯一额外的程序化控制是很小的 Stop/Fail Convention. Human/Planner 负责 Workspace 创建, 不由专门 Task Management Application 执行. 请查看 `README.md` 的调用说明及 Smoke Test 状态. 在分配大量预算前, 需要在本地验证真实 CLI, 权限, Nushell/Windows 环境和实际任务效果.

本地兼容性参考: [Claude Code CLI Reference](https://code.claude.com/docs/en/cli-reference), [Codex CLI Reference](https://developers.openai.com/codex/cli/reference), [Nushell External Commands](https://www.nushell.sh/book/running_externals.html), [Nushell Custom Commands](https://www.nushell.sh/book/custom_commands), [Nushell path self](https://www.nushell.sh/commands/docs/path_self.html). CLI 参数可能变化, 应选择实际支持非交互式 Fresh Session 约定的 Backend. 运行时不依赖这些网站.
