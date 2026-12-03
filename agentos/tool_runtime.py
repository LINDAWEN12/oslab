"""ToolRuntime：工具调用中间件（契约 §6，固定四步）。

执行链路（契约级）::

    1. registry.get(name)                      → unknown_tool
    2. args_model.model_validate_json(args)    → invalid_args（不产生副作用）
    3. permission.check(tool, args, state)     → deny / confirm(pending 短路)
    4. await tool(**args.model_dump())         → tool_result / tool_error

一次 execute 处理多个 call 时按顺序执行，遇 ``pending`` 立即短路返回。
"""

from __future__ import annotations

import json
import time
from typing import Any, Iterable

from pydantic import ValidationError

from agentos.events import EventBus, EventType, NULL_BUS
from agentos.types import AgentState, Observation, PermissionLevel, TaskStatus, ToolCall, ToolResult

__all__ = ["ToolRuntime"]


class ToolRuntime:
    def __init__(
        self,
        registry: Any,
        permission: Any,
        *,
        store: Any | None = None,
        events: EventBus | None = None,
    ) -> None:
        self.registry = registry
        self.permission = permission
        self.store = store
        self.events = events or NULL_BUS

    # ------------------------------------------------------------------
    async def execute(self, calls: list[ToolCall], state: AgentState) -> list[Observation]:
        out: list[Observation] = []
        for call in calls:
            obs = await self.execute_one(call, state)
            out.append(obs)
            if obs.kind == "pending":
                break  # 短路：其余 call 不再执行
        return out

    async def execute_one(
        self,
        call: ToolCall,
        state: AgentState,
        *,
        approved: bool = False,
        approved_args: dict[str, Any] | None = None,
    ) -> Observation:
        # 1. 查工具
        tool = self.registry.get(call.name)
        if tool is None:
            self.events.emit(
                EventType.TOOL_RESULT,
                task_id=state.task_id,
                step=state.step,
                data={"name": call.name, "ok": False, "error_code": "unknown_tool"},
            )
            return Observation(kind="error", error_code="unknown_tool", message=f"unknown tool: {call.name}")

        self.events.emit(
            EventType.TOOL_CALL,
            task_id=state.task_id,
            step=state.step,
            data={"name": call.name, "args": call.arguments},
        )

        # 2. 参数校验（单一来源：args_model）
        try:
            args = (
                tool.args_model.model_validate(approved_args)
                if approved_args is not None
                else tool.args_model.model_validate_json(call.arguments)
            )
        except (ValidationError, ValueError, json.JSONDecodeError) as exc:
            self.events.emit(
                EventType.TOOL_RESULT,
                task_id=state.task_id,
                step=state.step,
                data={"name": call.name, "ok": False, "error_code": "invalid_args"},
            )
            return Observation(kind="error", error_code="invalid_args", message=str(exc))

        # 3. 权限
        decision = await self.permission.check(tool, args, state)
        if isinstance(decision, str):
            decision = PermissionLevel(decision)

        if decision == PermissionLevel.DENY:
            self.events.emit(
                EventType.TOOL_RESULT,
                task_id=state.task_id,
                step=state.step,
                data={"name": call.name, "ok": False, "error_code": "denied"},
            )
            return Observation(kind="denied", error_code="denied", message=f"permission denied: {call.name}")

        if decision == PermissionLevel.CONFIRM and not approved:
            await self._suspend(call, args, state)
            return Observation(
                kind="pending",
                payload={"call_id": call.id, "tool": call.name, "args": args.model_dump()},
                error_code="waiting_confirm",
                message=f"waiting for human confirmation: {call.name}",
            )

        if approved and decision == PermissionLevel.CONFIRM:
            await self._record_approval(call, args, state)

        # 4. 调用
        try:
            result = await tool(**args.model_dump())
        except Exception as exc:  # 工具抛错标准化
            self.events.emit(
                EventType.TOOL_RESULT,
                task_id=state.task_id,
                step=state.step,
                data={"name": call.name, "ok": False, "error_code": "tool_error"},
            )
            return Observation(kind="error", error_code="tool_error", message=str(exc))

        if isinstance(result, ToolResult):
            ok, payload, err = result.ok, result.data, result.error
        elif isinstance(result, dict):
            ok, payload, err = bool(result.get("ok", True)), result.get("data", result), result.get("error")
        else:
            ok, payload, err = True, result, None

        self.events.emit(
            EventType.TOOL_RESULT,
            task_id=state.task_id,
            step=state.step,
            data={"name": call.name, "ok": bool(ok), "error_code": None if ok else "tool_error"},
        )
        if not ok:
            return Observation(kind="error", error_code="tool_error", payload=payload, message=err)
        return Observation(kind="tool_result", payload=payload)

    # ------------------------------------------------------------------
    async def _suspend(self, call: ToolCall, args: Any, state: AgentState) -> None:
        """CONFIRM 分支：持久化待确认调用并置 WAITING_CONFIRM。"""
        state.vars["pending_confirm"] = {
            "call_id": call.id,
            "tool": call.name,
            "args": args.model_dump(),
            "step": state.step,
            "permission": PermissionLevel.CONFIRM.value,
            "created_at": time.time(),
        }
        state.vars.setdefault("confirm_decision", None)
        # 契约 §6：CONFIRM 分支由 ToolRuntime 置 WAITING_CONFIRM（Runtime 随后落库并返回）
        if self.store is not None and hasattr(self.store, "set_status"):
            await self.store.set_status(state.task_id, TaskStatus.WAITING_CONFIRM)
        self.events.emit(
            EventType.TASK_WAITING_CONFIRM,
            task_id=state.task_id,
            step=state.step,
            data={"tool": call.name, "args": args.model_dump(), "call_id": call.id},
        )

    async def _record_approval(self, call: ToolCall, args: Any, state: AgentState) -> None:
        if self.store is not None and hasattr(self.store, "audit"):
            await self.store.audit(
                id=f"confirm-{call.id}",
                task_id=state.task_id,
                step=state.step,
                tool=call.name,
                args_json=json.dumps(args.model_dump(), ensure_ascii=False, default=str),
                decision="approve",
                reason="human confirmation",
            )
        self.events.emit(
            EventType.PERMISSION_DECISION,
            task_id=state.task_id,
            step=state.step,
            data={"tool": call.name, "decision": "approve", "reason": "human confirmation"},
        )
