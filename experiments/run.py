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
from agentos.console import configure_stdio
from agentos.tools.search import SearchArxivTool
from agentos.types import TaskResult, TaskStatus
from app.paper_tracking import create_paper_tasks
from cli.main import _run_demo, build_system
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


class _InterruptAtCallModel:
    """包装 PaperDemoModel：在第 ``interrupt_on_call`` 次调用时挂起以模拟进程中断。"""

    def __init__(self, inner: Any, interrupt_on_call: int) -> None:
        self.inner = inner
        self.interrupt_on_call = interrupt_on_call
        self.waiting = asyncio.Event()

    async def chat(self, messages: list[dict], tools: list[dict] | None = None):
        if self.inner.calls == self.interrupt_on_call:
            self.waiting.set()
            await asyncio.Event().wait()
            raise AssertionError("unreachable")
        return await self.inner.chat(messages, tools=tools)


def _metrics(
    events: list[dict[str, Any]],
    statuses: list[TaskStatus],
    *,
    recovery_events: list[dict[str, Any]] | None = None,
    recovery_matches: dict[str, bool] | None = None,
) -> dict[str, Any]:
    finished = [event for event in events if event["type"] == "task.finished"]
    calls = [event for event in events if event["type"] == "tool.call"]
    tool_results = [event for event in events if event["type"] == "tool.result"]
    model_events = [event for event in events if event["type"] == "model.called"]
    successful = sum(status == TaskStatus.DONE for status in statuses)
    token_totals = [
        int((event["data"].get("tokens") or {}).get("total", 0))
        for event in model_events
    ]

    # 断点续跑恢复正确率：统计 restored==true 的任务中，恢复后最终状态与不中断运行一致的比例
    rec_source = events if recovery_events is None else recovery_events
    restored_task_ids: list[str] = []
    seen_restored: set[str] = set()
    for event in rec_source:
        if event["type"] == "task.started" and bool((event.get("data") or {}).get("restored")):
            tid = str(event.get("task_id") or "")
            if tid and tid not in seen_restored:
                seen_restored.add(tid)
                restored_task_ids.append(tid)

    finished_status_by_task: dict[str, str] = {}
    for event in rec_source:
        if event["type"] == "task.finished":
            tid = str(event.get("task_id") or "")
            if tid:
                finished_status_by_task[tid] = str((event.get("data") or {}).get("status", ""))

    if restored_task_ids:
        matched = 0
        for tid in restored_task_ids:
            done_ok = finished_status_by_task.get(tid) == TaskStatus.DONE.value
            if recovery_matches is not None:
                matched += int(done_ok and bool(recovery_matches.get(tid, False)))
            else:
                matched += int(done_ok)
        recovery_correctness: float | str = matched / len(restored_task_ids)
    else:
        recovery_correctness = "N/A"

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
        "recovery_correctness": recovery_correctness,
        "tasks": len(statuses),
    }


