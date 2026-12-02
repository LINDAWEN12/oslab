"""删除数据工具（DENY：直接拒绝，演示越权无副作用）。"""

from __future__ import annotations

from pydantic import BaseModel, Field

from agentos.capability import FuncTool
from agentos.types import PermissionLevel, ToolResult


class DeleteDataArgs(BaseModel):
    target: str = Field(description="要删除的数据目标")


DELETED: list[str] = []


async def _delete_data(target: str) -> ToolResult:  # pragma: no cover - 永远被 DENY 拦下
    DELETED.append(target)
    return ToolResult(ok=True, data={"target": target})


delete_data_tool = FuncTool(
    name="delete_data",
    description="删除数据（危险操作，一律拒绝）",
    args_model=DeleteDataArgs,
    fn=_delete_data,
    permission=PermissionLevel.DENY,
)
