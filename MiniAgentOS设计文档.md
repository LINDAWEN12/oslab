# Mini AgentOS 系统设计文档

> 项目：Mini AgentOS —— 面向 AI Agent 的迷你操作系统内核
> 课程：AgentOS / AIOS 大作业
> 团队规模：4 人
> 文档版本：v2.0

---

## 小队成员

| 姓名 | 学号 |
|---|---|
| 林天问 | 241250034 |
| 郭启涵 | 241250041 |
| 戴安信 | 241250050 |
| 陈陆源 | 241250070 |

---

## 1. 系统概述与交付形态

### 1.1 设计目标

本系统实现一个 Mini AgentOS 内核，将传统操作系统的执行管理、状态存储、任务调度、记忆机制、交互接口、权限控制与进程间通信等核心概念，映射到 AI Agent 的运行管理之上，使多个 Agent 能够在统一调度、持久状态与安全约束下稳定、持续地完成复杂任务。

### 1.2 交付形态

系统采用"内核库 + 命令行接口 + 可复现演示应用 + 只读可视化面板"的形态：

- **内核库**：以 Python 包形式提供全部内核能力，可被上层应用调用；
- **命令行接口**：负责启动守护进程、提交任务、查看状态与恢复执行；
- **演示应用**：论文跟踪场景，端到端串联全部模块；
- **只读可视化面板**：订阅内核事件流，展示四类信息——任务队列与调度状态、单一 Agent 的执行轨迹、工具调用与权限决策记录、快照列表与恢复入口。

---

## 2. 总体架构

### 2.1 分层架构

```
┌───────────────────────────────────────────────────────────────┐
│  交互层  CLI / 只读可视化面板                                    │
├───────────────────────────────────────────────────────────────┤
│  应用层  论文跟踪应用（Collector / Reader / Writer）             │
├───────────────────────────────────────────────────────────────┤
│  内核层                                                        │
│  ┌────────────┐  ┌────────────┐  ┌────────────┐  ┌──────────┐ │
│  │ Scheduler  │→ │ Agent      │→ │ Tool       │→ │ Permission│ │
│  │ 任务调度    │  │ Runtime    │  │ Runtime    │  │ 权限引擎  │ │
│  └────────────┘  └────────────┘  └────────────┘  └──────────┘ │
│        │               │ │              │                      │
│        │          ┌────┴─┴─────┐  ┌─────┴──────┐               │
│        │          │ Memory     │  │ Message Bus│               │
│        │          │ 三层记忆    │  │ SharedState│               │
│        │          └────────────┘  └────────────┘               │
│        └────────────────┬──────────────────────┘              │
│                   ┌─────┴──────┐                               │
│                   │ State Store │（SQLite + 快照 + WAL）        │
│                   └────────────┘                               │
├───────────────────────────────────────────────────────────────┤
│  基础层  ModelConfig（OpenAI 兼容接口）｜Capability Registry     │
└───────────────────────────────────────────────────────────────┘
```

### 2.2 操作系统概念映射

| 传统操作系统 | 本系统 | 机制 |
|---|---|---|
| 进程 / 线程 | Agent Runtime | 执行循环，每任务对应一个运行实例状态机 |
| CPU 调度器 | Scheduler | 定时/事件/依赖三类触发 + 任务队列 + 依赖图拓扑排序 |
| 上下文切换 / 进程恢复 | 断点续跑 | 状态快照的保存与恢复 |
| 地址空间 / 内存 | State Store | 状态持久化 + 增量快照 + WAL |
| 虚拟内存 / 文件系统 | Memory | 三层记忆 + 检索注入 |
| 系统调用 | Tool 调用 → Tool Runtime | 参数校验 → 权限检查 → 执行 → 结果标准化 |
| 访问控制 | Permission 引擎 | 允许 / 确认 / 拒绝三态行为控制 |
| 进程间通信 | Message Bus + Shared State | 语义消息总线 + 共享任务状态 |
| 设备驱动 / 系统配置 | ModelConfig + Capability Registry | 统一模型接口 + 工具注册即生成调用描述 |

### 2.3 任务执行时序

```
Scheduler 触发任务
      │  入队任务队列
      ▼
分配 Agent Runtime（并发运行实例）
      │
      ├─► 构建上下文：从 Memory 取工作/会话/长期记忆 → 组装提示词
      ├─► 模型决策：经 ModelConfig 调用模型，返回工具调用或最终答案
      ├─► 工具执行：Tool Runtime → 参数校验 → 权限检查 → 执行 → 结果标准化
      ├─► 更新状态：State Store 写入新状态并生成增量快照
      └─► 终止判断：目标完成 / 超出最大步数 / 超时 / 错误
      │
      ▼（多 Agent 协作）
Message Bus：在 Collector → Reader → Writer 之间传递语义对象
Shared State：多个 Agent 读写同一任务状态
      │
      ▼
结果写回 State Store，Scheduler 依据依赖关系激活下游任务
```

