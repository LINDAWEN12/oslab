"""CLI for submitting, running, inspecting, and resuming AgentOS tasks."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from dataclasses import dataclass
from datetime import date
from typing import Any

from agentos.capability import CapabilityRegistry
from agentos.config import PROJECT_ROOT, Settings, load_settings
from agentos.console import configure_stdio
from agentos.events import EventBus
from agentos.ipc import SharedState
from agentos.memory import Memory
from agentos.model_config import ModelConfig, OpenAICompatibleClient
from agentos.permission import PermissionEngine, PolicyContext
from agentos.runtime import AgentRuntime, RuntimeConfig
from agentos.scheduler import Scheduler, TimerTrigger
from agentos.store import StateStore
from agentos.tool_runtime import ToolRuntime
from agentos.tools.delete_data import delete_data_tool
from agentos.tools.read_file import read_file_tool
from agentos.tools.send_email import send_email_tool
from agentos.tools.write_file import write_file_tool
from agentos.types import Task, TaskStatus, new_id
from app.demo_model import PaperDemoModel
from app.paper_tracking import create_paper_tasks, register_paper_tools
from panel.console import ConsolePanel


@dataclass
class System:
    settings: Settings
    events: EventBus
    store: StateStore
    registry: CapabilityRegistry
    model: Any
    runtime: AgentRuntime
    scheduler: Scheduler


def build_system(
    *,
    settings: Settings | None = None,
    offline_demo: bool = False,
    data_source: Any | None = None,
) -> System:
    settings = settings or load_settings()
    events = EventBus()
    store = StateStore(settings.storage.db_path, wal=settings.storage.wal, events=events)
    shared = SharedState(store)
    registry = CapabilityRegistry()
    register_paper_tools(
        registry,
        shared,
        report_dir=settings.app.report_dir,
        use_real_data=bool(offline_demo is False and os.getenv("AGENTOS_USE_ARXIV") == "1"),
        source=data_source,
    )
    for tool in (read_file_tool, write_file_tool, send_email_tool, delete_data_tool):
        registry.register(tool)

    if offline_demo or not settings.model.api_key:
        model = PaperDemoModel(report_dir=settings.app.report_dir)
    else:
        model = OpenAICompatibleClient(
            ModelConfig(
                base_url=settings.model.base_url,
                api_key=settings.model.api_key,
                model_name=settings.model.model_name,
                temperature=settings.model.temperature,
                max_tokens=settings.model.max_tokens,
            ),
            retry=settings.runtime.retry,
            backoff_base=settings.runtime.backoff_base,
        )

    memory = Memory(
        store=store,
        working_window=settings.memory.working_window,
        token_budget=settings.memory.context_token_budget,
        retrieve_top_k=settings.memory.retrieve_top_k,
        backend_name=settings.memory.persistent_backend,
        fts_path=settings.memory.persistent_backend_path,
    )
    policy = PolicyContext(
        workspace_allowlist=settings.security.workspace_allowlist,
        domain_allowlist=settings.security.domain_allowlist,
        confirm_actions=settings.security.confirm_actions,
        deny_actions=settings.security.deny_actions,
    )
    permission = PermissionEngine(policy, store=store, events=events)
    tools = ToolRuntime(registry, permission, store=store, events=events)
    runtime = AgentRuntime(
        model,
        registry,
        tools,
        memory,
        store,
        RuntimeConfig(
            max_steps=settings.runtime.max_steps,
            timeout_sec=settings.runtime.timeout_sec,
        ),
        events,
    )
    return System(settings, events, store, registry, model, runtime, Scheduler(store, events=events))


async def _submit_paper_tasks(system: System, day: date) -> None:
    """提交某天的论文任务；当天已跑完则先重置，使演示可重复执行。"""
    for task in create_paper_tasks(day):
        status = await system.store.get_status(task.id)
        if status is not None and status.is_terminal:
            await system.store.reset_task(task.id)
        system.scheduler.submit(task)


async def _run_demo(system: System, day: date | None = None) -> int:
    run_day = day or date.today()
    if isinstance(system.model, PaperDemoModel):
        system.model.reset(run_day)
    await _submit_paper_tasks(system, run_day)
    results = await system.scheduler.dispatch(
        [system.runtime],
        max_concurrency=system.settings.scheduler.max_concurrency,
    )
    for result in results:
        print(json.dumps(result.to_dict()))
    report = f"{system.settings.app.report_dir}/{run_day.isoformat()}.md"
    print(f"简报输出: {report}")
    return 0 if len(results) == 3 and all(r.status == TaskStatus.DONE for r in results) else 1


async def _run_daemon(system: System) -> None:
    trigger = TimerTrigger(
        system.settings.scheduler.cron,
        lambda: Task(
            id=f"timer-{date.today().isoformat()}-{new_id()[:8]}",
            goal="daily paper tracking timer",
            agent_profile="Collector",
            trigger={"type": "timer"},
        ),
    )
    print(f"守护进程已启动，cron={system.settings.scheduler.cron}；Ctrl+C 退出")
    while True:
        await trigger.wait()
        day = date.today()
        if isinstance(system.model, PaperDemoModel):
            system.model.reset(day)
        await _submit_paper_tasks(system, day)
        results = await system.scheduler.dispatch(
            [system.runtime],
            max_concurrency=system.settings.scheduler.max_concurrency,
        )
        for result in results:
            print(json.dumps(result.to_dict(), ensure_ascii=False))


async def _status(system: System, task_id: str | None) -> None:
    tasks = await system.store.all_tasks()
    if task_id:
        tasks = [task for task in tasks if task.id == task_id]
    rows = []
    for task in tasks:
        rows.append(
            {
                "id": task.id,
                "goal": task.goal,
                "agent_profile": task.agent_profile,
                "status": (await system.store.get_status(task.id)).value,
                "depends_on": task.depends_on,
            }
        )
    print(json.dumps(rows, ensure_ascii=False, indent=2))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agentos", description="Mini AgentOS CLI")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("run-demo", help="运行可复现的离线论文跟踪演示")
    sub.add_parser("run-daemon", help="按 config.yaml 中的 cron 持续运行")
    panel = sub.add_parser("panel", help="查看只读事件面板")
    panel.add_argument("--task-id")
    web = sub.add_parser("web", help="启动 FastAPI Web 面板（四视图 + 确认交互）")
    web.add_argument("--host", default="127.0.0.1")
    web.add_argument("--port", type=int, default=8000)
    web.add_argument("--offline", action="store_true", help="使用离线演示模型（不调用真实 LLM）")
    submit = sub.add_parser("submit", help="提交一个普通 Agent 任务")
    submit.add_argument("goal")
    submit.add_argument("--profile", default="default")
    status = sub.add_parser("status", help="查看任务状态")
    status.add_argument("task_id", nargs="?")
    resume = sub.add_parser("resume", help="从已有快照恢复任务")
    resume.add_argument("task_id")
    resume.add_argument("--offline", action="store_true", help="续跑时使用离线演示模型")
    confirm = sub.add_parser("confirm", help="批准或拒绝挂起的工具调用")
    confirm.add_argument("task_id")
    confirm.add_argument("decision", choices=("approve", "reject"))
    confirm.add_argument("--offline", action="store_true", help="续跑时使用离线演示模型")
    llm_check = sub.add_parser("llm-check", help="真实 LLM 端点冒烟检查（含 DeepSeek）")
    llm_check.add_argument("--tools", action="store_true", help="额外验证 tool_calls 解析")
    llm_check.add_argument("--json", action="store_true", help="只输出 JSON 报告")
    return parser


async def _dispatch(args: argparse.Namespace) -> int:
    offline = args.command == "run-demo" or bool(getattr(args, "offline", False))
    system = build_system(offline_demo=offline)
    try:
        if args.command == "run-demo":
            return await _run_demo(system)
        if args.command == "run-daemon":
            await _run_daemon(system)
            return 0
        if args.command == "status":
            await _status(system, args.task_id)
            return 0
        if args.command == "panel":
            print(await ConsolePanel(system.store).render(task_id=args.task_id))
            return 0
        if args.command == "submit":
            task = Task(new_id(), args.goal, args.profile, trigger={"type": "cli"})
            system.scheduler.submit(task)
            results = await system.scheduler.dispatch(
                [system.runtime],
                max_concurrency=system.settings.scheduler.max_concurrency,
            )
            for result in results:
                print(json.dumps(result.to_dict()))
            return 0
        if args.command in ("resume", "confirm"):
            result = (
                await system.runtime.resume(args.task_id, decision=args.decision)
                if args.command == "confirm"
                else await system.runtime.resume(args.task_id)
            )
            print(json.dumps(result.to_dict()))
            return 0
        return 2
    finally:
        system.store.close()


def main() -> None:
    configure_stdio()  # Windows cp1252 控制台下中文输出兜底
    # 统一锚定仓库根：config.yaml 里的 ./data、./workspace 等相对路径与此一致，
    # 因此在任意目录执行 `python -m cli ...` 行为都相同。
    os.chdir(PROJECT_ROOT)
    args = _parser().parse_args()
    if args.command == "web":
        # uvicorn 自带事件循环，必须在 asyncio.run 之外启动
        from panel.web import run_web

        run_web(host=args.host, port=args.port, offline_demo=args.offline)
        raise SystemExit(0)
    if args.command == "llm-check":
        # 冒烟检查自带完整输出与退出码，独立于常规 dispatch
        from scripts.smoke_llm import main as smoke_main

        smoke_args = (["--tools"] if args.tools else []) + (["--json"] if args.json else [])
        raise SystemExit(smoke_main(smoke_args))
    try:
        code = asyncio.run(_dispatch(args))
    except KeyboardInterrupt:
        code = 130
    raise SystemExit(code)


if __name__ == "__main__":
    main()