async def _run_recovery_trials(
    *,
    root: Path,
    samples: int,
    use_arxiv: bool,
    arxiv_cache: Path,
    expected_reports: dict[str, str],
    expected_reader_answers: dict[str, str],
) -> tuple[list[dict[str, Any]], dict[str, bool]]:
    """对每个样本执行「Reader 第 1 步落盘后中断 -> 重启重建系统 -> 断点续跑」对照验证。"""
    recovery_db = root / "recovery.sqlite"
    if recovery_db.exists():
        recovery_db.unlink()
    recovery_report_dir = root / "raw" / "recovery-reports"
    recovery_report_dir.mkdir(parents=True, exist_ok=True)

    recovery_matches: dict[str, bool] = {}

    for offset in range(samples):
        run_day = date.today() + timedelta(days=offset)
        day_str = run_day.isoformat()
        collector, reader, writer = create_paper_tasks(run_day)

        settings = Settings()
        settings.storage.db_path = str(recovery_db)
        settings.storage.wal = False
        settings.app.report_dir = str(recovery_report_dir)
        settings.security.workspace_allowlist = [str(root)]

        # 阶段 1：正常运行 Collector，随后在 Reader 第 1 步快照落盘后、第 2 次模型调用前中断
        agent_source_1 = SearchArxivTool(cache_dir=arxiv_cache) if use_arxiv else None
        sys1 = build_system(settings=settings, offline_demo=True, data_source=agent_source_1)
        sys1.model.reset(run_day)
        interrupt_model = _InterruptAtCallModel(sys1.model, interrupt_on_call=3)
        sys1.runtime.model = interrupt_model
        try:
            col_res = await sys1.runtime.run(collector)
            if col_res.status != TaskStatus.DONE:
                raise RuntimeError(f"Recovery trial collector failed on sample {offset}")

            running_reader = asyncio.create_task(sys1.runtime.run(reader))
            await asyncio.wait_for(interrupt_model.waiting.wait(), timeout=5.0)
            running_reader.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await running_reader

            checkpoint = await sys1.store.restore(reader.id)
            if checkpoint is None or checkpoint.step < 1:
                recovery_matches[reader.id] = False
                continue
        finally:
            sys1.store.close()

        # 阶段 2：重新打开 SQLite 并重建全新 AgentRuntime（模拟进程重启），从断点续跑
        agent_source_2 = SearchArxivTool(cache_dir=arxiv_cache) if use_arxiv else None
        sys2 = build_system(settings=settings, offline_demo=True, data_source=agent_source_2)
        sys2.model.reset(run_day)
        sys2.model.calls = 3  # 续接中断前的模型进度（0,1 为 Collector；2 为 Reader 第 1 步）
        try:
            resumed_reader = await sys2.runtime.run(reader)
            resumed_writer = await sys2.runtime.run(writer)
            report_path = recovery_report_dir / f"{day_str}.md"
            actual_report = report_path.read_text(encoding="utf-8") if report_path.exists() else ""
            matched = (
                resumed_reader.status == TaskStatus.DONE
                and resumed_writer.status == TaskStatus.DONE
                and (resumed_reader.answer or "") == expected_reader_answers.get(reader.id, "")
                and actual_report == expected_reports.get(day_str, "")
            )
            recovery_matches[reader.id] = matched
        finally:
            sys2.store.close()

    # 读取所有持久化恢复事件（包含 task.started(restored=true) 与 task.finished）
    inspect_settings = Settings()
    inspect_settings.storage.db_path = str(recovery_db)
    inspect_settings.storage.wal = False
    inspect_sys = build_system(settings=inspect_settings, offline_demo=True)
    try:
        recovery_events = await inspect_sys.store.events_history(limit=100000)
    finally:
        inspect_sys.store.close()

    return recovery_events, recovery_matches


async def run_experiment(samples: int, output: str | Path, source: str = "mock") -> list[dict[str, Any]]:
    if samples < 1:
        raise ValueError("samples must be positive")
    if source not in ("mock", "arxiv"):
        raise ValueError("source must be 'mock' or 'arxiv'")
    root = Path(output).resolve().parent
    root.mkdir(parents=True, exist_ok=True)
    exp_db = root / "experiment.sqlite"
    if exp_db.exists():
        exp_db.unlink()
    settings = Settings()
    settings.storage.db_path = str(exp_db)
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
    expected_reports: dict[str, str] = {}
    expected_reader_answers: dict[str, str] = {}
    try:
        for offset in range(samples):
            run_day = date.today() + timedelta(days=offset)
            day_str = run_day.isoformat()
            tasks_for_day = create_paper_tasks(run_day)
            with contextlib.redirect_stdout(io.StringIO()):
                code = await _run_demo(system, run_day)
                statuses = [await system.store.get_status(task.id) for task in tasks_for_day]
            day_statuses = [status for status in statuses if status is not None]
            agent_statuses.extend(day_statuses)
            successful_pipelines += int(
                len(day_statuses) == 3
                and all(status == TaskStatus.DONE for status in day_statuses)
            )
            if code != 0:
                raise RuntimeError(f"AgentOS demo failed on sample {offset}")
            reader_state = await system.store.load(tasks_for_day[1].id)
            expected_reader_answers[tasks_for_day[1].id] = (reader_state.answer or "") if reader_state else ""
            report_file = Path(settings.app.report_dir) / f"{day_str}.md"
            expected_reports[day_str] = report_file.read_text(encoding="utf-8") if report_file.exists() else ""
        agent_events = await system.store.events_history(limit=100000)
    finally:
        system.store.close()

    recovery_events, recovery_matches = await _run_recovery_trials(
        root=root,
        samples=samples,
        use_arxiv=use_arxiv,
        arxiv_cache=arxiv_cache,
        expected_reports=expected_reports,
        expected_reader_answers=expected_reader_answers,
    )

    baseline_statuses: list[TaskStatus] = []
    for offset in range(samples):
        baseline_path = root / "baseline-reports" / f"{date.today() + timedelta(days=offset)}.md"
        if use_arxiv:
            result = await _run_baseline_arxiv("cat:cs.CR", baseline_path, arxiv_cache)
        else:
            result = await run_baseline("cat:cs.CR", baseline_path)
        baseline_statuses.append(result.status)

    agent_metrics = _metrics(
        agent_events,
        agent_statuses,
        recovery_events=recovery_events,
        recovery_matches=recovery_matches,
    )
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
            "recovery_correctness": "N/A",
            "tasks": samples,
        },
    ]
    with open(output, "w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return rows


def main() -> None:
    configure_stdio()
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

