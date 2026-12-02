# Mini AgentOS — API Contract（接口契约 v1.0）

> 目的：冻结跨模块接口，作为 4 人并行开发的唯一事实来源（Single Source of Truth）。
> 状态：**FROZEN v1.0**（冻结日期 2026-12-02）。任何变更须走"契约变更流程"（见 §10），变更需全员同意并同步契约测试。
> 对应设计文档：`MiniAgentOS设计文档.md` §3；对应 PPT：第 7、8、9、10、12、13、14 页。

---

## 0. 约定

- 语言：Python 3.11+；全异步（`async`/`await`），同步工具以 `asyncio.to_thread` 包装。
- 数据交换：模块间只通过 `agentos/types.py` 中定义的类型传递，**禁止传裸 dict**（持久化落库除外）。
- 校验：工具参数一律用 pydantic v2 `BaseModel`；模型侧 tool schema 由同一 `args_model` 导出（单一来源）。
- 时间：统一 `time.time()` 浮点秒；ID：`uuid4().hex`。
- 所有跨模块调用须是"可被 mock 替换"的（便于契约测试与并行开发）。

---

## 1. 类型定义（`agentos/types.py`）

```python
from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Literal, Protocol, AsyncIterator
from pydantic import BaseModel


# ---------- 枚举 ----------
class TaskStatus(str, Enum):
    PENDING         = "pending"
    RUNNING         = "running"
    WAITING_CONFIRM = "waiting_confirm"
    DONE            = "done"
    FAILED          = "failed"
    TIMEOUT         = "timeout"

class PermissionLevel(str, Enum):
    ALLOW   = "allow"
    CONFIRM = "confirm"
    DENY    = "deny"

class FinishReason(str, Enum):
    STOP     = "stop"
    TOOL     = "tool_calls"
    LENGTH   = "length"
    ERROR    = "error"


# ---------- 工具调用 & 观察 ----------
@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str          # 原始 JSON 字符串（未校验）

@dataclass
class Observation:
    kind: Literal["tool_result", "final_answer", "error", "denied", "pending"]
    payload: Any = None
    error_code: str | None = None    # e.g. "invalid_args", "denied", "tool_error"
    message: str | None = None

@dataclass
class ToolResult:
    ok: bool
    data: Any = None
    error: str | None = None


# ---------- 模型返回 ----------
@dataclass
class LLMResponse:
    content: str | None
    tool_calls: list[ToolCall]
    finish_reason: FinishReason
    usage: dict[str, int] = field(default_factory=dict)   # prompt/completion/total tokens


# ---------- 状态 ----------
@dataclass
class AgentState:
    task_id: str
    step: int
    goal: str
    messages: list[dict]          # 工作记忆快照（引用工作记忆内容）
    last_observation: Observation | None
    status: TaskStatus
    vars: dict[str, Any]
    created_at: float
    updated_at: float

@dataclass
class Task:
    id: str
    goal: str
    agent_profile: str            # Collector / Reader / Writer
    trigger: dict[str, Any] = field(default_factory=dict)
    depends_on: list[str] = field(default_factory=list)
    created_at: float = 0.0
    payload: dict[str, Any] = field(default_factory=dict)

@dataclass
class TaskResult:
    task_id: str
    status: TaskStatus
    answer: str | None
    steps: int
    usage: dict[str, int]         # 累计 token
    error: str | None = None


# ---------- 上下文 ----------
@dataclass
class Context:
    messages: list[dict]          # 已组装好、可直接喂给 LLM 的 messages
    token_estimate: int = 0
```

---

## 2. ModelConfig / LLMClient（`agentos/model_config.py`）

```python
@dataclass
class ModelConfig:
    base_url: str
    api_key: str
    model_name: str
    temperature: float = 0.2
    max_tokens: int | None = None

class LLMClient(Protocol):
    async def chat(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
    ) -> LLMResponse: ...
```

**契约约束**
- `chat` 必须**永不抛异常**给上层用于流程控制：网络/接口错误须转换为 `LLMResponse(finish_reason=ERROR)`。
- 重试与退避由实现内部处理（默认 2 次，指数退避），保留 `Retry-After` 语义。
- 返回的 `tool_calls[].arguments` 为**未校验的原始字符串**，校验由 Tool Runtime 完成（职责分离）。

---

## 3. CapabilityRegistry / Tool（`agentos/capability.py`）

```python
class Tool(Protocol):
    name: str
    description: str
    args_model: type[BaseModel]
    permission: PermissionLevel
    async def __call__(self, **kwargs) -> ToolResult: ...

class CapabilityRegistry:
    def register(self, tool: Tool) -> None: ...
    def get(self, name: str) -> Tool | None: ...
    def all(self) -> list[Tool]: ...
    def openai_schemas(self) -> list[dict]: ...   # 由各 tool.args_model 导出
```

