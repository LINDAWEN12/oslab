"""论文跟踪应用的领域工具：抓取论文、共享论文池、存草稿、写简报。

这些工具把「语义对象」在 Agent 之间传递（Collector → Reader → Writer）：
- ``fetch_papers``：Collector 抓取并写入共享论文池 ``vars.pool``（或 SharedState）；
- ``get_pool``：Reader 读取论文池；
- ``save_draft``：Reader 保存筛选/摘要结果；
- ``write_brief``：Writer 生成每日简报文件（受工作目录白名单约束）。
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from agentos.capability import FuncTool
from agentos.types import PermissionLevel, ToolResult


class FetchPapersArgs(BaseModel):
    query: str = Field(default="cat:cs.CR", description="检索关键词或 arXiv 查询串")
    limit: int = Field(default=5, ge=1, le=20, description="条数上限")


class FetchPapersTool:
    """Collector 使用：调用数据源并将结果写入共享论文池。"""

    name = "fetch_papers"
    description = "抓取当日新论文并写入共享论文池"
    args_model = FetchPapersArgs
    permission = PermissionLevel.ALLOW

    def __init__(self, source: Any) -> None:
        self.source = source  # 可注入的检索工具（search_mock / search_arxiv）
        self.call_count = 0

    async def __call__(self, query: str = "cat:cs.CR", limit: int = 5) -> ToolResult:
        self.call_count += 1
        res = await self.source(query=query, limit=limit)
        if not getattr(res, "ok", False):
            return ToolResult(ok=False, error=getattr(res, "error", "fetch failed"))
        papers = res.data or []
        return ToolResult(ok=True, data={"papers": papers, "count": len(papers)})


class GetPoolArgs(BaseModel):
    limit: int = Field(default=10, ge=1, le=50, description="读取条数上限")


class GetPoolTool:
    """Reader 使用：从共享论文池读取（由 Runtime 注入 pool provider）。"""

    name = "get_pool"
    description = "读取共享论文池中的论文列表"
    args_model = GetPoolArgs
    permission = PermissionLevel.ALLOW

    def __init__(self, pool_provider) -> None:
        self.pool_provider = pool_provider  # async () -> list[dict]

    async def __call__(self, limit: int = 10) -> ToolResult:
        papers = await self.pool_provider()
        return ToolResult(ok=True, data={"papers": list(papers)[:limit], "count": len(papers)})


class SaveDraftArgs(BaseModel):
    papers: list[dict] = Field(default_factory=list, description="筛选后的论文（含摘要）")


class SaveDraftTool:
    """Reader 使用：把筛选结果写回草稿区。"""

    name = "save_draft"
    description = "保存筛选与摘要结果"
    args_model = SaveDraftArgs
    permission = PermissionLevel.ALLOW

    def __init__(self, sink) -> None:
        self.sink = sink  # async (papers) -> None

    async def __call__(self, papers: list[dict] | None = None) -> ToolResult:
        papers = papers or []
        await self.sink(papers)
        return ToolResult(ok=True, data={"count": len(papers)})


class WriteBriefArgs(BaseModel):
    # 严格日期格式：防止 date 里夹带 "../" 让落盘路径逃出 report_dir
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="简报日期 YYYY-MM-DD")
    content: str = Field(description="Markdown 简报正文")
    report_dir: str = Field(default="./workspace/reports", description="报告目录")


class WriteBriefTool:
    name = "write_brief"
    description = "把每日简报写入报告目录（工作目录白名单内）"
    args_model = WriteBriefArgs
    permission = PermissionLevel.ALLOW  # 白名单内写入自动放行（工作目录约束由 Permission 保证）

    async def __call__(self, date: str, content: str, report_dir: str = "./workspace/reports") -> ToolResult:
        def _do() -> ToolResult:
            p = Path(report_dir) / f"{date}.md"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
            return ToolResult(ok=True, data={"path": str(p), "bytes": len(content.encode("utf-8"))})

        return await asyncio.to_thread(_do)


def fetch_papers_tool(source: Any) -> FetchPapersTool:
    return FetchPapersTool(source)


def get_pool_tool(pool_provider) -> GetPoolTool:
    return GetPoolTool(pool_provider)


def save_draft_tool(sink) -> SaveDraftTool:
    return SaveDraftTool(sink)


write_brief_tool = WriteBriefTool()
