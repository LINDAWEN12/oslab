"""Run a deterministic AgentOS-vs-baseline comparison and write CSV results."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import csv
import io
import os
from datetime import date, timedelta
from pathlib import Path
from statistics import mean
from typing import Any

from agentos.config import PROJECT_ROOT, Settings
from agentos.tools.search import SearchArxivTool
from agentos.types import TaskResult, TaskStatus
from cli.main import _run_demo, build_system
from app.paper_tracking import create_paper_tasks
from experiments.baseline import run_baseline


async def _run_baseline_arxiv(query: str, report_path: str | Path, cache_dir: Path) -> TaskResult:
    """baseline 的 arXiv 版本：用同一真实数据源（带缓存/限速/降级）抓取后写报告。"""
    source = SearchArxivTool(cache_dir=cache_dir)
    result = await source(query=query, limit=5)
    if not result.ok:
        return TaskResult("baseline", TaskStatus.FAILED, None, 1, {}, result.error)
    papers: list[dict[str, Any]] = result.data or []
    path = Path(report_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    content = "\n".join(["# Baseline paper report", *[f"- {paper['title']}" for paper in papers]])
    path.write_text(content, encoding="utf-8")
    return TaskResult("baseline", TaskStatus.DONE, str(report_path), 1, {"total": 0})


def _metrics(events: list[dict[str, Any]], statuses: list[TaskStatus]) -> dict[str, Any]:
    finished = [event for event in events if event["type"] == "task.finished"]
    calls = [event for event in events if event["type"] == "tool.call"]
    tool_results = [event for event in events if event["type"] == "tool.result"]
    model_events = [event for event in events if event["type"] == "model.called"]
    successful = sum(status == TaskStatus.DONE for status in statuses)
    token_totals = [
        int((event["data"].get("tokens") or {}).get("total", 0))
        for event in model_events
    ]
    return {
        "task_success_rate": successful / len(statuses) if statuses else 0.0,
        "tool_call_success_rate": (
            sum(bool(event["data"].get("ok")) for event in tool_results) / len(calls)
            if calls else 1.0
        ),
        "average_steps": mean(event["data"].get("steps", 0) for event in finished) if finished else 0.0,
        "average_tokens_per_success": (
            sum(token_totals) / successful if successful else 0.0
        ),
        "tasks": len(statuses),
    }


async def run_experiment(samples: int, output: str | Path, source: str = "mock") -> list[dict[str, Any]]:
    if samples < 1:
        raise ValueError("samples must be positive")
    if source not in ("mock", "arxiv"):
        raise ValueError("source must be 'mock' or 'arxiv'")
    root = Path(output).resolve().parent
    root.mkdir(parents=True, exist_ok=True)
    settings = Settings()
    settings.storage.db_path = str(root / "experiment.sqlite")
    settings.storage.wal = False
    settings.app.report_dir = str(root / "agentos-reports")
    settings.security.workspace_allowlist = [str(root)]

    # arXiv 模式：把真实数据源接进 AgentOS 与 baseline；模型仍用确定性的 PaperDemoModel，
    # 做到"真实但可复现"（数据真实、决策可复现）。缓存落在输出目录旁的 arxiv-cache/，
    # 首次联网抓取后即可离线复算。
    use_arxiv = source == "arxiv"
    arxiv_cache = root / "arxiv-cache"
    agent_source = SearchArxivTool(cache_dir=arxiv_cache) if use_arxiv else None
    system = build_system(settings=settings, offline_demo=True, data_source=agent_source)
    agent_statuses: list[TaskStatus] = []
    successful_pipelines = 0
    try:
        for offset in range(samples):
            tasks_for_day = create_paper_tasks(date.today() + timedelta(days=offset))
            with contextlib.redirect_stdout(io.StringIO()):
                code = await _run_demo(system, date.today() + timedelta(days=offset))
                statuses = [await system.store.get_status(task.id) for task in tasks_for_day]
            day_statuses = [status for status in statuses if status is not None]
            agent_statuses.extend(day_statuses)
            successful_pipelines += int(
                len(day_statuses) == 3
                and all(status == TaskStatus.DONE for status in day_statuses)
            )
            if code != 0:
                raise RuntimeError(f"AgentOS demo failed on sample {offset}")
        agent_events = await system.store.events_history(limit=100000)
    finally:
        system.store.close()

    baseline_statuses: list[TaskStatus] = []
    for offset in range(samples):
        baseline_path = root / "baseline-reports" / f"{date.today() + timedelta(days=offset)}.md"
        if use_arxiv:
            result = await _run_baseline_arxiv("cat:cs.CR", baseline_path, arxiv_cache)
        else:
            result = await run_baseline("cat:cs.CR", baseline_path)
        baseline_statuses.append(result.status)

    agent_metrics = _metrics(agent_events, agent_statuses)
    agent_metrics["task_success_rate"] = successful_pipelines / samples
    agent_metrics["tasks"] = samples
    rows = [
        {"system": "Mini AgentOS", **agent_metrics},
        {
            "system": "Direct baseline",
            "task_success_rate": sum(s == TaskStatus.DONE for s in baseline_statuses) / samples,
            "tool_call_success_rate": 1.0,
            "average_steps": 1.0,
            "average_tokens_per_success": 0.0,
            "tasks": samples,
        },
    ]
    with open(output, "w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return rows


def main() -> None:
    # 与 CLI 一致：--output 等相对路径以仓库根为基准
    os.chdir(PROJECT_ROOT)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=20)
    parser.add_argument("--output", default="experiments/results.csv")
    parser.add_argument(
        "--source",
        choices=("mock", "arxiv"),
        default="mock",
        help="数据源：mock（离线可复现）或 arxiv（真实数据，带缓存/限速/降级）",
    )
    args = parser.parse_args()
    for row in asyncio.run(run_experiment(args.samples, args.output, args.source)):
        print(row)


if __name__ == "__main__":
    main()

