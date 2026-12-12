# Mini AgentOS 最终报告分章稿（交互 / 安全模块：§2、§3.3、§3.4）

> 说明：本稿供统稿负责人合入 `docs/10-最终报告.md`。模块与行为描述以 `main` 分支当前实现为准
> （`python -m pytest -q` → **124 passed**）；配图为 `docs/figures/fig5-arch.png`、`fig6-loop.png`、`fig7-permission.png`。

---

## 2 系统架构与模块映射

### 2.1 设计出发点

大模型让 Agent 具备了规划与调用工具的能力，但“谁来执行、状态存在哪里、它能做什么、什么时候运行”并不由模型决定。Mini AgentOS 的出发点是：**把 Agent 运行所需的基础设施抽象成一层操作系统式内核**，用一组边界清晰、可单独测试的模块，回答传统 OS 早已回答过的问题。

设计遵循三条原则：

1. **职责分离**：模型只负责“决定下一步做什么”，工具执行、权限判定、状态持久化、调度分别由独立模块负责；模型输出被视为**不可信输入**。
2. **契约优先**：跨模块数据只通过 `agentos/types.py` 的公共类型传递（`ToolCall`、`Observation`、`TaskResult`、`AgentState` 等），接口在 `docs/01-API-Contract.md` 冻结。
3. **可恢复、可观测**：状态每步落盘，事件与审计独立记录；崩溃后可恢复，事后可追溯。

### 2.2 分层架构（FIG-5）

![FIG-5 分层架构](../figures/fig5-arch.png)

系统自上而下分为四层：

| 层 | 组成 | 职责 |
|---|---|---|
| **交互层** | CLI、Web UI、只读面板、守护进程 | 提交任务、查看状态与轨迹、人工确认；不直接操作工具 |
| **应用层** | Collector / Reader / Writer、`SharedState` | 论文跟踪业务：抓取 → 筛选摘要 → 生成日报；通过共享状态传递语义对象 |
| **内核层** | Runtime、Scheduler、IPC、Registry、ToolRuntime、Permission、StateStore、Memory、ModelConfig + 横切 EventBus | Agent 运行管理：执行循环、调度、工具、权限、状态、记忆、模型接入 |
| **基础层** | SQLite（WAL）、`workspace/` 文件系统、LLM API / arXiv | 持久化、产物落盘、外部能力（支持离线 mock 降级） |

分层的直接收益是**可替换性**：Web UI 与 CLI 复用同一个 `build_system()`，看到的是同一份 SQLite 数据；换成真实模型只需要改 `ModelConfig`，Runtime 与工具层不感知；记忆后端可在 `fulltext / memory / vector / fts` 之间一行配置切换。

### 2.3 九大模块与 OS 概念映射

| OS 概念 | 本系统模块 | 主要文件 | 职责 |
|---|---|---|---|
| 进程 / 线程执行 | `AgentRuntime` | `agentos/runtime.py` | 四步循环、终止判定、断点续跑、`resume` |
| CPU 调度 | `Scheduler` | `agentos/scheduler.py` | Timer / Event / Dependency 触发、队列、并发上限、角色路由 |
| 内存管理 | `Memory` | `agentos/memory.py` | Working / Session / Persistent 三层记忆、检索注入、去重 |
| 文件系统 / 交换区 | `StateStore` | `agentos/store.py`、`agentos/storage/` | SQLite 状态、增量快照、KV、审计、任务队列 |
| 系统调用 | `CapabilityRegistry` + `ToolRuntime` | `agentos/capability.py`、`agentos/tool_runtime.py` | 工具注册、schema 导出、四步调用链路 |
| 访问控制 | `PermissionEngine` | `agentos/permission.py` | 行为级三态判定、路径 / 域名白名单、审计 |
| 进程间通信 | `MessageBus` + `SharedState` | `agentos/ipc.py` | 话题发布订阅、有界队列、原子共享状态 |
| 设备驱动 | `ModelConfig` / `LLMClient` | `agentos/model_config.py` | OpenAI-compatible 模型接入、重试与错误归一 |
| 日志 / 审计 | `EventBus` | `agentos/events.py` | 统一事件信封、有界队列、JSONL / SQLite 持久化 |

