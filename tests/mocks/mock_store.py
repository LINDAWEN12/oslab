"""内存版 StateStore mock（不落盘，用于 Runtime 自测）。"""

from __future__ import annotations

import copy
from typing import Any, Callable

from agentos.types import AgentState, Task, TaskStatus


class MockStore:
    def __init__(self) -> None:
        self.states: dict[str, AgentState] = {}
        self.snapshots: dict[str, dict[int, AgentState]] = {}
        self.tasks: dict[str, Task] = {}
        self.statuses: dict[str, TaskStatus] = {}
        self.kv: dict[str, Any] = {}
        self.history_log: dict[str, list[dict]] = {}
        self.marked_done: list[str] = []

    # ---- 状态 ----
    async def save(self, state: AgentState) -> None:
        self.states[state.task_id] = copy.deepcopy(state)
        self.statuses[state.task_id] = state.status
        hist = self.history_log.setdefault(state.task_id, [])
        hist.append({"step": state.step, "saved": True})

    async def load(self, task_id: str) -> AgentState | None:
        s = self.states.get(task_id)
        return copy.deepcopy(s) if s else None

    async def checkpoint(self, task_id: str, step: int) -> None:
        st = self.states.get(task_id)
        if st is None:
            return
        self.snapshots.setdefault(task_id, {})[step] = copy.deepcopy(st)

    async def restore(self, task_id: str, step: int | None = None) -> AgentState | None:
        snaps = self.snapshots.get(task_id) or {}
        if not snaps:
            for k in sorted(snaps):
                return copy.deepcopy(snaps[k])
            st = self.states.get(task_id)
            return copy.deepcopy(st) if st else None
        if step is None:
            step = max(snaps)
        elif step not in snaps:
            candidates = [k for k in snaps if k <= step]
            if not candidates:
                return None
            step = max(candidates)
        return copy.deepcopy(snaps[step])

    async def history(self, task_id: str) -> list[dict]:
        return list(self.history_log.get(task_id, []))

    async def set_status(self, task_id: str, status: TaskStatus) -> None:
        self.statuses[task_id] = status
        if task_id in self.states:
            self.states[task_id].status = status

    # ---- 任务 ----
    async def enqueue(self, task: Task) -> None:
        self.tasks[task.id] = task
        self.statuses.setdefault(task.id, TaskStatus.PENDING)

    async def pending_tasks(self) -> list[Task]:
        return [t for tid, t in self.tasks.items() if self.statuses.get(tid) == TaskStatus.PENDING]

    async def mark_done(self, task_id: str) -> None:
        self.marked_done.append(task_id)
        self.statuses[task_id] = TaskStatus.DONE

    # ---- KV ----
    async def kv_get(self, key: str) -> Any:
        return copy.deepcopy(self.kv.get(key))

    async def kv_set(self, key: str, val: Any) -> None:
        self.kv[key] = copy.deepcopy(val)

    async def kv_update(self, key: str, fn: Callable[[Any], Any]) -> Any:
        new = fn(copy.deepcopy(self.kv.get(key)))
        self.kv[key] = copy.deepcopy(new)
        return new
