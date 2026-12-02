from __future__ import annotations

import asyncio
from datetime import datetime

from agentos.scheduler import (
    DependencyTrigger,
    EventTrigger,
    Scheduler,
    TimerTrigger,
    _matches_cron,
    _parse_cron,
)
from agentos.store import StateStore
from agentos.types import AgentMessage, Task, TaskResult, TaskStatus


class FakeRuntime:
    def __init__(self) -> None:
        self.active = 0
        self.max_active = 0
        self.calls: list[str] = []

    async def run(self, task: Task) -> TaskResult:
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        self.calls.append(task.id)
        await asyncio.sleep(0.005)
        self.active -= 1
        return TaskResult(task.id, TaskStatus.DONE, "ok", 1, {})


async def test_scheduler_dispatches_dependencies_and_obeys_concurrency():
    store = StateStore(":memory:")
    scheduler = Scheduler(store)
    tasks = [
        Task("a", "collect", "Collector"),
        Task("b", "read", "Reader", depends_on=["a"]),
        Task("c", "write", "Writer", depends_on=["b"]),
        Task("d", "independent", "Reader"),
    ]
    for task in tasks:
        scheduler.submit(task)

    runtime = FakeRuntime()
    results = await scheduler.dispatch([runtime], max_concurrency=2)

    assert {result.task_id for result in results} == {"a", "b", "c", "d"}
    assert runtime.max_active <= 2
    assert runtime.calls.index("a") < runtime.calls.index("b") < runtime.calls.index("c")
    store.close()


async def test_scheduler_leaves_tasks_blocked_if_dependency_not_done():
    store = StateStore(":memory:")
    scheduler = Scheduler(store)
    await store.enqueue(Task("child", "wait", "Reader", depends_on=["missing"]))
    runtime = FakeRuntime()

    assert await scheduler.dispatch([runtime]) == []
    assert runtime.calls == []
    store.close()


async def test_dependency_trigger_uses_completion_notification():
    store = StateStore(":memory:")
    await store.enqueue(Task("parent", "parent", "Collector"))
    await store.mark_status("parent", TaskStatus.RUNNING)
    trigger = DependencyTrigger(["parent"], store, lambda _: Task("child", "child", "Reader"))
    waiting = asyncio.create_task(trigger.wait())
    await asyncio.sleep(0)

    await store.mark_done("parent")
    trigger.notify_completed("parent")
    task = await asyncio.wait_for(waiting, timeout=1)

    assert task.id == "child"
    store.close()


async def test_event_trigger_builds_task_from_message():
    from agentos.ipc import MessageBus

    bus = MessageBus()
    trigger = EventTrigger("papers", bus, lambda message: Task("reader", str(message.payload), "Reader"))
    waiting = asyncio.create_task(trigger.wait())
    await asyncio.sleep(0)
    await bus.publish("papers", AgentMessage("m1", "papers", "Collector", 4, 1))

    assert (await asyncio.wait_for(waiting, timeout=1)).goal == "4"
    await bus.close()


async def test_timer_trigger_parses_five_field_cron_and_builds_task():
    fields = _parse_cron("*/15 8-9 * * 1-5")
    assert _matches_cron(fields, datetime(2026, 12, 1, 8, 30))
    assert not _matches_cron(fields, datetime(2026, 12, 1, 8, 31))

    times = iter([datetime(2026, 12, 1, 8, 29, 59), datetime(2026, 12, 1, 8, 30)])
    trigger = TimerTrigger(
        "*/15 8-9 * * 1-5",
        lambda: Task("timer", "timer", "Collector"),
        clock=lambda: next(times),
        sleep=lambda _: asyncio.sleep(0),
    )
    assert (await trigger.wait()).id == "timer"
