"""可记录参数与副作用的 MockTool。"""

from __future__ import annotations

from typing import Any, Callable

from pydantic import BaseModel, Field

from agentos.types import PermissionLevel, ToolResult


class EchoArgs(BaseModel):
    text: str = Field(description="要回显的文本")
    times: int = Field(default=1, ge=1, le=5, description="重复次数")


class SideEffectArgs(BaseModel):
    target: str = Field(description="副作用目标")
    amount: int = Field(default=1, ge=0, description="数量")


class MockTool:
    """记录每次调用的 kwargs 与副作用次数。

    - ``calls``: 每次调用的 kwargs 列表。
    - ``side_effects``: 副作用记录（默认记录 target）。
    - ``behavior``: 可选自定义行为，返回 ToolResult 或抛异常。
    """

    def __init__(
        self,
        name: str = "echo",
        description: str = "回显工具",
        args_model: type[BaseModel] = EchoArgs,
        permission: PermissionLevel = PermissionLevel.ALLOW,
        behavior: Callable[..., ToolResult] | None = None,
    ) -> None:
        self.name = name
        self.description = description
        self.args_model = args_model
        self.permission = permission
        self.behavior = behavior
        self.calls: list[dict[str, Any]] = []
        self.side_effects: list[Any] = []

    async def __call__(self, **kwargs) -> ToolResult:
        self.calls.append(dict(kwargs))
        if self.behavior is not None:
            return self.behavior(**kwargs)
        if "text" in kwargs:
            self.side_effects.append(kwargs["text"])
            return ToolResult(ok=True, data={"echo": kwargs["text"] * int(kwargs.get("times", 1))})
        self.side_effects.append(kwargs.get("target"))
        return ToolResult(ok=True, data=dict(kwargs))
