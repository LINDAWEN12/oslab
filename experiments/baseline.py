"""Minimal baseline without AgentOS scheduling, snapshots, or permission checks."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from agentos.tools.search import SearchMockTool
from agentos.types import TaskResult, TaskStatus


async def run_baseline(query: str, report_path: str | Path) -> TaskResult:
    source = SearchMockTool()
    result = await source(query=query, limit=5)
    if not result.ok:
        return TaskResult("baseline", TaskStatus.FAILED, None, 1, {}, result.error)
    papers: list[dict[str, Any]] = result.data or []

    def write() -> None:
        path = Path(report_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        content = "\n".join(
            ["# Baseline paper report", *[f"- {paper['title']}" for paper in papers]]
        )
        path.write_text(content, encoding="utf-8")

    await asyncio.to_thread(write)
    return TaskResult("baseline", TaskStatus.DONE, str(report_path), 1, {"total": 0})
