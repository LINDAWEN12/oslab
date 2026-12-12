"""Agent execution loop, durable state transitions, and confirmation resume."""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from typing import Any

from agentos.events import EventBus, EventType, NULL_BUS
from agentos.types import (
    AgentState,
    FinishReason,
    LLMClient,
    Observation,
    Task,
    TaskResult,
    TaskStatus,
    ToolCall,
    new_id,
)

__all__ = ["AgentRuntime", "RuntimeConfig"]


@dataclass
class RuntimeConfig:
    max_steps: int = 20
    timeout_sec: float = 300.0
    agent_profile: str = "default"


class AgentRuntime:
    def __init__(
        self,
        model: LLMClient,
        registry: Any,
        tools: Any,
        memory: Any,
        store: Any,
        cfg: RuntimeConfig | Any | None = None,
        events: EventBus | None = None,
    ) -> None:
        self.model = model
        self.registry = registry
        self.tools = tools
        self.memory = memory
        self.store = store
        self.cfg = cfg or RuntimeConfig()
        self.events = events or NULL_BUS
        self._task_locks: dict[str, asyncio.Lock] = {}

    async def run(self, task: Task) -> TaskResult:
        async with self._lock_for(task.id):
            await self.store.enqueue(task)
            state = await self.store.restore(task.id)
            if state is None:
                state = await self.store.load(task.id)
            restored = state is not None
            if state is None:
                ts = time.time()
                state = AgentState(
                    task_id=task.id,
                    step=0,
                    goal=task.goal,
                    messages=[{"role": "user", "content": task.goal}],
                    last_observation=None,
                    status=TaskStatus.RUNNING,
                    vars={"started_at": ts, **task.payload},
                    created_at=task.created_at or ts,
                    updated_at=ts,
                    agent_profile=task.agent_profile or self._cfg("agent_profile", "default"),
                )
            elif state.status.is_terminal:
                return self._result(state)
            elif state.status == TaskStatus.WAITING_CONFIRM:
                return self._result(state)

            if not restored:
                state.status = TaskStatus.RUNNING
            else:
                state.vars.setdefault("started_at", time.time())
                state.status = TaskStatus.RUNNING
            await self.store.set_status(task.id, TaskStatus.RUNNING)
            self.events.emit(
                EventType.TASK_STARTED,
                task_id=task.id,
                agent=state.agent_profile,
                step=state.step,
                data={"restored": restored, "from_step": state.step},
            )
            return await self._run_loop(task, state)

    async def resume(
        self,
        task_id: str,
        *,
        decision: str | None = None,
        approved_args: dict | None = None,
    ) -> TaskResult:
        if decision not in (None, "approve", "reject"):
            raise ValueError("decision must be 'approve', 'reject', or None")
        async with self._lock_for(task_id):
            state = await self.store.restore(task_id)
            if state is None:
                state = await self.store.load(task_id)
            if state is None:
                raise KeyError(f"unknown task: {task_id}")
            if state.status.is_terminal:
                return self._result(state)

            pending = state.vars.get("pending_confirm")
            if pending is None:
                if state.status == TaskStatus.WAITING_CONFIRM:
                    raise ValueError(f"task {task_id} is waiting without a pending confirmation")
                task = await self._load_task(task_id, state)
                return await self._run_loop(task, state)

            if decision == "reject":
                state.vars["confirm_decision"] = "reject"
                state.vars.pop("pending_confirm", None)
                state.status = TaskStatus.FAILED
                state.error = "confirm_rejected"
                # 与 approve 对称：人工拒绝也要留审计（panel/Web 可追溯）
                if self.store is not None and hasattr(self.store, "audit"):
                    await self.store.audit(
                        id=f"confirm-reject-{pending['call_id']}",
                        task_id=task_id,
                        step=state.step,
                        tool=str(pending["tool"]),
                        args_json=json.dumps(pending.get("args") or {}, ensure_ascii=False, default=str),
                        decision="reject",
                        reason="human confirmation",
                    )
                await self._save_step(state)
                await self.store.set_status(task_id, TaskStatus.FAILED)
                self._emit_finished(state)
                return self._result(state)

            if state.vars.get("confirm_decision") == "approve":
                task = await self._load_task(task_id, state)
                return await self._run_loop(task, state)

            call = ToolCall(
                id=str(pending["call_id"]),
                name=str(pending["tool"]),
                arguments=json.dumps(pending.get("args") or {}, ensure_ascii=False),
            )
            state.status = TaskStatus.RUNNING
            await self.store.set_status(task_id, TaskStatus.RUNNING)
            obs = await self.tools.execute_one(
                call,
                state,
                approved=True,
                approved_args=approved_args if approved_args is not None else pending.get("args", {}),
            )
            if obs.kind == "denied":
                state.vars["confirm_decision"] = "reject"
                state.vars.pop("pending_confirm", None)
                state.status = TaskStatus.FAILED
                state.error = obs.message or "permission_denied"
                state.last_observation = obs
                await self._save_step(state)
                await self.store.set_status(task_id, TaskStatus.FAILED)
                self._emit_finished(state)
                return self._result(state)

            state.vars["confirm_decision"] = "approve"
            state.vars.pop("pending_confirm", None)
            state.vars["started_at"] = time.time()
            state.last_observation = obs
            state.messages.append(self._tool_message(call, obs))
            await self._save_step(state)
            task = await self._load_task(task_id, state)
            return await self._run_loop(task, state)

    async def _run_loop(self, task: Task, state: AgentState) -> TaskResult:
        try:
            while True:
                if state.step >= int(self._cfg("max_steps", 20)):
                    state.status = TaskStatus.FAILED
                    state.error = "max_steps"
                    await self._finish(state)
                    return self._result(state)

                remaining = self._remaining(state)
                if remaining <= 0:
                    state.status = TaskStatus.TIMEOUT
                    state.error = "timeout"
                    await self._finish(state)
                    return self._result(state)

                state.step += 1
                state.updated_at = time.time()
                context = await asyncio.wait_for(self.memory.build_context(state), timeout=remaining)
                schemas = self.registry.openai_schemas() if self.registry is not None else None
                response = await asyncio.wait_for(
                    self.model.chat(context.messages, tools=schemas),
                    timeout=self._remaining(state),
                )
                self._add_usage(state, response.usage)
                self.events.emit(
                    EventType.MODEL_CALLED,
                    task_id=state.task_id,
                    agent=state.agent_profile,
                    step=state.step,
                    data={"finish_reason": response.finish_reason.value, "tokens": response.usage},
                )
                if response.finish_reason == FinishReason.ERROR:
                    state.status = TaskStatus.FAILED
                    state.error = getattr(self.model, "last_error", None) or "model_error"
                    await self._finish(state)
                    return self._result(state)

                if response.tool_calls:
                    state.messages.append({
                        "role": "assistant",
                        "content": response.content,
                        "tool_calls": [call.to_openai() for call in response.tool_calls],
                    })
                    observations = await asyncio.wait_for(
                        self.tools.execute(response.tool_calls, state),
                        timeout=self._remaining(state),
                    )
                    for call, obs in zip(response.tool_calls, observations):
                        state.messages.append(self._tool_message(call, obs))
                    state.last_observation = observations[-1] if observations else Observation(
                        kind="error", error_code="empty_tool_result", message="tool runtime returned no observations"
                    )
                    if any(obs.kind == "pending" for obs in observations):
                        state.status = TaskStatus.WAITING_CONFIRM
                        await self.store.set_status(state.task_id, TaskStatus.WAITING_CONFIRM)
                        await self._save_step(state)
                        self._emit_finished(state)
                        return self._result(state)
                    state.status = TaskStatus.RUNNING
                    await self._save_step(state)
                else:
                    state.answer = response.content or ""
                    state.messages.append({"role": "assistant", "content": state.answer})
                    state.last_observation = Observation(kind="final_answer", payload=state.answer)
                    state.status = TaskStatus.DONE
                    await self._finish(state)
                    return self._result(state)

                if self._remaining(state) <= 0:
                    state.status = TaskStatus.TIMEOUT
                    state.error = "timeout"
                    await self._finish(state)
                    return self._result(state)
        except asyncio.TimeoutError:
            state.status = TaskStatus.TIMEOUT
            state.error = "timeout"
            await self._finish(state)
            return self._result(state)
        except Exception as exc:
            state.status = TaskStatus.FAILED
            state.error = f"{type(exc).__name__}: {exc}"
            self.events.emit(
                EventType.RUNTIME_ERROR,
                task_id=state.task_id,
                agent=state.agent_profile,
                step=state.step,
                data={"error": state.error, "step": state.step},
            )
            await self._finish(state)
            return self._result(state)

    async def _finish(self, state: AgentState) -> None:
        await self._save_step(state)
        await self.store.set_status(state.task_id, state.status)
        self._emit_finished(state)

    async def _save_step(self, state: AgentState) -> None:
        state.updated_at = time.time()
        await self.store.save(state)
        await self.store.checkpoint(state.task_id, state.step)
        self.events.emit(
            EventType.STATE_CHANGED,
            task_id=state.task_id,
            agent=state.agent_profile,
            step=state.step,
            data={"step": state.step, "changed_keys": ["messages", "last_observation", "status"]},
        )

    def _emit_finished(self, state: AgentState) -> None:
        self.events.emit(
            EventType.TASK_FINISHED,
            task_id=state.task_id,
            agent=state.agent_profile,
            step=state.step,
            data={
                "status": state.status.value,
                "steps": state.step,
                "tokens": state.usage,
                "error": state.error,
            },
        )

    def _result(self, state: AgentState) -> TaskResult:
        return TaskResult(
            task_id=state.task_id,
            status=state.status,
            answer=state.answer,
            steps=state.step,
            usage=dict(state.usage),
            error=state.error,
        )

    def _remaining(self, state: AgentState) -> float:
        timeout = float(self._cfg("timeout_sec", 300.0))
        started = float(state.vars.setdefault("started_at", time.time()))
        return timeout - (time.time() - started)

    def _cfg(self, name: str, default: Any) -> Any:
        if isinstance(self.cfg, dict):
            return self.cfg.get(name, default)
        return getattr(self.cfg, name, default)

    def _add_usage(self, state: AgentState, usage: dict[str, int]) -> None:
        for key, value in usage.items():
            state.usage[key] = state.usage.get(key, 0) + int(value or 0)

    def _tool_message(self, call: ToolCall, obs: Observation) -> dict:
        return {
            "role": "tool",
            "tool_call_id": call.id,
            "name": call.name,
            "content": json.dumps(obs.to_dict(), ensure_ascii=False, default=str),
        }

    async def _load_task(self, task_id: str, state: AgentState) -> Task:
        task = await self.store.get_task(task_id) if hasattr(self.store, "get_task") else None
        if task is not None:
            return task
        return Task(
            id=task_id,
            goal=state.goal,
            agent_profile=state.agent_profile,
            created_at=state.created_at,
        )

    def _lock_for(self, task_id: str) -> asyncio.Lock:
        return self._task_locks.setdefault(task_id, asyncio.Lock())
