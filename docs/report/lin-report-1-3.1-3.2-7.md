# Mini AgentOS 最终报告分章稿（林：§1 概述 & §3.1 四步循环 & §3.2 状态存储与断点续跑 & §7 结论）

> 说明：本稿供**林**统稿合入 `docs/10-最终报告.md`。模块与行为描述以 `main` 分支当前实现为准
> （`python -m pytest -q` → **124 passed**）；配图为 `docs/figures/fig6-loop.png`、`fig4-recovery.png`。

---

## 1 概述

### 1.1 问题背景

大语言模型驱动的 Agent 已经能自主规划、调用工具、多步完成复杂任务。但一旦把 Agent 用于"**长期、连续、可触发副作用**"的真实业务（每日定时抓取、写文件、发邮件、删除数据），真正的问题就不再是"模型够不够聪明"，而是操作系统几十年前就在回答的那组问题：

1. **谁来执行**：多步任务的执行循环由谁驱动？何时判定成功、失败、超时？
2. **状态存在哪里**：进程崩溃或人工确认挂起后，中间结果还在不在？能否精确续跑？
3. **它能做什么**：模型生成的工具调用是"不可信输入"，谁来校验参数、谁来决定放行/拒绝？
4. **需要记住什么**：跨步、跨任务、跨会话的经验如何分级存储与检索？
5. **什么时候运行**：定时、事件、依赖三类触发如何调度、限流、路由？

这些问题与进程管理、内存管理、系统调用、访问控制、IPC 一一对应。**Mini AgentOS 的思路就是把这层 Agent 运行所需的基础设施，抽象成一个迷你操作系统内核**——不是再造一个 Agent 框架，而是补齐 Agent 缺少的那层"OS"。

### 1.2 系统定位与设计目标

Mini AgentOS 是一个面向 AI Agent 的迷你操作系统内核，用 9 个边界清晰、可单独测试的模块回答上述问题。核心设计目标：

| 目标 | 落地手段 |
|---|---|
| **稳定（Stable）** | 显式状态机 + 每步持久化 + 增量快照，崩溃/挂起后可精确恢复 |
| **安全（Safe）** | 模型输出视为不可信输入；工具调用强制走"校验 → 权限 → 执行"四步中间件；行为级三态权限 + 审计 |
| **持续（Continuous）** | 定时/事件/依赖三类触发器 + 持久化任务队列 + 并发上限与角色路由，支持跨天运行 |

贯穿全部模块的三条原则：**职责分离**（模型只决定"下一步做什么"，执行/权限/存储/调度各归其位）、**契约优先**（跨模块只通过 `agentos/types.py` 公共类型传递，接口在 `docs/01-API-Contract.md` 冻结）、**可恢复可观测**（状态每步落盘、事件与审计双链路留痕）。

### 1.3 交付成果概览

| 维度 | 成果 |
|---|---|
| **内核功能** | 9 大模块全部落地：Runtime / Scheduler / ToolRuntime + Registry / PermissionEngine / 三层 Memory / IPC / StateStore / ModelConfig / EventBus |
| **验证** | `pytest -q` → **124 passed**；CI 覆盖 Ubuntu + Windows × Python 3.11/3.12；端到端覆盖断点续跑、Confirm 幂等、论文流水线全链路 |
| **演示应用** | arXiv cs.CR 每日论文跟踪：Collector → Reader → Writer 三 Agent 依赖调度协作，产出 Markdown 日报 |
| **AI 增强** | 真实 OpenAI-compatible 模型联调（`llm-check` 三项 PASS）、真实 arXiv 数据接入、向量记忆后端、FastAPI Web 控制台 |
| **对照实验** | 与无状态直连基线对比 5 项指标；**断点续跑恢复正确率 100%（20/20、5/5）**，基线为 N/A |
| **工程可复现** | `requirements.lock` 全 pin、`run-demo` 离线确定性、真实数据缓存 + 断网降级 |

### 1.4 论文结构

§2 系统架构与模块映射；§3 关键机制（四步循环、状态与断点续跑、权限三态、工具中间件、记忆、调度、IPC）；§4 实验方法与数据；§5 演示说明；§6 局限与改进；§7 结论。

---

## 3.1 执行循环：四步状态机

### 3.1.1 从"对话"到"状态转移"

普通大模型应用把一次请求视为一问一答；Agent 需要多步执行，本质是一个状态转移过程。设第 `t` 步的状态为 `S_t`、得到的观察为 `o_t`，则：