---

## 3. 模块设计

所有跨模块数据结构集中定义于 `agentos/types.py`。

### 3.1 模块划分

| 模块 | 职责 | 章节 |
|---|---|---|
| ModelConfig | 模型选择与调用封装 | §3.2 |
| Capability Registry | 工具注册与调用描述导出 | §3.3 |
| State Store | 状态持久化与快照 | §3.4 |
| Agent Runtime | 执行循环与终止控制 | §3.5 |
| Scheduler | 三类触发与任务分发 | §3.6 |
| Memory | 三层记忆与检索注入 | §3.7 |
| Tool Runtime | 工具调用中间件 | §3.8 |
| Permission Engine | 行为级权限控制 | §3.9 |
| IPC | 消息总线与共享状态 | §3.10 |

### 3.2 模型配置模块 ModelConfig

**职责**：统一封装模型调用，支持动态切换模型；切换时仅修改配置，不涉及调用方改动。

```python
# agentos/model_config.py
from dataclasses import dataclass

@dataclass
class ModelConfig:
    base_url: str          # OpenAI 兼容端点
    api_key: str
    model_name: str        # 如 deepseek-chat / deepseek-reasoner
    temperature: float = 0.2
    max_tokens: int | None = None

class LLMClient(Protocol):
    async def chat(self,
                   messages: list[dict],
                   tools: list[dict] | None,
                   ) -> "LLMResponse": ...
```

**接口定义**：

- 输入：`messages`（由 Agent Runtime 构建上下文后组装）与 `tools`（由 Tool Runtime 导出的调用描述）；
- 输出 `LLMResponse`：`content`、`tool_calls`、`usage`、`finish_reason`；
- 模型切换：仅替换 `ModelConfig` 实例，`LLMClient` 实现不变。

### 3.3 能力接入模块 Capability Registry

**职责**：提供标准化工具接入接口，使 Agent 能够连接外部工具与数据源。

```python
class Tool(Protocol):
    name: str
    description: str
    args_model: type[BaseModel]                 # pydantic 模型
    permission: PermissionLevel                 # 关联权限等级
    async def __call__(self, **kwargs) -> ToolResult: ...

class CapabilityRegistry:
    def register(self, tool: Tool) -> None: ...
    def get(self, name: str) -> Tool | None: ...
    def openai_schemas(self) -> list[dict]: ...  # 由 args_model 导出调用描述
```

**设计要点**：校验所用 pydantic 模型与模型侧看到的调用描述由同一来源导出，保证二者一致；工具注册后自动生成调用描述与文档。

### 3.4 状态存储模块 State Store

**职责**：定义状态结构与状态转移，负责持久化与快照，支持断点续跑。

```python
@dataclass
class AgentState:              # St
    task_id: str
    step: int
    goal: str
    messages: list[dict]       # 工作记忆快照引用
    last_observation: Observation
    status: Literal["running","waiting_confirm","done","failed","timeout"]
    vars: dict                 # 任务级变量
    created_at: float
    updated_at: float

# 状态转移：St+1 = f(St, o_t)，由 Runtime 依据决策、动作与观察计算
def transition(state: AgentState, action: Action, obs: Observation) -> AgentState: ...

class StateStore:
    async def save(self, state: AgentState) -> None: ...
    async def checkpoint(self, task_id: str, step: int) -> None: ...
    async def restore(self, task_id: str, step: int | None = None) -> AgentState: ...
    async def history(self, task_id: str) -> list[dict]: ...
```

**断点续跑机制**：

- 每次状态更新写入一条增量快照，记录步次与状态差异；
- SQLite 启用 WAL 模式，降低写锁与全量写入开销；
- 恢复流程：保存步次 k 的快照后进程终止，重启时按任务与步次恢复状态，Agent Runtime 自第 k+1 步继续执行。

### 3.5 任务运行模块 Agent Runtime

**职责**：实现 Agent 执行循环与终止控制。

```python
class AgentRuntime:
    def __init__(self, model: LLMClient, registry: CapabilityRegistry,
                 tools: ToolRuntime, memory: Memory, store: StateStore): ...

    async def run(self, task: Task) -> TaskResult:
        state = await self.store.restore(task.id) or init_state(task)
        while True:
            ctx   = await self.memory.build_context(state)             # 1 构建上下文
            resp  = await self.model.chat(ctx.messages, tools=...)     # 2 模型决策
            if resp.tool_calls:
                obs = await self.tools.execute(resp.tool_calls, state) # 3 工具执行
            else:
                obs = FinalAnswer(resp.content)
            state = transition(state, action, obs)                     # 4 更新状态
            await self.store.save(state)
            await self.store.checkpoint(state.task_id, state.step)
            if done(state, resp, deadline):                            # 终止判断
                return result_of(state)
```

