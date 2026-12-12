from __future__ import annotations

import asyncio

import pytest

from agentos.capability import CapabilityRegistry
from agentos.memory import Memory
from agentos.permission import PermissionEngine, PolicyContext
from agentos.runtime import AgentRuntime, RuntimeConfig
from agentos.store import StateStore
from agentos.tool_runtime import ToolRuntime
from agentos.types import FinishReason, LLMResponse, Task, TaskStatus
from tests.mocks.mock_llm import answer, tool_call, tool_calls
from tests.mocks.mock_tool import EchoArgs, MockTool


class InterruptAfterFirstObservation:
    def __init__(self) -> None:
        self.calls = 0
        self.waiting = asyncio.Event()

    async def chat(self, messages, tools=None):
        self.calls += 1
        if self.calls == 1:
            return tool_calls(tool_call("echo", '{"text":"checkpoint"}', id="checkpoint-call"))
        self.waiting.set()
        await asyncio.Event().wait()
        raise AssertionError("unreachable")


def make_runtime(store, model, echo):
    registry = CapabilityRegistry()
    registry.register(echo)
    permission = PermissionEngine(PolicyContext(), store=store)
    tools = ToolRuntime(registry, permission, store=store)
    return AgentRuntime(
        model,
        registry,
        tools,
        Memory(store=store),
        store,
        RuntimeConfig(max_steps=5, timeout_sec=30),
    )


async def test_interrupted_runtime_resumes_from_last_durable_step(tmp_path):
    task = Task(id="resume-e2e", goal="用 echo 工具", agent_profile="Reader")
    store = StateStore(tmp_path / "resume.sqlite", wal=False)
    echo = MockTool(name="echo", args_model=EchoArgs)
    interrupted_model = InterruptAfterFirstObservation()
    runtime = make_runtime(store, interrupted_model, echo)

    running = asyncio.create_task(runtime.run(task))
    await asyncio.wait_for(interrupted_model.waiting.wait(), timeout=2)
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running

    checkpoint = await store.restore(task.id)
    assert checkpoint is not None
    assert checkpoint.step == 1

    resumed = make_runtime(store, _FinalModel(), echo)
    result = await resumed.run(task)

    assert result.status is TaskStatus.DONE
    assert result.steps == 2
    assert result.answer == "recovered"
    assert echo.calls == [{"text": "checkpoint", "times": 1}]
    store.close()


class _FinalModel:
    async def chat(self, messages, tools=None) -> LLMResponse:
        return answer("recovered")


async def test_confirmation_survives_database_reopen_and_executes_once(tmp_path):
    from agentos.types import PermissionLevel
    from tests.mocks.mock_tool import SideEffectArgs

    db_path = tmp_path / "confirm.sqlite"
    task = Task(id="confirm-e2e", goal="send email", agent_profile="Writer")
    email = MockTool(name="send_email", args_model=SideEffectArgs, permission=PermissionLevel.CONFIRM)
    store = StateStore(db_path, wal=False)
    first = make_runtime(
        store,
        _OneToolModel("send_email", '{"target":"user@example.test"}'),
        email,
    )

    waiting = await first.run(task)
    assert waiting.status is TaskStatus.WAITING_CONFIRM
    store.close()

    reopened_store = StateStore(db_path, wal=False)
    second = make_runtime(reopened_store, _FinalModel(), email)
    completed = await second.resume(task.id, decision="approve")
    repeated = await second.resume(task.id, decision="approve")

    assert completed.status is TaskStatus.DONE
    assert repeated.status is TaskStatus.DONE
    assert email.calls == [{"target": "user@example.test", "amount": 1}]
    reopened_store.close()


async def test_confirmation_reject_is_terminal_without_side_effect(tmp_path):
    from agentos.types import PermissionLevel
    from tests.mocks.mock_tool import SideEffectArgs

    task = Task(id="reject-e2e", goal="send email", agent_profile="Writer")
    email = MockTool(name="send_email", args_model=SideEffectArgs, permission=PermissionLevel.CONFIRM)
    store = StateStore(tmp_path / "reject.sqlite", wal=False)
    runtime = make_runtime(
        store,
        _OneToolModel("send_email", '{"target":"user@example.test"}'),
        email,
    )

    waiting = await runtime.run(task)
    assert waiting.status is TaskStatus.WAITING_CONFIRM

    rejected = await runtime.resume(task.id, decision="reject")
    repeated = await runtime.resume(task.id, decision="reject")

    assert rejected.status is TaskStatus.FAILED
    assert rejected.error == "confirm_rejected"
    assert repeated.status is TaskStatus.FAILED  # 终态幂等，不重复副作用
    assert email.calls == []
    audit = await store.audit_log(task.id)
    assert audit[-1]["decision"] == "reject"
    assert audit[-1]["tool"] == "send_email"
    store.close()


async def test_approved_args_override_pending_arguments(tmp_path):
    from agentos.types import PermissionLevel
    from tests.mocks.mock_tool import SideEffectArgs

    task = Task(id="override-e2e", goal="send email", agent_profile="Writer")
    email = MockTool(name="send_email", args_model=SideEffectArgs, permission=PermissionLevel.CONFIRM)
    store = StateStore(tmp_path / "override.sqlite", wal=False)
    runtime = make_runtime(
        store,
        _OneToolModel("send_email", '{"target":"user@example.test"}'),
        email,
    )

    waiting = await runtime.run(task)
    assert waiting.status is TaskStatus.WAITING_CONFIRM

    done = await runtime.resume(
        task.id,
        decision="approve",
        approved_args={"target": "override@example.test", "amount": 2},
    )

    assert done.status is TaskStatus.DONE
    assert email.calls == [{"target": "override@example.test", "amount": 2}]
    store.close()


class _OneToolModel:
    def __init__(self, name: str, arguments: str) -> None:
        self.name = name
        self.arguments = arguments
        self.called = False

    async def chat(self, messages, tools=None) -> LLMResponse:
        if not self.called:
            self.called = True
            return tool_calls(tool_call(self.name, self.arguments, id="persisted-call"))
        return answer("done")