**契约约束**
- `openai_schemas()` 必须**严格**由 `args_model.model_json_schema()` 生成，保证"模型看到的参数定义 == Tool Runtime 校验所用的模型"。
- 重复注册同名工具抛 `ValueError`。

---

## 4. StateStore（`agentos/store.py`）

```python
class StateStore:
    async def save(self, state: AgentState) -> None: ...
    async def load(self, task_id: str) -> AgentState | None: ...
    async def checkpoint(self, task_id: str, step: int) -> None: ...
    async def restore(self, task_id: str, step: int | None = None) -> AgentState | None: ...
    async def history(self, task_id: str) -> list[dict]: ...
    async def set_status(self, task_id: str, status: TaskStatus) -> None: ...

    # 任务维度（Scheduler 使用）
    async def enqueue(self, task: Task) -> None: ...
    async def pending_tasks(self) -> list[Task]: ...
    async def mark_done(self, task_id: str) -> None: ...

    # 共享状态（IPC 复用）
    async def kv_get(self, key: str) -> Any: ...
    async def kv_set(self, key: str, val: Any) -> None: ...
    async def kv_update(self, key: str, fn) -> Any: ...
```

**契约约束**
- `restore(task_id, None)` = 恢复**最近一次**快照；`restore(task_id, k)` = 恢复到第 k 步。
- 保证：**任意时刻 `save` 后 `restore` 得到的 `step` 单调不减**。
- 断点续跑语义：`restore` 回来 `step=k` 的状态，Agent Runtime 从 `k+1` 步继续。
- 持久化后端：SQLite（WAL）。schema 见 `docs/04-数据模型与持久化.md`。

---

## 5. Memory（`agentos/memory.py`）

```python
@dataclass
class MemoryItem:
    id: str
    text: str
    kind: Literal["working", "session", "persistent"]
    meta: dict[str, Any] = field(default_factory=dict)

class Memory:
    working: "deque[dict]"
    session: "SessionStore"
    persistent: "VectorStore | FullTextStore"

    async def build_context(self, state: AgentState) -> Context: ...
    async def remember(self, item: MemoryItem) -> None: ...
    async def retrieve(self, query: str, top_k: int = 5) -> list[MemoryItem]: ...
```

**契约约束**
- `build_context` 输出必须满足：`messages[0]` 为 system 提示，末条为当前最新观测；总 token 估算不超过配置上限（超限须裁剪工作记忆）。
- 三层注入策略：working 全量拼接；session 摘要或最近 N 条；persistent 检索 top_k。
- 检索与注入不得阻塞事件循环（向量/全文查询用线程或异步库）。

---

## 6. ToolRuntime / Permission（`agentos/tool_runtime.py`, `agentos/permission.py`）

```python
class ToolRuntime:
    async def execute(
        self,
        calls: list[ToolCall],
        state: AgentState,
    ) -> list[Observation]: ...

class PermissionEngine:
    async def check(self, tool: Tool, args: BaseModel, state: AgentState) -> PermissionLevel: ...
```

**执行链路（固定四步，契约级）**
1. `registry.get(name)` → 不存在则 `Observation(kind="error", error_code="unknown_tool")`。
2. `tool.args_model.model_validate_json(call.arguments)` → 失败则 `error_code="invalid_args"`，**不产生副作用**。
3. `permission.check(tool, args, state)`：
   - `DENY` → `Observation(kind="denied")`，终止该 call。
   - `CONFIRM` → `store.set_status(task_id, WAITING_CONFIRM)`，返回 `Observation(kind="pending")`，**Runtime 挂起**。
   - `ALLOW` → 下一步。
4. `await tool(**args.model_dump())` → `Observation(kind="tool_result", payload=std)`；工具抛错 → `error_code="tool_error"`。

**契约约束**
- 一次 execute 处理多个 call 时**按顺序**执行，遇 `pending` 立即短路返回（其余 call 不再执行）。
- 所有权限判定结果写入审计日志（见 `docs/05-事件与日志schema.md`）。

---

## 7. AgentRuntime（`agentos/runtime.py`）

```python
class AgentRuntime:
    def __init__(
        self,
        model: LLMClient,
        registry: CapabilityRegistry,
        tools: ToolRuntime,
        memory: Memory,
        store: StateStore,
        cfg: "RuntimeConfig",
    ): ...

    async def run(self, task: Task) -> TaskResult: ...
```

```python
@dataclass
class RuntimeConfig:
    max_steps: int = 20
    timeout_sec: float = 300.0
    agent_profile: str = "default"
```

**契约约束**
- `run` 入口先 `store.restore(task.id)`；存在则续跑，不存在则 `init_state`。
- 循环四步：`build_context → model.chat → tool_runtime.execute → transition + save + checkpoint`。
- 终止条件（任一命中即返回并写终态）：
  - `Goal Done`：模型返回无 tool_calls 的最终答案 → `DONE`。
  - `Max Steps`：`step >= max_steps` → `FAILED(reason=max_steps)`（建议单独 reason 字段）。
  - `TimeOut`：`now - start > timeout_sec` → `TIMEOUT`。
  - `Error`：不可恢复错误 → `FAILED`。