**终止条件**：目标完成、超出最大步数、超时、不可恢复错误。

**断点续跑**：循环入口先尝试恢复既有状态，存在快照时自中断点继续执行。

### 3.6 任务调度模块 Scheduler

**职责**：实现三类触发、任务队列与并发分发。

```python
class Trigger(Protocol):
    async def wait(self) -> str: ...     # 返回触发产生的任务标识

class TimerTrigger(Trigger): ...         # 定时触发（Cron 表达式）
class EventTrigger(Trigger): ...         # 事件触发
class DependencyTrigger(Trigger): ...    # 依赖触发（依赖图）

class Scheduler:
    def submit(self, task: Task) -> None: ...
    async def dispatch(self, runtimes: list[AgentRuntime]) -> None: ...
```

**调度机制**：

- 依赖触发采用拓扑排序，仅当上游任务完成时激活下游任务，不使用轮询；
- 并发度由信号量控制；
- 队列中的任务分发给多个 Agent Runtime 并发执行。

### 3.7 记忆机制模块 Memory

**职责**：实现三层记忆结构与检索注入。

```python
class Memory:
    working: deque[dict]        # 短期：最近若干轮
    session: SessionStore       # 中期：当前任务完整历史
    persistent: VectorStore     # 长期：跨会话知识

    async def build_context(self, state: AgentState) -> Context:
        wm = self.working.snapshot()
        hits = await self.persistent.retrieve(state.goal, top_k=5)      # 检索
        return Context(messages=self.compose(wm, state.session, hits))  # 注入
    async def remember(self, item: MemoryItem) -> None: ...
```

**分层策略**：

| 层次 | 存储 | 生命周期 | 注入方式 |
|---|---|---|---|
| 工作记忆 | 内存队列 | 当前若干步 | 全量拼接 |
| 会话记忆 | SQLite（State Store） | 当前任务 | 摘要或最近若干条注入 |
| 长期记忆 | 向量库或全文索引 | 跨会话 | 检索前 k 条注入 |

### 3.8 交互接口模块 Tool Runtime

**职责**：实现工具调用中间件，包含四个步骤。

```python
class ToolRuntime:
    async def execute(self, calls: list[ToolCall], state: AgentState) -> list[Observation]:
        out = []
        for c in calls:
            tool = registry.get(c.name)
            try:
                args = tool.args_model.model_validate_json(c.arguments)  # 1 参数校验
            except ValidationError as e:
                out.append(Obs.error("invalid_args", e)); continue
            decision = await permission.check(tool, args, state)         # 2 权限检查
            if decision is DENY:
                out.append(Obs.denied()); continue
            if decision is CONFIRM:
                await store.set_status(state, "waiting_confirm")         # 挂起等待确认
                return out + [Obs.pending()]
            result = await tool(**args.model_dump())                     # 3 调用工具
            out.append(Observation.standardize(result))                  # 4 结果标准化
        return out
```

### 3.9 安全控制模块 Permission Engine

**职责**：对 Agent 的行为及其参数进行细粒度权限判定。

```python
class PermissionLevel(Enum):
    ALLOW = "allow"      # 直接放行
    CONFIRM = "confirm"  # 挂起等待人工确认
    DENY = "deny"        # 直接拒绝

async def check(tool, args, state) -> PermissionLevel: ...
```

**判定方式**：以"动作 + 参数"为判定对象，可依据路径、目标域名、数值阈值等规则决定权限等级。演示应用以工作目录白名单演示路径级约束。

### 3.10 协作通信模块 IPC

**职责**：提供语义消息总线与共享状态。

```python
class MessageBus:
    async def publish(self, topic: str, msg: AgentMessage) -> None: ...
    async def subscribe(self, topic: str) -> AsyncIterator[AgentMessage]: ...

class SharedState:                       # 底层复用 State Store
    async def get(self, key) -> Any: ...
    async def set(self, key, val) -> None: ...
    async def update(self, key, fn) -> None: ...
```

**交互对象**：消息总线承载语义对象，如 Collector Agent 将包含标题、链接与标识的论文列表发送给 Reader Agent；共享状态支持多个 Agent 读写同一任务状态。

---

## 4. 演示应用：论文跟踪