```text
S_{t+1} = f_θ(S_t, o_t)
```

其中 `θ` 是模型，但**状态 `S_t` 的持有、状态转移的触发、副作用的执行都不交给模型**，而是由 `AgentRuntime`（`agentos/runtime.py`）掌控。模型输出被显式视为不可信输入，只在四步循环的"决策"一步中出现。

### 3.1.2 固定四步（FIG-6）

![FIG-6 四步执行循环](../figures/fig6-loop.png)

`AgentRuntime._run_loop()` 每一轮严格走完四步：

1. **Build Context**：`Memory.build_context(state)` 组装上下文——系统提示、工作记忆、会话历史与长期记忆检索结果，按 token 预算裁剪，保证 `messages[0]` 为系统提示、末条为最新观察。
2. **LLM Decide**：`LLMClient.chat(context.messages, tools=schemas)`，schema 由 `CapabilityRegistry.openai_schemas()` 从工具参数模型直接导出（单一来源）。返回 `finish_reason ∈ {stop, tool_calls, error}`；网络异常被归一为 `ERROR`，**不在循环中抛异常**。
3. **Tool Execute**：有工具调用时交给 `ToolRuntime.execute(tool_calls, state)`，依次完成参数校验、权限判定、执行与结果标准化（详见 §3.4）。一次响应中的多个 `tool_calls` **按序执行**，遇到 `pending`（等待人工确认）立即短路后续调用，避免扩大风险面。
4. **Update State**：写入 `messages`、`last_observation`、`status`、`usage`（token 累加）等字段，随后 `save(state)` + `checkpoint(step)`，并发布 `state.changed` 事件。

模型调用与工具执行均以 `asyncio.wait_for` 绑定**剩余超时时间**，任一步超时即整体进入超时终态。

### 3.1.3 四种终止条件与挂起

每轮循环开始即检查前置终止条件，循环结束处检查后置条件，任一命中即写终态并返回 `TaskResult`：

| 终止 | 判定 | 终态 | `error` |
|---|---|---|---|
| **Goal Done** | 模型返回无工具调用的最终答案 | `DONE` | `None` |
| **Max Steps** | `state.step >= max_steps`（默认 20） | `FAILED` | `max_steps` |
| **Timeout** | 距 `started_at` 超过 `timeout_sec`（默认 300s） | `TIMEOUT` | `timeout` |
| **Error** | 模型 `finish_reason=ERROR`、工具链路异常或未捕获异常 | `FAILED` | `model_error` / 异常类型与信息 |

此外，工具调用返回 `pending`（权限为 CONFIRM）时，状态置 `WAITING_CONFIRM` 并返回，**不属于失败**；人工 approve / reject 后由 `resume()` 续跑（见 §3.2 与 §3.3）。因此执行状态全集合为 `PENDING / RUNNING / WAITING_CONFIRM / DONE / FAILED / TIMEOUT`。

### 3.1.4 并发与一致性

- **单任务串行**：`_lock_for(task_id)` 为每个任务维护 `asyncio.Lock`，同一任务不会被并发执行两遍（Web 端重复点击 confirm、重跑 resume 均被串行化）。
- **快照与状态同源**：`save` 与 `checkpoint` 在同一轮 `_save_step` 内顺序执行，状态 JSON 与增量快照来自同一份 `AgentState`，不会出现"状态是第 3 步、快照是第 4 步"的错位。
- **失败可追溯**：任何异常都会发布 `runtime.error` 事件并记录异常类型，`TaskResult.error` 携带原因，便于面板与实验统计。

### 3.1.5 测试证据

- `tests/test_runtime_loop.py`（5 项）：正常完成、工具调用循环、步数上限、超时、模型错误归一。
- `tests/e2e/test_breakpoint.py`（4 项）：中断恢复后产物一致、Confirm approve 幂等、reject 终态、`approved_args` 覆盖。
- 全量基线：`pytest -q` = **124 passed**。

---

## 3.2 状态存储与断点续跑

### 3.2.1 为什么状态必须离开进程

若把 Agent 上下文留在进程内存里，崩溃、超时、人工确认挂起、机器重启都会让中间结果全部丢失，恢复只能整体重跑——对"写文件 / 发邮件"这类有副作用的任务，重跑意味着**重复副作用**。Mini AgentOS 因此把状态抽象为可序列化的 `AgentState`，由 `StateStore`（`agentos/store.py`）统一托管到 SQLite。

