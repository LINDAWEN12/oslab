"""Paper-tracking demo: Collector -> Reader -> Writer."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from pydantic import BaseModel, create_model

from agentos.capability import CapabilityRegistry, FuncTool
from agentos.ipc import SharedState
from agentos.tools.papers import (
    FetchPapersTool,
    GetPoolTool,
    SaveDraftTool,
    WriteBriefTool,
)
from agentos.tools.search import SearchMockTool, SearchArxivTool
from agentos.types import PermissionLevel, Task


class EmptyArgs(BaseModel):
    pass


async def _with_shared_pool(source: Any, shared: SharedState, *, query: str, limit: int):
    result = await source(query=query, limit=limit)
    if not result.ok:
        return result
    papers = result.data or []
    await shared.set("papers", papers)
    return type(result)(ok=True, data={"papers": papers, "count": len(papers)}, error=getattr(result, "error", None))


def register_paper_tools(
    registry: CapabilityRegistry,
    shared: SharedState,
    *,
    report_dir: str | Path = "./workspace/reports",
    use_real_data: bool = False,
    source: Any | None = None,
) -> None:
    # ``source`` 显式注入优先（实验中可注入带缓存的 SearchArxivTool）；
    # 否则按 ``use_real_data`` 选择 arXiv / Mock。
    if source is None:
        source = SearchArxivTool() if use_real_data else SearchMockTool()
    fetch = FetchPapersTool(
        lambda **kwargs: _with_shared_pool(source, shared, **kwargs)
    )
    registry.register(fetch)
    registry.register(GetPoolTool(lambda: shared.get("papers") or []))
    registry.register(
        SaveDraftTool(lambda papers: shared.set("draft", list(papers)))
    )

    async def get_draft() -> dict:
        return {"papers": await shared.get("draft") or []}

    registry.register(
        FuncTool(
            "get_draft",
            "读取 Reader 筛选后的论文草稿",
            EmptyArgs,
            get_draft,
            PermissionLevel.ALLOW,
        )
    )
    writer = WriteBriefTool()
    configured_args = create_model(
        "ConfiguredWriteBriefArgs",
        __base__=writer.args_model,
        report_dir=(str, str(report_dir)),
    )
    registry.register(
        FuncTool(
            writer.name,
            writer.description,
            configured_args,
            writer.__call__,
            writer.permission,
        )
    )


def create_paper_tasks(run_date: date | None = None) -> list[Task]:
    day = (run_date or date.today()).isoformat()
    prefix = f"papers-{day}"
    return [
        Task(
            id=f"{prefix}-collector",
            goal="调用 fetch_papers 获取最新 cs.CR 论文，等待工具返回后报告抓取数量。",
            agent_profile="Collector",
            trigger={"type": "demo"},
            payload={"run_date": day},
        ),
        Task(
            id=f"{prefix}-reader",
            goal="调用 get_pool 读取共享论文池，筛选有价值论文并调用 save_draft 保存摘要。",
            agent_profile="Reader",
            trigger={"type": "dependency"},
            depends_on=[f"{prefix}-collector"],
            payload={"run_date": day},
        ),
        Task(
            id=f"{prefix}-writer",
            goal=f"调用 get_draft 读取论文草稿，生成 Markdown 每日简报并调用 write_brief 写入日期 {day} 的报告。",
            agent_profile="Writer",
            trigger={"type": "dependency"},
            depends_on=[f"{prefix}-reader"],
            payload={"run_date": day},
        ),
    ]