`EventBus` 不在九大模块的编号内，但横切全部模块：每个关键动作都会发布结构化事件，面板与 Web UI 只订阅事件流，不反向侵入内核。

### 2.4 单步执行与状态转移（FIG-6）

![FIG-6 四步循环](../figures/fig6-loop.png)

Runtime 的核心是一个显式状态机。设第 `t` 步状态为 `S_t`，观察为 `o_t`，则：

```text
S_{t+1} = f_θ(S_t, o_t)
```

工程落地为固定四步：

1. **Build Context**：`Memory.build_context()` 组合系统提示、工作记忆、会话历史与长期记忆检索结果，按 token 预算裁剪；
2. **LLM Decide**：`LLMClient.chat()` 返回 `stop / tool_calls / error`，网络异常被归一为 `finish_reason=ERROR`，不向循环抛异常；
3. **Tool Execute**：有工具调用时交给 `ToolRuntime`，依次完成参数校验、权限判定、执行与结果标准化；
4. **Update State**：写入 `messages`、`last_observation`、`status`、`usage` 等字段，随后 `save(state)` + `checkpoint(step)`。

每次 `checkpoint` 保存“基线全量 + 每步增量 diff”。恢复时 `restore(task_id)` 回放得到目标 `S_k`，Runtime 从 `k+1` 步继续，并发布 `task.started(restored=true, from_step=k)`。

终止条件有四种，任一命中即写终态并返回：`Goal Done → DONE`、`Max Steps → FAILED(max_steps)`、`Timeout → TIMEOUT`、`Error → FAILED`。此外，`CONFIRM` 挂起返回 `WAITING_CONFIRM`，不视为失败。

### 2.5 控制流、数据流与持久化

- **控制流**：交互层 → Scheduler 入队 → Runtime 循环 → ToolRuntime → 权限 / 工具；依赖触发在任务完成时回调唤醒下游，不轮询。
- **数据流**：应用层 Agent 之间通过 `SharedState` 传递论文列表与草稿（`papers` / `draft` 键）；内核事件通过 `EventBus` 同时写入 SQLite `events` 表与可选的 JSONL。
- **持久化**：核心 schema 共 7 张表（`tasks / states / snapshots / messages / kv / memory / audit_log`），事件表由 `EventBus` 在挂载时创建；SQLite 开启 WAL，`StateStore` 对同一连接的并发访问做线程锁串行化。
- **安全边界**：Web UI 与面板只读；唯一的写操作是人工确认（approve / reject）。工具调用一律经过 ToolRuntime 与 PermissionEngine，应用层无法绕过。

---

## 3.3 权限三态：行为级访问控制

### 3.3.1 为什么不是“文件权限”

传统 OS 用读 / 写 / 执行位描述“谁能对哪个文件做什么”。Agent 的权限问题更接近**行为**：同样是写文件，写工作目录内的日报与写系统配置文件风险完全不同；同样是网络访问，查 arXiv 与访问任意域名也不可同日而语；而“发邮件”“删除数据”这类动作，单靠文件位根本无法表达。

因此 `PermissionEngine` 的判定对象是 **（工具 + 参数 + 任务状态）**，输出三态：

| 决策 | 语义 | 典型动作 |
|---|---|---|
| `ALLOW` | 直接放行 | 读取工作目录内文件、抓取白名单域名 |
| `CONFIRM` | 挂起，等待人工批准 | `send_email` 等敏感副作用 |
| `DENY` | 直接拒绝，终止该 call | `delete_data`、越权路径、非白名单域名 |

### 3.3.2 判定流水线

判定顺序固定，优先级从高到低（`agentos/permission.py`）：

| 顺序 | 规则 | 命中结果 | reason |
|---|---|---|---|
| 1 | 工具名在 `deny_actions` | DENY | `deny_action` |
| 2 | 工具名在 `confirm_actions` | CONFIRM | `confirm_action` |
| 3 | 文件类工具的实际路径不在 `workspace_allowlist` | DENY | `path_outside_workspace` |
| 4 | 网络类工具域名不在 `domain_allowlist` | DENY | `domain_not_allowed` |
| 5 | 工具自身 `permission` 声明为 CONFIRM / DENY | 对应等级 | `tool_declared_*` |
| 6 | 其余 | ALLOW | `allowed` |

