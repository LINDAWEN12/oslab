# Mini AgentOS 最终报告分章稿（郭：§3.6 任务调度 & §3.7 协作通信 & §5 演示说明 & §6 局限与改进）

> 说明：本稿供**林**统稿合入 `docs/10-最终报告.md`。文中模块与行为描述均以 `main` 分支当前实现（124 项测试基线）为准。

---

## 3.6 任务调度

传统操作系统通过 CPU 调度器在有限核数上分时复用大量进程；Mini AgentOS 面对的是另一类调度问题——**何时触发任务、按什么顺序激活、以多大并发分发给 Agent Runtime**。调度模块（`agentos/scheduler.py`）围绕"触发—入队—激活—分发"四个环节实现，并将会话状态全部持久化，保证调度行为本身也可恢复、可审计。

### 3.6.1 三种触发机制

| 触发器 | 对应课程要求 | 实现要点 |
|---|---|---|
| `TimerTrigger` | 定时触发 | 内置五段 cron 解析器（支持 `*`、`,`、`-`、`/` 语法，分钟级精度），默认 `0 8 * * *` 每日 8 点触发论文跟踪任务；时钟与睡眠函数均可注入，测试可离线快进 |
| `EventTrigger` | 事件触发 | 订阅消息总线指定 topic，消息到达即生成任务，实现"事件驱动"的异步协作 |
| `DependencyTrigger` | 依赖触发 | 等待一组前序任务全部进入 `DONE` 才生成下游任务；采用**回调通知**（`notify_completed` 置位 `asyncio.Event`）而非轮询，空转零开销 |

### 3.6.2 持久化任务队列与并发分发

1. **队列落库**：`Scheduler.submit()` 仅做登记与事件发布，任务实体经 `StateStore.enqueue()` 写入 SQLite `tasks` 表（状态 `PENDING`）。进程重启后队列不丢，守护进程启动时可经 `recoverable_tasks()` 扫描并恢复中断任务。
2. **拓扑激活**：`dispatch()` 循环从库中取出 `PENDING` 任务，逐个检查 `depends_on` 中的前序任务是否全部 `DONE`，仅调度依赖已满足的任务；某任务完成后 `activate_dependents()` 立刻唤醒其下游，形成依赖链式推进（演示中 Collector → Reader → Writer 即由此串接）。
3. **并发上限**：分发层以 `asyncio.Semaphore` 限制同时执行的 Agent 数量（默认 `max_concurrency=4`），类比 CPU 核数约束，防止任务洪峰耗尽模型配额或系统资源。
4. **角色路由**：任务携带 `agent_profile`，调度器优先将其分发给同角色的 Runtime 实例（Collector/Reader/Writer 各就各位），无匹配时按轮转兜底。

调度全过程通过 `task.enqueued` / `task.activated(reason=timer|event|dependency|submit)` / `task.finished` 事件留痕，可在只读面板与 Web UI 的"队列调度"视图中实时观察。

---

## 3.7 协作通信（IPC）

传统 OS 中进程间通信依赖管道、Socket 与共享内存；AgentOS 中 Agent 之间交换的是**语义对象**（论文列表、摘要草稿、完成信号）。本系统在 `agentos/ipc.py` 中提供两类互补原语：

### 3.7.1 MessageBus —— 发布/订阅消息总线

- **语义消息**：以 `AgentMessage`（含发送者、topic、JSON 负载、时间戳）为单位按主题发布，订阅者以异步迭代器逐条消费。
- **背压控制**：每个订阅者对应一个有界队列（默认容量 128），队列满时发布方阻塞等待，防止"快生产、慢消费"压垮内存——对应 OS 中管道写端阻塞的语义。
- **持久化与有序性**：发布在单把 topic 级锁内完成，消息同时追加到 `StateStore` 的 `bus:<topic>` 历史键，崩溃后消息不丢、同主题严格保序；`close()` 向所有订阅队列投递终止哨兵，保证消费者优雅退出。
- 契约测试覆盖：不丢不乱序、并发写无竞态、订阅背压、持久化回放（`tests/contract/test_ipc.py`）。

### 3.7.2 SharedState —— 原子共享状态

- 构建在 `StateStore` 的 KV 表之上，提供 `get/set/update` 与带去重的 `append`。
- 核心是 `kv_update` 的**原子读-改-写**：事务以 `BEGIN IMMEDIATE` 开启（写入前即取预留锁），配合全局写锁串行化，多个 Agent 并发更新同一键不会产生竞态——类比 OS 对共享内存区的互斥保护。
- `append(..., unique_key=...)` 支持按键去重追加，天然适配"论文池"场景：同一篇论文无论被哪条链路重复发现，只入库一次。