`AgentState` 关键字段：`task_id`、`step`、`goal`、`messages`、`last_observation`、`status`、`vars`（含 `pending_confirm`、`confirm_decision`、`started_at`）、`usage`、`answer`、`error`、`agent_profile`。

### 3.2.2 SQLite（WAL）持久化与并发访问

- **单连接 + 双锁**：所有 SQLite 访问经一个线程锁（`threading.RLock`）串行化，写操作另经 `asyncio.Lock` 排队，读写通过 `asyncio.to_thread` 卸载到线程池，**不阻塞事件循环**；这使 CLI、Web、守护进程可共享同一份库并发读取。
- **WAL 模式**：`PRAGMA journal_mode=WAL` 允许读写并发，`synchronous=NORMAL` 兼顾性能与 Durability。
- **原子读-改-写**：共享 KV 的 `kv_update` 用 `BEGIN IMMEDIATE`（写前取预留锁）实现原子更新，供 IPC 的 `SharedState` 使用（见 §3.7）。
- **Schema**：核心 7 张表——`tasks / states / snapshots / messages / kv / memory / audit_log`，事件表由 `EventBus` 挂载时创建。

### 3.2.3 增量快照：基线全量 + 每步 Diff

`checkpoint(task_id, step)` 不重复存全量，而是：

1. 取当前状态并**拍平**为 `{路径: 值}` 视图（`flat_view`）；
2. 与 **`step-1` 及更早** 的最近快照回放结果做差集（`compute_diff`），得到 `{set, unset, changed}`；
3. 将 diff 写入 `snapshots(task_id, step, diff_json)`。

`restore(task_id, step)` 的恢复过程：

1. 以最小步快照的 `set` 作为**基线**（该快照相对空状态即全量）；
2. 按步顺序回放后续快照的增量（`replay`），得到 `<= step` 的状态；
3. `unflatten` 还原为 `AgentState` 并发布 `snapshot.restored` 事件。

这里有一个易错点被显式处理：同一 `step` 可能被**再次 checkpoint**（如 Confirm reject 分支不推进 step 直接落终态），因此计算 diff 时基线只取 `<= step-1` 的快照，避免残缺增量覆盖基线导致回放字段缺失。该边界由契约测试固定。

**收益**：长任务的状态体积随步数近似线性增长（对话历史必然增长），而快照只存变化部分，空间与写放大显著低于"每步全量"；同时回放成本可控（每步一次 diff 合并）。

### 3.2.4 两条恢复路径

**(1) 崩溃 / 中断后断点续跑**

`AgentRuntime.run(task)` 启动时先 `restore(task_id)`：若能恢复出状态，则 `restored=True`，直接沿用该状态的 `step` 继续循环，并发布 `task.started(restored=true, from_step=k)`；若状态已是终态则直接返回，若为 `WAITING_CONFIRM` 则原样返回等待人工。已被快照覆盖的步骤（含其工具副作用）**不会重复执行**。

**(2) 人工确认的跨进程挂起**

权限判定为 CONFIRM 时，`ToolRuntime` 把 `pending_confirm = {call_id, tool, args, step, permission, created_at}` 写入 `state.vars` 并置 `WAITING_CONFIRM`，状态落库后 Runtime 直接返回（工具**尚未执行**）。人工入口（CLI `confirm` 或 Web `POST /api/tasks/{id}/confirm`）调用 `AgentRuntime.resume()`：

- `approve`：以 `approved=True`（可带 `approved_args` 覆盖参数）重放该调用且**仅执行一次**，清空 `pending_confirm`、记 `confirm_decision="approve"`，然后从下一步继续循环；重复批准因任务已终态而直接返回，保证幂等。
- `reject`：置 `confirm_decision="reject"`、`status=FAILED`、`error=confirm_rejected`，工具不执行、副作用为 0，并写一条 `reject` 审计。

两条路径共用同一套快照与状态，因此无论进程是否重启，挂起与恢复都成立。

### 3.2.5 启动自恢复

`StateStore.recoverable_tasks()` 返回 `{"running": [...], "waiting_confirm": [...]}`，守护进程（`run-daemon`）启动时据此扫描并续跑中断任务，实现"机器重启后任务队列与执行进度都不丢"。

### 3.2.6 实测结果（FIG-4）

![FIG-4 断点续跑恢复正确率对比](../figures/fig4-recovery.png)