“先禁止、再确认、后白名单”的顺序保证：即使某个工具声明了 ALLOW，只要名称出现在 `deny_actions` 中也会被拒绝；策略文件的优先级高于工具自述。

### 3.3.3 路径与域名边界的工程处理

1. **按实际落盘路径判定**：`write_brief` 的真实目标是 `report_dir / f"{date}.md"`。如果只校验 `report_dir`，模型可以通过 `date="../../evil"` 穿越出去。实现上由 `_path_target()` 拼出最终路径再交给 `is_within()`；同时 `WriteBriefArgs.date` 用 `^\d{4}-\d{2}-\d{2}$` 约束格式，形成**参数层 + 权限层双重保护**。
2. **归一化后再比较**：`is_within()` 对候选路径与白名单都调用 `Path.resolve()`，符号链接 / `..` 会被解析到真实位置；工作目录外的路径无法通过前缀伪造。
3. **空白名单语义**：显式传入的空列表表示“全部拒绝”，不会回退到默认的 `./workspace`；只有 `None` 才使用默认策略。
4. **域名匹配**：允许精确域名与真子域（`sub.export.arxiv.org`），拒绝后缀伪装（`evilarxiv.org` 不以 `.arxiv.org` 结尾，因此不通过）。

### 3.3.4 CONFIRM 挂起、恢复与幂等

`CONFIRM` 不是“问一下模型”，而是真正的**跨进程挂起**：

1. `ToolRuntime` 写入 `state.vars["pending_confirm"] = {call_id, tool, args, step, permission, created_at}`，并把任务状态置为 `WAITING_CONFIRM`；
2. Runtime 立即落库并返回 `TaskResult(status=WAITING_CONFIRM)`，工具**尚未执行**；
3. 人工确认入口（CLI `confirm` 或 Web `POST /api/tasks/{id}/confirm`）调用 `AgentRuntime.resume()`：
   - `approve`：重放挂起调用（可用 `approved_args` 覆盖参数），执行后清空 `pending_confirm`，从下一步继续循环；同一调用**只执行一次**，重复批准直接返回终态；
   - `reject`：写入 `confirm_decision="reject"`，任务转 `FAILED(confirm_rejected)`，工具不执行，副作用为 0。

挂起状态随 `states` / `snapshots` 落库，进程重启后仍可确认；approve / reject 都写审计，便于回答“是谁在什么时候批准了什么”。

### 3.3.5 审计与可观测

每次 `check()` 都会：

- 向 `audit_log` 插入一行：`id, task_id, step, tool, args_json, decision, reason, ts`；
- 发布 `permission.decision` 事件，负载为 `{tool, decision, reason}`，供面板与 Web UI 订阅。

审计与事件是两条独立链路：审计表面向合规追溯与 SQL 查询，事件流面向实时可视化。两者共享同一个决策结果，不会出现“面板显示放行、审计记录拒绝”的不一致。

### 3.3.6 实测与测试证据

- **契约测试**：`tests/contract/test_permission.py` 共 **18** 项，覆盖三态、判定优先级、路径越权、路径穿越、域名子域与伪装、工具声明、空白名单、审计落库与事件发布。
- **端到端**：`tests/e2e/test_breakpoint.py` 覆盖 approve 幂等、reject 终态与 `approved_args` 覆盖；`tests/contract/test_web_api.py` 覆盖 Web 端 approve / reject、404 / 409 / 422。
- **录屏证据**（操作卡 REC-3/4/5）：白名单内 `ALLOW`、越权写与删除 `DENY` 且文件 / 副作用为 0；`send_email` 挂起后批准 `done`、重复批准仍 `done`；拒绝 `FAILED(confirm_rejected)`；四类非法参数在权限之前返回 `invalid_args / unknown_tool`。
- 全量基线：`pytest -q` = **124 passed**。

### 3.3.7 边界与已知限制

- 权限策略是**静态配置**（`config.yaml`），尚未提供运行时动态策略或多租户隔离；
- 当前实现面向单机、单用户演示，`send_email` 为进程内演示实现，不接真实 SMTP；
- 白名单基于解析后的路径前缀，未做配额 / 频率限制；生产场景还需资源限额与更细粒度的审计留存策略。

---

## 3.4 工具调用中间件

