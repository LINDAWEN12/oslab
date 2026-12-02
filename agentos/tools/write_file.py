"""文件写入工具（CONFIRM：工作目录内写入需人工确认；目录外由权限引擎 DENY）。"""

from __future__ import annotations

import asyncio
from pathlib import Path

from pydantic import BaseModel, Field

from agentos.capability import FuncTool
from agentos.types import PermissionLevel, ToolResult


class WriteFileArgs(BaseModel):
    path: str = Field(description="相对于工作目录的文件路径")
    content: str = Field(description="要写入的文本内容")


async def _write_file(path: str, content: str) -> ToolResult:
    def _do() -> ToolResult:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        return ToolResult(ok=True, data={"path": str(p), "bytes": len(content.encode("utf-8"))})

    return await asyncio.to_thread(_do)


write_file_tool = FuncTool(
    name="write_file",
    description="向工作目录写入文本文件（如每日简报；白名单外由权限引擎拒绝）",
    args_model=WriteFileArgs,
    fn=_write_file,
    permission=PermissionLevel.ALLOW,
)