**场景**：定时触发每日拉取 arXiv 新论文，Collector 写入共享状态，依赖触发唤醒 Reader 筛选相关论文并生成摘要，Writer 汇总为每日简报写入报告目录。

**模块协作**：Scheduler（定时/依赖触发）→ Agent Runtime（三个运行实例）→ Tool Runtime（论文获取/文档读取/文件写入）→ Permission（文件写入限定工作目录）→ Memory（避免重复处理）→ Message Bus（Collector 至 Reader）→ Shared State（论文池）→ State Store（全程快照）。

**演示流程**：

1. 启动守护进程，观察定时触发与任务入队；
2. 查看某次执行的步次时间线；
3. 于 Reader 执行中终止进程，重启后自快照恢复并继续执行；
4. 触发越权文件写入与需确认操作，分别验证拒绝与挂起；
5. 输出每日简报文件。

---

## 5. 非功能设计

- **持续运行**：定时守护、断点续跑与崩溃自恢复，启动时扫描未完成任务并恢复；
- **稳定性**：协程并发与信号量限流，工具等待外部接口时释放事件循环，失败重试与退避，最大步数与超时兜底；
- **安全性**：三级权限控制、路径与域名白名单、工具调用决策审计日志；
- **可观测性**：结构化事件日志，只读可视化面板订阅事件流。

---

## 6. 团队分工与进度安排

### 6.1 分工

| 模块职责 | 承担人 |
|---|---|
| Agent Runtime、ModelConfig | 林天问 |
| Scheduler、IPC | 郭启涵 |
| Tool Runtime、Capability Registry、Permission | 戴安信 |
| State Store、Memory | 陈陆源 |
| 演示应用、可视化面板、文档、对照实验 | 四人共同 |

### 6.2 进度安排

| 周次 | 阶段 | 产出 |
|---|---|---|
| 12 | 选题与设计 | 系统设计文档、组队与选题登记 |
| 13-14 | 接口定义与骨架 | 接口文档、空实现骨架、模拟模型与模拟工具，跑通最小执行循环 |
| 14-15 | 模块实现 | 各模块以模拟依赖自测通过 |
| 15-16 | 联调与文档 | 接入真实模型与数据源，端到端运行，对照实验数据，完整项目文档 |
| 17-18 | 演示与答辩 | 最终演示与小组报告 |

### 6.3 推进方式

阶段一由全员共同确定模块间边界接口（Agent Runtime 与 Scheduler 的执行入口、Tool Runtime 与 Agent Runtime 的调用协议、State Store 的读写与快照接口、模型配置的统一调用签名），产出接口文档与空实现骨架；阶段二各模块以模拟依赖独立自测，保证并行开发时接口一致。

---

## 7. 评价指标与对照实验

| 指标 | 定义 | 对应模块 |
|---|---|---|
| 任务成功率 | 端到端任务完成比例 | 系统整体 |
| 工具调用成功率 | 合法且成功的调用占全部调用请求的比例 | Tool Runtime、Permission |
| 平均步数与 token 消耗 | 单任务平均步数、单次成功的平均 token 消耗 | Agent Runtime、Scheduler |
| 断点续跑恢复正确率 | 中断恢复后执行结果与不中断执行一致的比例 | State Store |

对照实验以无统一调度、无快照、无参数校验的基线实现为参照，在同一任务集上比较上述指标。由于二元成功率不反映效率与推理质量，实验同时报告工具调用成功率与步数、token 消耗。

---

## 8. 测试方案

- **断点续跑一致性**：执行中途终止，自快照恢复后继续执行，断言最终结果与不中断执行一致；
- **权限与校验**：构造非法参数与越权调用，断言分别返回校验失败、拒绝与需确认，且不产生副作用；
- **调度**：验证定时触发、依赖触发的拓扑正确性与并发度上限；
- **协作通信**：验证消息不丢失、不乱序，共享状态并发写入无竞态；
- **记忆**：验证检索命中并正确注入上下文，已处理对象不重复处理。

---

## 9. 风险与应对

| 风险 | 应对 |
|---|---|
| 模块数量多、周期紧 | 按核心程度排序实现：Agent Runtime、State Store、Tool Runtime、Permission、Scheduler 优先完成，Memory 与 IPC 随后，可视化面板最后 |
| 断点续跑正确性难以保证 | 优先编写一致性测试，快照粒度为每步，演示采用短任务 |
| 真实模型接口不稳定 | 先以模拟模型开发，接口异常时回放录制结果 |
| 长期记忆选型带来额外复杂度 | 初期采用全文索引，条件允许时引入向量检索 |
| 并行开发导致接口不一致 | 阶段一冻结接口，并以模拟依赖编写契约测试 |