### 3.4.1 四步固定链路

模型返回的 `tool_calls[].arguments` 是**未校验的原始 JSON 字符串**。`ToolRuntime.execute()` 把它转换成可信调用的过程固定为四步（契约级，不可跳过）：

| 步骤 | 实现 | 失败处理 |
|---|---|---|
| ① 查找工具 | `registry.get(name)` | 不存在 → `Observation(kind=error, error_code=unknown_tool)` |
| ② 参数校验 | `tool.args_model.model_validate_json(arguments)` | 失败 → `error_code=invalid_args`，**不产生副作用** |
| ③ 权限检查 | `permission.check(tool, args, state)` | DENY → `denied`；CONFIRM → `pending` 并挂起 |
| ④ 执行与标准化 | `await tool(**args.model_dump())` | 工具抛错 → `error_code=tool_error`；成功 → `Observation(kind=tool_result, payload=data)` |

顺序是安全性的前提：**先校验、再判权、最后执行**。参数不合法时不会进入权限判定，更不会触达工具；权限拒绝时工具也不会被调用。

### 3.4.2 参数校验与 schema 单一来源

工具通过 `args_model: type[BaseModel]` 声明参数。`CapabilityRegistry.openai_schemas()` 直接由同一个模型导出 OpenAI function schema，因此：

- 模型看到的参数定义与运行时校验使用的是**同一个 Pydantic 模型**，不存在两套 schema 漂移；
- 新增字段只改模型，schema 与校验同时生效；
- 校验错误信息（缺字段、类型错误、正则不匹配）由 Pydantic 统一给出，便于模型自我修正。

### 3.4.3 执行、结果标准化与错误码

工具统一返回 `ToolResult(ok, data, error)`，中间件把它映射为 `Observation`：

| 场景 | `Observation.kind` | `error_code` |
|---|---|---|
| 正常返回 | `tool_result` | `None` |
| 工具不存在 | `error` | `unknown_tool` |
| 参数非法 | `error` | `invalid_args` |
| 权限拒绝 | `denied` | `denied` |
| 等待人工确认 | `pending` | `waiting_confirm` |
| 工具内部异常 | `error` | `tool_error` |

同时发布 `tool.call`（校验前）与 `tool.result`（`ok / error_code`）事件，面板与实验统计都消费这两个事件。

### 3.4.4 顺序执行与 pending 短路

一次模型响应可能包含多个 `tool_calls`。中间件**按顺序**执行，并在遇到 `pending` 时立即停止后续 call：挂起意味着需要人工决策，继续执行其余调用可能扩大风险面。该语义由 `tests/contract/test_tool_runtime.py` 的“多 call 短路”用例固定。

### 3.4.5 与权限、Runtime、交互层的边界

- **权限**：ToolRuntime 只调用 `PermissionEngine.check`，不内嵌策略；策略变更不需要改中间件。
- **Runtime**：中间件只负责“一次 execute 返回一组 Observation”，不决定任务成败；终止与状态转移由 Runtime 负责。
- **交互层**：CLI / Web 的 approve 复用 `ToolRuntime.execute_one(..., approved=True)`，与正常执行走同一条链路，不会绕过校验与审计。

### 3.4.6 测试与实测证据

- `tests/contract/test_tool_runtime.py` 共 **13** 项：未知工具、非法参数无副作用、ALLOW 执行、DENY 短路、CONFIRM 挂起、按序执行、pending 短路、`approved` 单次执行、`write_brief` 穿越与正常落盘等。
- `tests/contract/test_web_api.py` **5** 项验证 Web 端 confirm 触发 resume、错误码与并发读安全。
- 录屏操作卡 REC-5 直接展示四类非法调用的 `invalid_args / unknown_tool` 与零副作用校验。
- 全量基线：`pytest -q` = **124 passed**。

---

## 与其它章节的衔接

- §2 的 FIG-5 与 PPT-3 共用；§3.3 / §3.4 的 FIG-7 与 PPT-9/10 共用。
- 本章不重复 §3.1（四步循环的 Runtime 视角）与 §3.2（快照细节），仅在架构层引用其结论。
- 实验与分析见 §4；演示步骤与操作卡见 `docs/demo/cards/REC-3 ~ REC-6`。
