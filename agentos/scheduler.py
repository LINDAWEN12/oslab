"""Task triggers and bounded-concurrency Scheduler."""

from __future__ import annotations

import asyncio
import inspect
from datetime import datetime, timedelta
from typing import Any, Callable

from agentos.events import EventBus, EventType, NULL_BUS
from agentos.types import Task, TaskResult, TaskStatus

__all__ = [
    "TimerTrigger",
    "EventTrigger",
    "DependencyTrigger",
    "Scheduler",
]


async def _make_task(factory: Callable[..., Any], value: Any = None) -> Task:
    try:
        signature = inspect.signature(factory)
        accepts_value = bool(signature.parameters)
    except (TypeError, ValueError):
        accepts_value = value is not None
    result = factory(value) if accepts_value else factory()
    if inspect.isawaitable(result):
        result = await result
    if not isinstance(result, Task):
        raise TypeError("trigger task_factory must return Task")
    return result


class TimerTrigger:
    """Five-field cron trigger with minute precision."""

    def __init__(
        self,
        cron: str,
        task_factory: Callable[..., Any],
        *,
        clock: Callable[[], datetime] = datetime.now,
        sleep: Callable[[float], Any] = asyncio.sleep,
    ) -> None:
        self.cron = cron
        self._fields = _parse_cron(cron)
        self.task_factory = task_factory
        self.clock = clock
        self.sleep = sleep

    async def wait(self) -> Task:
        while True:
            now = self.clock()
            next_minute = now.replace(second=0, microsecond=0) + timedelta(minutes=1)
            await self.sleep(max(0.0, (next_minute - now).total_seconds()))
            current = self.clock()
            if _matches_cron(self._fields, current):
                return await _make_task(self.task_factory, current)


class EventTrigger:
    def __init__(self, topic: str, bus: Any, task_factory: Callable[..., Any]) -> None:
        self.topic = topic
        self.bus = bus
        self.task_factory = task_factory
        self._messages = bus.subscribe(topic).__aiter__()

    async def wait(self) -> Task:
        message = await anext(self._messages)
        return await _make_task(self.task_factory, message)


class DependencyTrigger:
    """Wait for dependency completions using callbacks, not polling."""

    def __init__(
        self,
        dep_ids: list[str],
        store: Any,
        task_factory: Callable[..., Any],
    ) -> None:
        if not dep_ids:
            raise ValueError("DependencyTrigger requires at least one dependency")
        self.dep_ids = tuple(dict.fromkeys(dep_ids))
        self.store = store
        self.task_factory = task_factory
        self._changed = asyncio.Event()
        self._changed.set()

    def notify_completed(self, task_id: str) -> None:
        if task_id in self.dep_ids:
            self._changed.set()

    async def wait(self) -> Task:
        while True:
            if await self._all_done():
                return await _make_task(self.task_factory, list(self.dep_ids))
            self._changed.clear()
            if await self._all_done():
                return await _make_task(self.task_factory, list(self.dep_ids))
            await self._changed.wait()

    async def _all_done(self) -> bool:
        for task_id in self.dep_ids:
            status = await self.store.get_status(task_id)
            if status != TaskStatus.DONE:
                return False
        return True