对照实验在 Reader 完成第 1 步落盘后**强制中断进程**，关闭数据库并在全新 `AgentRuntime` 中恢复：

- Mini AgentOS：Mock **20/20**、arXiv **5/5** 均从 `from_step=1` 精确恢复，最终状态、摘要与日报文件与不中断运行**字节级一致**，恢复正确率 **100%**；
- Direct baseline：无快照机制，中断即不可恢复，记为 **N/A（等效 0%）**。

### 3.2.7 边界与已知限制

- 快照粒度为"步"，单步内（如一次 execute 内多个 tool_call）不提供更细的回滚点；极端情况下单步工具副作用可能部分完成，需工具自身保证幂等（`append(unique_key=...)` 即为此设计）。
- 当前为单机 SQLite，未做跨机复制；`states` 表存最新全量、`snapshots` 存增量，长期运行需要快照清理策略（当前 `reset_task` 可在演示中清理）。
- 恢复依赖 `AgentState` 的序列化兼容，字段变更需保持向后兼容或提供迁移。

---

## 7 结论

### 7.1 工作总结

本项目从零实现了一个面向 AI Agent 的迷你操作系统内核 Mini AgentOS，把传统 OS 的核心概念系统性映射到 Agent 运行管理：

| OS 概念 | 本项目对应 |
|---|---|
| 进程执行 | `AgentRuntime`：四步状态机、四种终止、断点续跑 |
| CPU 调度 | `Scheduler`：Timer / Event / Dependency 三类触发、持久化队列、并发上限与角色路由 |
| 内存管理 | `Memory`：Working / Session / Persistent 三层 + 4 种可插拔后端 |
| 文件系统 / 交换区 | `StateStore`：SQLite（WAL）、增量快照、KV、审计 |
| 系统调用 | `CapabilityRegistry` + `ToolRuntime`：注册、schema 导出、四步调用链路 |
| 访问控制 | `PermissionEngine`：行为级三态 + 路径/域名白名单 + 审计 |
| 进程间通信 | `MessageBus` + `SharedState`：发布订阅、背压、原子共享状态 |
| 设备驱动 | `ModelConfig` / `LLMClient`：OpenAI-compatible 接入、重试与错误归一 |
| 日志 / 审计 | `EventBus`：统一事件信封、有界队列、JSONL / SQLite 持久化 |

### 7.2 主要结论

1. **内核能力覆盖完整且有测试背书**：9 大模块全部落地，`pytest -q` = **124 passed**，CI 双平台 × 双 Python 版本通过；端到端覆盖断点续跑一致性、Confirm 幂等与论文流水线全链路。
2. **可靠性是可量化的**：在 Mock 20 样本与真实 arXiv 5 样本上，断点续跑恢复正确率均为 **100%**，产物与不中断运行字节级一致；无状态基线完全不具备恢复能力（N/A）。
3. **安全性不牺牲可用性**：每次工具调用都经过 Schema 校验、三态权限判定与审计，但任务成功率与工具成功率仍为 100%——安全机制的代价是**平均 2.67 步、74.67 tokens/任务**的线性可控开销。
4. **真实性可复现**：真实 OpenAI-compatible 端点 `llm-check` 三项 PASS；真实 arXiv 数据抓取 + 缓存 + 断网降级；真实端到端任务（6 步、40,385 tokens）产出当日 cs.CR 简报，审计显示权限在真实模型下依然生效。演示默认离线确定性，一条环境变量即可切到真实。
5. **工程可交付**：`requirements.lock` 全 pin、`run-demo` exit 0、证据与文档齐备（设计文档、Runbook、操作卡、证据归档、实验 CSV 与图）。

### 7.3 局限与改进方向（摘要）

局限集中在"迷你"二字：单机单进程（→ 分布式队列与故障转移）、消息总线未接入演示主链路（→ 事件驱动双通道）、静态权限策略（→ RBAC 与热加载）、启发式 token 估算（→ 官方 tokenizer）、快照缺少清理策略。所有相关接口（触发器、记忆后端、权限引擎、IPC 原语）均已抽象冻结，改进可在不破坏既有测试的前提下增量落地。

### 7.4 结语

操作系统之所以长盛不衰，是因为它把"让程序稳定、安全、持续地运行"这件事做成了可复用的基础设施。Mini AgentOS 是一次小型但完整的实践：它证明了**给 Agent 加一层 OS 式内核，不是锦上添花，而是让 Agent 从"演示好用"走向"生产可用"的必要一步**。