- 遇 `WAITING_CONFIRM`：`run` 正常返回（不视为失败），状态留库等待人工确认后由 Scheduler/CLI 重新唤醒。

**CONFIRM 挂起与恢复唤醒（v1.0 补充，消除歧义）**

- 持久化字段（`AgentState.vars` 中的保留键，均在 `store.save` 时随状态落库）：
  - `vars["pending_confirm"]`：`{"call_id", "tool", "args", "step", "permission", "created_at"}`，记录被挂起的那个工具调用；
  - `vars["confirm_decision"]`：`"approve" | "reject" | None`，由人工确认接口写入。
- 挂起流程：`tool_runtime.execute` 在 CONFIRM 分支写 `vars["pending_confirm"]`、`store.set_status(WAITING_CONFIRM)`，返回 `Observation(kind="pending")`；`Runtime` 立即落库并 `run` 返回 `TaskResult(status=WAITING_CONFIRM)`。
- 恢复入口（`AgentRuntime` 提供，CLI/Scheduler 共用）：
  ```python
  async def resume(self, task_id: str, *, decision: str | None = None,
                   approved_args: dict | None = None) -> TaskResult: ...
  ```
  - `decision="reject"` → 写入 `vars["confirm_decision"]="reject"`，状态转 `FAILED`（reason=`confirm_rejected`），不产生任何副作用；
  - `decision="approve"`（默认 `None` 视为继续执行待确认调用）→ 重放 `pending_confirm` 中的工具调用（`approved_args` 可覆盖参数），写入观察结果后自 `step+1` 继续循环；
  - 恢复触发前须 `store.set_status(task_id, RUNNING)`；进程重启时由启动自恢复扫描（见 `docs/04-数据模型与持久化.md` §5）保留 `WAITING_CONFIRM` 状态，等待人工 `resume`。
- 幂等要求：同一 `pending_confirm` 的 approve 只执行一次工具（执行后清空 `pending_confirm`），重复 `resume` 不产生重复副作用。

---

## 8. Scheduler（`agentos/scheduler.py`）

```python
class Trigger(Protocol):
    async def wait(self) -> Task: ...     # 阻塞直到产生一个任务

class TimerTrigger(Trigger):
    def __init__(self, cron: str, task_factory): ...
class EventTrigger(Trigger):
    def __init__(self, topic: str, bus: "MessageBus", task_factory): ...
class DependencyTrigger(Trigger):
    def __init__(self, dep_ids: list[str], store: StateStore, task_factory): ...

class Scheduler:
    def submit(self, task: Task) -> None: ...
    async def dispatch(self, runtimes: list[AgentRuntime], max_concurrency: int = 4) -> None: ...
    async def activate_dependents(self, done_task_id: str) -> list[Task]: ...
```

**契约约束**
- 依赖激活采用**拓扑排序 / 完成回调**，禁止轮询。
- 并发度由 `asyncio.Semaphore(max_concurrency)` 控制。
- `submit` 只入队，不在调度线程内执行任务。

---

## 9. IPC（`agentos/ipc.py`）

```python
@dataclass
class AgentMessage:
    id: str
    topic: str
    sender: str
    payload: Any          # 语义对象（如论文列表 JSON）
    ts: float

class MessageBus:
    async def publish(self, topic: str, msg: AgentMessage) -> None: ...
    def subscribe(self, topic: str) -> AsyncIterator[AgentMessage]: ...

class SharedState:        # 底层复用 StateStore.kv_*
    async def get(self, key: str) -> Any: ...
    async def set(self, key: str, val: Any) -> None: ...
    async def update(self, key: str, fn) -> Any: ...
```

**契约约束**
- 订阅保证**不丢消息、同 topic 内不乱序**；订阅者慢消费时须有背压（有界队列）。
- `SharedState.update` 必须是原子的（读-改-写加锁），并发写无竞态。

---

## 10. 契约变更流程

1. 提出变更 → 在 PR 描述注明影响的接口与文件。
2. 受影响的模块负责人 review 并同意（涉及 Runtime/Store/Tool 的改动需对应负责人签字）。
3. 同步更新本文件 + 对应契约测试（`tests/contract/`）。
4. 版本号 +0.1（如 v1.0 → v1.1），记录到 §11 变更记录。

## 11. 变更记录

| 版本 | 日期 | 变更 | 影响模块 |
|---|---|---|---|
| v1.0 | 2026-12-02 | 初版冻结；补齐 CONFIRM 持久化字段（`vars.pending_confirm`/`vars.confirm_decision`）与恢复唤醒接口 `AgentRuntime.resume` | 全部（Runtime/Scheduler/Tool/CLI） |
