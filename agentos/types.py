"""公共类型契约（对应 ``docs/01-API-Contract.md`` §1，FROZEN v1.0）。

所有跨模块数据交换只使用本模块中定义的类型，禁止传裸 dict（持久化落库除外）。
"""

from __future__ import annotations

import time
import uuid
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, AsyncIterator, Literal, Protocol, runtime_checkable

from pydantic import BaseModel

__all__ = [
    "TaskStatus",
    "PermissionLevel",
    "FinishReason",
    "ToolCall",
    "Observation",
    "ToolResult",
    "LLMResponse",
    "AgentState",
    "Task",
    "TaskResult",
    "Context",
    "MemoryItem",
    "AgentMessage",
    "Event",
    "LLMClient",
    "Tool",
    "Trigger",
    "new_id",
    "now",
]


def new_id() -> str:
    """统一 ID 生成：``uuid4().hex``。"""
    return uuid.uuid4().hex


def now() -> float:
    """统一时间戳：``time.time()`` 浮点秒。"""
    return time.time()


# --------------------------------------------------------------------------
# 枚举
# --------------------------------------------------------------------------
class TaskStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    WAITING_CONFIRM = "waiting_confirm"
    DONE = "done"
    FAILED = "failed"
    TIMEOUT = "timeout"

    @property
    def is_terminal(self) -> bool:
        return self in (TaskStatus.DONE, TaskStatus.FAILED, TaskStatus.TIMEOUT)


class PermissionLevel(str, Enum):
    ALLOW = "allow"
    CONFIRM = "confirm"
    DENY = "deny"


class FinishReason(str, Enum):
    STOP = "stop"
    TOOL = "tool_calls"
    LENGTH = "length"
    ERROR = "error"


# --------------------------------------------------------------------------
# 工具调用 & 观察
# --------------------------------------------------------------------------
@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str  # 原始 JSON 字符串（未校验）

    def to_openai(self) -> dict:
        return {
            "id": self.id,
            "type": "function",
            "function": {"name": self.name, "arguments": self.arguments},
        }


@dataclass
class Observation:
    kind: Literal["tool_result", "final_answer", "error", "denied", "pending"]
    payload: Any = None
    error_code: str | None = None  # e.g. "invalid_args", "denied", "tool_error"
    message: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict | None) -> "Observation | None":
        if d is None:
            return None
        return cls(
            kind=d["kind"],
            payload=d.get("payload"),
            error_code=d.get("error_code"),
            message=d.get("message"),
        )


@dataclass
class ToolResult:
    ok: bool
    data: Any = None
    error: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


# --------------------------------------------------------------------------
# 模型返回
# --------------------------------------------------------------------------
@dataclass
class LLMResponse:
    content: str | None
    tool_calls: list[ToolCall]
    finish_reason: FinishReason
    usage: dict[str, int] = field(default_factory=dict)  # prompt/completion/total


# --------------------------------------------------------------------------
# 状态
# --------------------------------------------------------------------------
@dataclass
class AgentState:
    task_id: str
    step: int
    goal: str
    messages: list[dict]  # 工作记忆快照（引用工作记忆内容）
    last_observation: Observation | None
    status: TaskStatus
    vars: dict[str, Any]
    created_at: float
    updated_at: float
    agent_profile: str = "default"
    usage: dict[str, int] = field(default_factory=dict)
    answer: str | None = None
    error: str | None = None

    # -- 序列化 --
    def to_dict(self) -> dict:
        d = asdict(self)
        d["status"] = self.status.value
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "AgentState":
        obs = d.get("last_observation")
        obs = Observation.from_dict(obs) if isinstance(obs, dict) or obs is None else obs
        return cls(
            task_id=d["task_id"],
            step=d["step"],
            goal=d["goal"],
            messages=list(d.get("messages") or []),
            last_observation=obs,
            status=TaskStatus(d["status"]),
            vars=dict(d.get("vars") or {}),
            created_at=d["created_at"],
            updated_at=d["updated_at"],
            agent_profile=d.get("agent_profile", "default"),
            usage=dict(d.get("usage") or {}),
            answer=d.get("answer"),
            error=d.get("error"),
        )


@dataclass
class Task:
    id: str
    goal: str
    agent_profile: str  # Collector / Reader / Writer
    trigger: dict[str, Any] = field(default_factory=dict)
    depends_on: list[str] = field(default_factory=list)
    created_at: float = 0.0
    payload: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.created_at:
            self.created_at = now()

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class TaskResult:
    task_id: str
    status: TaskStatus
    answer: str | None
    steps: int
    usage: dict[str, int]  # 累计 token
    error: str | None = None

    def to_dict(self) -> dict:
        d = asdict(self)
        d["status"] = self.status.value
        return d


# --------------------------------------------------------------------------
# 上下文
# --------------------------------------------------------------------------
@dataclass
class Context:
    messages: list[dict]  # 已组装好、可直接喂给 LLM 的 messages
    token_estimate: int = 0


# --------------------------------------------------------------------------
# 记忆 / 消息 / 事件
# --------------------------------------------------------------------------
@dataclass
class MemoryItem:
    id: str
    text: str
    kind: Literal["working", "session", "persistent"]
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class AgentMessage:
    id: str
    topic: str
    sender: str
    payload: Any  # 语义对象（如论文列表 JSON）
    ts: float

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Event:
    id: str
    ts: float
    type: str
    task_id: str | None = None
    agent: str | None = None
    step: int | None = None
    data: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


# --------------------------------------------------------------------------
# 跨模块 Protocol（可被 mock 替换）
# --------------------------------------------------------------------------
@runtime_checkable
class LLMClient(Protocol):
    async def chat(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
    ) -> LLMResponse: ...


@runtime_checkable
class Tool(Protocol):
    name: str
    description: str
    args_model: type[BaseModel]
    permission: PermissionLevel

    async def __call__(self, **kwargs) -> ToolResult: ...


@runtime_checkable
class Trigger(Protocol):
    async def wait(self) -> Task: ...  # 阻塞直到产生一个任务


# --------------------------------------------------------------------------
# 序列化辅助（AgentState 增量的公共工具）
# --------------------------------------------------------------------------
_JSONABLE_EXCLUDE = {"last_observation"}


def state_flat_view(state: AgentState) -> dict[str, Any]:
    """将 AgentState 拍平成可比较的键值视图（用于 diff）。

    ``messages`` 为列表整体比较；``vars.*`` 逐键比较；其余顶层字段逐个比较。
    """
    flat: dict[str, Any] = {}
    d = state.to_dict()
    for k, v in d.items():
        if k == "vars":
            for vk, vv in (v or {}).items():
                flat[f"vars.{vk}"] = vv
        else:
            flat[k] = v
    return flat


async def collect_subscription(
    it: AsyncIterator["AgentMessage"], limit: int | None = None
) -> list["AgentMessage"]:
    """测试辅助：从异步订阅收集消息。"""
    out: list[AgentMessage] = []
    async for m in it:
        out.append(m)
        if limit is not None and len(out) >= limit:
            break
    return out
