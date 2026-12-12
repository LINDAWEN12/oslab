"""REC-2 断点续跑可复现演示脚本（真实跨进程中断 + 重启恢复）。

用于录屏与答辩现场演示，避免离线 mock 执行过快导致手动 Ctrl+C 难以卡点：

1. ``python scripts/demo_breakpoint.py --phase crash``
   执行 Collector 完成，在 Reader 第 1 步落盘 SQLite 快照后模拟进程中断退出；
2. ``python scripts/demo_breakpoint.py --phase resume``
   在全新 Python 进程中重新打开同一 SQLite 数据库，从快照恢复 Reader
   （输出 ``task.started restored=True from_step=1``），继续跑完 Reader 与 Writer，
   并校验最终生成的简报与不中断运行结果字节级一致。
3. ``python scripts/demo_breakpoint.py --phase all``（默认）
   顺序自动执行两阶段并打印完整过程（支持 ``--runs 2`` 连续验证多次）。
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agentos.config import PROJECT_ROOT, Settings
from agentos.events import EventType
from agentos.types import TaskStatus
from app.paper_tracking import create_paper_tasks
from cli.main import _run_demo, build_system


class _CrashAtCallModel:
    def __init__(self, inner, crash_on_call: int) -> None:
        self.inner = inner
        self.crash_on_call = crash_on_call
        self.waiting = asyncio.Event()

    async def chat(self, messages, tools=None):
        if self.inner.calls == self.crash_on_call:
            self.waiting.set()
            await asyncio.Event().wait()
            raise AssertionError("unreachable")
        return await self.inner.chat(messages, tools=tools)


def _make_settings(db_path: Path, report_dir: Path) -> Settings:
    settings = Settings()
    settings.storage.db_path = str(db_path)
    settings.storage.wal = False
    settings.app.report_dir = str(report_dir)
    settings.security.workspace_allowlist = [str(report_dir.parent.resolve())]
    return settings


async def phase_crash(db_path: Path, report_dir: Path, run_day: date) -> None:
    if db_path.exists():
        db_path.unlink()
    report_dir.mkdir(parents=True, exist_ok=True)
    collector, reader, _ = create_paper_tasks(run_day)
    settings = _make_settings(db_path, report_dir)
    system = build_system(settings=settings, offline_demo=True)
    system.model.reset(run_day)
    crash_model = _CrashAtCallModel(system.model, crash_on_call=3)
    system.runtime.model = crash_model

    try:
        print(f"[PHASE 1] 启动流水线 (date={run_day.isoformat()}, db={db_path})")
        c_res = await system.runtime.run(collector)
        print(f"  Collector 完成: status={c_res.status.value}, steps={c_res.steps}")

        print(f"  Reader 启动中 ({reader.id})，将在第 1 步快照落盘后模拟进程崩溃...")
        running = asyncio.create_task(system.runtime.run(reader))
        await asyncio.wait_for(crash_model.waiting.wait(), timeout=5.0)
        running.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await running

        cp = await system.store.restore(reader.id)
        assert cp is not None, "未找到持久化快照"
        print(f"[CRASH] 进程已中断！SQLite 已持久化最新快照: task={reader.id}, step={cp.step}, status={cp.status.value}")
    finally:
        system.store.close()


async def phase_resume(db_path: Path, report_dir: Path, run_day: date, verify_baseline: bool = True) -> bool:
    _, reader, writer = create_paper_tasks(run_day)
    settings = _make_settings(db_path, report_dir)
    system = build_system(settings=settings, offline_demo=True)
    system.model.reset(run_day)
    system.model.calls = 3  # 续接中断后未执行的决策步骤

    try:
        print(f"[PHASE 2] 新进程重启，重新加载 SQLite ({db_path}) 并恢复任务 {reader.id}")
        r_res = await system.runtime.run(reader)
        w_res = await system.runtime.run(writer)

        events = await system.store.events_history(limit=200)
        restored_events = [
            e for e in events
            if e["type"] == EventType.TASK_STARTED and e.get("task_id") == reader.id and (e.get("data") or {}).get("restored")
        ]
        for ev in restored_events:
            print(f"  [EVENT] {ev['type']} task={ev['task_id']} data={json.dumps(ev['data'], ensure_ascii=False)}")

        print(f"  Reader 恢复完成: status={r_res.status.value}, total_steps={r_res.steps}, answer={r_res.answer}")
        print(f"  Writer 后续完成: status={w_res.status.value}, total_steps={w_res.steps}, answer={w_res.answer}")
        report_file = report_dir / f"{run_day.isoformat()}.md"
        resumed_text = report_file.read_text(encoding="utf-8") if report_file.exists() else ""
    finally:
        system.store.close()

    ok = bool(restored_events) and r_res.status == TaskStatus.DONE and w_res.status == TaskStatus.DONE
    if verify_baseline:
        ref_db = db_path.parent / "demo_breakpoint_ref.sqlite"
        ref_dir = report_dir.parent / "reports_ref"
        if ref_db.exists():
            ref_db.unlink()
        ref_settings = _make_settings(ref_db, ref_dir)
        ref_sys = build_system(settings=ref_settings, offline_demo=True)
        try:
            with contextlib.redirect_stdout(open(os.devnull, "w", encoding="utf-8")):
                await _run_demo(ref_sys, run_day)
            ref_text = (ref_dir / f"{run_day.isoformat()}.md").read_text(encoding="utf-8")
        finally:
            ref_sys.store.close()
        same = resumed_text == ref_text
        ok = ok and same
        print(f"[VERIFY] 断点续跑产物 vs 不中断运行产物一致: {same} (bytes={len(resumed_text)})")
    return ok


def main() -> int:
    os.chdir(PROJECT_ROOT)
    parser = argparse.ArgumentParser(description="REC-2 断点续跑演示脚本")
    parser.add_argument("--phase", choices=("crash", "resume", "all"), default="all")
    parser.add_argument("--runs", type=int, default=1, help="all 模式下连续验证次数")
    parser.add_argument("--db", default="data/demo_breakpoint.sqlite")
    parser.add_argument("--report-dir", default="workspace/demo_breakpoint/reports")
    args = parser.parse_args()

    db_path = Path(args.db)
    report_dir = Path(args.report_dir)
    run_day = date.today()

    if args.phase == "crash":
        asyncio.run(phase_crash(db_path, report_dir, run_day))
        return 0
    if args.phase == "resume":
        return 0 if asyncio.run(phase_resume(db_path, report_dir, run_day)) else 1

    all_ok = True
    for i in range(1, args.runs + 1):
        print(f"\n=== 断点续跑演练 #{i}/{args.runs} ===")
        asyncio.run(phase_crash(db_path, report_dir, run_day))
        ok = asyncio.run(phase_resume(db_path, report_dir, run_day))
        all_ok = all_ok and ok
    print(f"\n=== 总结: {'PASS' if all_ok else 'FAIL'} ({args.runs}/{args.runs}) ===")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
