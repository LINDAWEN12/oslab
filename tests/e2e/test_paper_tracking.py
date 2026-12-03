from __future__ import annotations

from datetime import date

from agentos.config import Settings
from agentos.events import EventType
from agentos.types import TaskStatus
from cli.main import _run_demo, build_system


async def test_paper_tracking_demo_runs_end_to_end(tmp_path):
    settings = Settings()
    settings.storage.db_path = str(tmp_path / "demo.sqlite")
    settings.storage.wal = False
    settings.security.workspace_allowlist = [str(tmp_path)]
    settings.app.report_dir = str(tmp_path / "reports")
    system = build_system(settings=settings, offline_demo=True)

    exit_code = await _run_demo(system, date(2026, 12, 2))
    report_path = tmp_path / "reports" / "2026-12-02.md"

    assert exit_code == 0
    assert report_path.exists()
    assert "Agent Toolchains" in report_path.read_text(encoding="utf-8")
    tasks = await system.store.all_tasks()
    assert len(tasks) == 3
    statuses = [await system.store.get_status(task.id) for task in tasks]
    assert statuses == [TaskStatus.DONE] * 3
    assert system.events.recent(100, type_prefix=EventType.TASK_STARTED)
    system.store.close()


async def test_paper_tracking_demo_is_rerunnable_same_day(tmp_path):
    """同一天重复执行 run-demo 必须可复现：终态任务重置后重新派发，而不是 exit 1。"""
    settings = Settings()
    settings.storage.db_path = str(tmp_path / "rerun.sqlite")
    settings.storage.wal = False
    settings.security.workspace_allowlist = [str(tmp_path)]
    settings.app.report_dir = str(tmp_path / "reports")
    system = build_system(settings=settings, offline_demo=True)

    first = await _run_demo(system, date(2026, 12, 2))
    second = await _run_demo(system, date(2026, 12, 2))

    assert first == 0
    assert second == 0
    assert len(await system.store.all_tasks()) == 3
    assert (tmp_path / "reports" / "2026-12-02.md").exists()
    system.store.close()
