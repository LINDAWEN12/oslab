"""Read-only four-view console panel backed by persisted task and event data."""

from __future__ import annotations

from typing import Any


class ConsolePanel:
    def __init__(self, store: Any) -> None:
        self.store = store

    async def render(self, *, task_id: str | None = None, event_limit: int = 500) -> str:
        tasks = await self.store.all_tasks()
        if task_id is not None:
            tasks = [task for task in tasks if task.id == task_id]
        events = await self.store.events_history(task_id=task_id, limit=event_limit)
        lines: list[str] = ["Mini AgentOS — read-only panel", "", "1. Task queue / scheduler"]
        if not tasks:
            lines.append("  (no tasks)")
        for task in tasks:
            status = await self.store.get_status(task.id)
            lines.append(
                f"  {task.id} [{getattr(status, 'value', status)}] {task.agent_profile}: {task.goal}"
            )
        lines.extend(["", "2. Agent execution trace"])
        trace_types = {"task.started", "state.changed", "model.called", "tool.call", "tool.result", "task.finished"}
        trace = [event for event in events if event["type"] in trace_types]
        lines.extend(self._format_events(trace) or ["  (no execution events)"])
        lines.extend(["", "3. Tool calls / permission decisions"])
        audit_events = [
            event for event in events
            if event["type"] in {"tool.call", "tool.result", "permission.decision", "task.waiting_confirm"}
        ]
        lines.extend(self._format_events(audit_events) or ["  (no tool or permission events)"])
        lines.extend(["", "4. Snapshots"])
        for task in tasks:
            steps = await self.store.list_snapshots(task.id)
            lines.append(f"  {task.id}: steps={steps}")
        return "\n".join(lines)

    @staticmethod
    def _format_events(events: list[dict]) -> list[str]:
        return [
            f"  step={event['step']} task={event['task_id']} {event['type']} {event['data']}"
            for event in events
        ]
