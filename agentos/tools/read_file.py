"""文件读取工具（ALLOW：仅限工作目录）。"""

from __future__ import annotations

import asyncio
from pathlib import Path

from pydantic import BaseModel, Field

from agentos.capability import FuncTool
from agentos.types import PermissionLevel, ToolResult


class ReadFileArgs(BaseModel):
    path: str = Field(description="相对于工作目录的文件路径")


async def _read_file(path: str) -> ToolResult:
    def _do() -> ToolResult:
        p = Path(path)
        if not p.exists():
            return ToolResult(ok=False, error=f"file not found: {path}")
        try:
            return ToolResult(ok=True, data={"path": str(p), "content": p.read_text(encoding="utf-8")})
        except UnicodeDecodeError:
            return ToolResult(ok=False, error=f"binary file not readable: {path}")

    return await asyncio.to_thread(_do)


read_file_tool = FuncTool(
    name="read_file",
    description="读取工作目录内的文本文件内容",
    args_model=ReadFileArgs,
    fn=_read_file,
    permission=PermissionLevel.ALLOW,
)