### 3.7.3 演示链路中的分工

在论文跟踪演示中，两类原语按"**数据走共享状态、信号走依赖触发**"的原则组合使用：Collector 将抓取的论文列表写入共享状态 `papers` 键；Reader 经依赖触发激活后从池中读取、筛选，将摘要草稿写入 `draft` 键；Writer 读取草稿并生成当日简报。三个 Agent 互不直接引用，替换任一角色不影响其余两者，体现了内核级 IPC 带来的解耦能力。

---

## 5. 演示说明

### 5.1 演示场景

每日跟踪 arXiv 网络安全方向（cs.CR）新论文：Collector 定时抓取 → Reader 筛选并撰写摘要 → Writer 汇总生成 Markdown 每日简报。该场景天然覆盖课程要求的全部内核能力：定时/依赖调度、多 Agent 协作、工具调用、权限管控、记忆去重与断点续跑。

### 5.2 演示流程（现场照此执行）

| # | 操作 | 预期观察点 | 证明的能力 |
|---|---|---|---|
| 1 | `python -m cli run-demo` | Collector→Reader→Writer 依次 `done`，输出简报路径 | 依赖调度、多 Agent 协作 |
| 2 | `python -m cli panel` / `python -m cli web` | 四视图：队列调度 / 步级执行轨迹 / 工具与权限决策 / 快照 | 可观测性 |
| 3 | `python scripts/demo_breakpoint.py --phase crash` 后 `--phase resume` | 进程中断→新进程 `restored=true, from_step=k` 恢复→产物与不中断字节级一致 | 断点续跑 |
| 4 | 触发 `send_email` → `confirm approve` | 任务挂起 `waiting_confirm`，批准后幂等续跑、审计留痕 | 权限 Confirm |
| 5 | 尝试越权写 / `delete_data` | `permission.decision=deny`，零副作用 | 权限 Deny |
| 6 | 构造非法工具参数 | `tool.result(ok=false, error_code=invalid_args)` | 参数校验 |
| 7 | `python -m cli llm-check --tools` / `--source arxiv` | 真实 DeepSeek 工具调用三 PASS、真实论文抓取 | 真机联调 |

演示默认使用内置论文数据与确定性演示模型，**离线、无 API Key、逐次结果一致**；真实模型与真实数据源可经配置即时切换，兼顾可复现性与真实性。完整步骤见 `docs/06` Runbook，录屏成片见 `docs/demo/demo.mp4`，一页纸脚本见 `docs/demo/one-page-script.md`。

### 5.3 验证体系

- **契约测试**：9 大内核模块均有接口级契约测试，连同 e2e 用例共 **124 项全部通过**（Windows 11 / Python 3.12；CI 覆盖 Ubuntu + Windows × Python 3.11/3.12）。
- **端到端测试**：断点续跑一致性（中断恢复产物与不中断一致）、Confirm 挂起-确认-恢复幂等、论文流水线全链路。
- **对照实验**：与"无统一调度、无快照、无参数校验"的基线实现对比任务成功率、工具调用成功率、平均步数与 token 消耗、断点续跑恢复正确率五项指标（见 §4 与 `experiments/results.csv`）。

---

## 6. 局限与改进

1. **单机单进程架构**：调度与执行基于单进程 `asyncio`，并发上限为信号量级的协程并发，尚不支持跨机器分布式分发与故障转移。后续可引入分布式队列（如 Redis Streams）与 worker 注册机制。
2. **消息总线尚未接入演示链路**：`MessageBus` 已实现并通过契约测试，但论文演示的数据传递目前经由共享状态完成；计划让 Collector 完成时向 `papers.new` 主题发布事件，使 EventTrigger 与依赖触发形成双通道，进一步展示事件驱动调度。
3. **调度粒度与策略较基础**：cron 最小粒度为分钟，分发策略为"依赖就绪 + 角色匹配 + 轮转"，未实现优先级、抢占与资源感知调度；可在保持接口不变的前提下引入优先级队列与配额管理。
4. **上下文预算为估算值**：记忆裁剪基于中英文启发式 token 估算（中文按字、英文按词），与真实 tokenizer 存在偏差；可接入模型官方 tokenizer 提升裁剪精度。
5. **权限策略为静态配置**：白名单与三态名单来自 `config.yaml`，运行期不可热更新，也未区分 Agent 角色的差异化授权；后续可引入基于角色的访问控制（RBAC）与策略热加载。

上述局限均不影响内核契约的稳定性——相关接口（触发器、记忆后端、权限引擎、IPC 原语）均已抽象冻结，改进可在不破坏既有 124 项测试的前提下增量落地。