class Scheduler:
    def __init__(
        self,
        store: Any,
        *,
        events: EventBus | None = None,
        triggers: list[Any] | None = None,
    ) -> None:
        self.store = store
        self.events = events or NULL_BUS
        self.triggers = list(triggers or [])
        self._submitted: dict[str, Task] = {}
        self._runtime_cursor = 0
        self._activated: set[str] = set()

    def submit(self, task: Task) -> None:
        if task.id in self._submitted:
            raise ValueError(f"task already submitted: {task.id}")
        self._submitted[task.id] = task
        self.events.emit(
            EventType.TASK_ENQUEUED,
            task_id=task.id,
            agent=task.agent_profile,
            data={"goal": task.goal, "profile": task.agent_profile, "trigger": task.trigger},
        )

    async def dispatch(
        self,
        runtimes: list[Any],
        max_concurrency: int = 4,
    ) -> list[TaskResult]:
        if not runtimes:
            raise ValueError("at least one AgentRuntime is required")
        if max_concurrency < 1:
            raise ValueError("max_concurrency must be positive")

        for task in self._submitted.values():
            await self.store.enqueue(task)
        self._submitted.clear()

        semaphore = asyncio.Semaphore(max_concurrency)
        results: list[TaskResult] = []
        seen: set[str] = set()

        while True:
            candidates = await self.store.pending_tasks()
            candidates = [task for task in candidates if task.id not in seen]
            ready = [task for task in candidates if await self._dependencies_done(task)]
            if not ready:
                break

            async def execute(task: Task) -> TaskResult:
                async with semaphore:
                    runtime = self._select_runtime(runtimes, task)
                    if task.id in self._activated:
                        self._activated.remove(task.id)
                    else:
                        reason = "dependency" if task.depends_on else task.trigger.get("type", "submit")
                        self.events.emit(
                            EventType.TASK_ACTIVATED,
                            task_id=task.id,
                            agent=task.agent_profile,
                            data={"reason": reason},
                        )
                    return await runtime.run(task)

            batch_results = await asyncio.gather(*(execute(task) for task in ready))
            for task, result in zip(ready, batch_results):
                seen.add(task.id)
                results.append(result)
                if result.status == TaskStatus.DONE:
                    await self.store.mark_done(task.id)
                    await self.activate_dependents(task.id)
                elif result.status in (TaskStatus.FAILED, TaskStatus.TIMEOUT):
                    await self.store.mark_status(task.id, result.status)
        return results

    async def activate_dependents(self, done_task_id: str) -> list[Task]:
        tasks = await self.store.all_tasks()
        activated: list[Task] = []
        for task in tasks:
            if not task.depends_on or done_task_id not in task.depends_on:
                continue
            if await self.store.get_status(task.id) != TaskStatus.PENDING:
                continue
            if not await self._dependencies_done(task):
                continue
            activated.append(task)
            self._activated.add(task.id)
            self.events.emit(
                EventType.TASK_ACTIVATED,
                task_id=task.id,
                agent=task.agent_profile,
                data={"reason": "dependency", "depends_on": task.depends_on},
            )
        return activated

    async def collect_triggers(self) -> list[Task]:
        """Wait for each registered trigger once and enqueue its produced task."""
        tasks = await asyncio.gather(*(trigger.wait() for trigger in self.triggers))
        for task in tasks:
            self.submit(task)
        return tasks

    async def _dependencies_done(self, task: Task) -> bool:
        for dependency in task.depends_on:
            if await self.store.get_status(dependency) != TaskStatus.DONE:
                return False
        return True

    def _select_runtime(self, runtimes: list[Any], task: Task) -> Any:
        for runtime in runtimes:
            profile = getattr(runtime, "agent_profile", None)
            if profile is None:
                profile = getattr(getattr(runtime, "cfg", None), "agent_profile", None)
            if profile == task.agent_profile:
                return runtime
        runtime = runtimes[self._runtime_cursor % len(runtimes)]
        self._runtime_cursor += 1
        return runtime


def _parse_cron(expression: str) -> tuple[set[int], set[int], set[int], set[int], set[int]]:
    parts = expression.split()
    if len(parts) != 5:
        raise ValueError("cron expression must contain 5 fields: minute hour day month weekday")
    bounds = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 6))
    return tuple(
        _parse_field(part, low, high) for part, (low, high) in zip(parts, bounds)
    )  # type: ignore[return-value]


def _parse_field(value: str, low: int, high: int) -> set[int]:
    result: set[int] = set()
    for part in value.split(","):
        if part == "*":
            result.update(range(low, high + 1))
            continue
        base, slash, step_text = part.partition("/")
        step = int(step_text) if slash else 1
        if step < 1:
            raise ValueError("cron step must be positive")
        if base == "*":
            start, end = low, high
        elif "-" in base:
            start_text, end_text = base.split("-", 1)
            start, end = int(start_text), int(end_text)
        else:
            start = end = int(base)
        if start < low or end > high or start > end:
            raise ValueError(f"cron field value out of range: {part}")
        result.update(range(start, end + 1, step))
    return result


def _matches_cron(
    fields: tuple[set[int], set[int], set[int], set[int], set[int]],
    value: datetime,
) -> bool:
    minute, hour, day, month, weekday = fields
    cron_weekday = (value.weekday() + 1) % 7
    return (
        value.minute in minute
        and value.hour in hour
        and value.day in day
        and value.month in month
        and cron_weekday in weekday
    )
