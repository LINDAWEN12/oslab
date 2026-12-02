from __future__ import annotations

import json

from agentos.capability import CapabilityRegistry
from agentos.memory import Memory
from agentos.permission import PermissionEngine, PolicyContext
from agentos.runtime import AgentRuntime, RuntimeConfig
from agentos.tool_runtime import ToolRuntime
from agentos.types import PermissionLevel, Task, TaskStatus
from tests.mocks.mock_llm import MockLLM, answer, tool_call, tool_calls
from tests.mocks.mock_store import MockStore
from tests.mocks.mock_tool import EchoArgs, MockTool, SideEffectArgs


def build_runtime(llm, store=None, *, tools=None, policy=None, max_steps=5):
    state_store = store or MockStore()
    registry = CapabilityRegistry()
    for tool in tools or []:
        registry.register(tool)
    permission = PermissionEngine(policy or PolicyContext(), store=state_store)
    tool_runtime = ToolRuntime(registry, permission, store=state_store)
    runtime = AgentRuntime(
        llm,
        registry,
        tool_runtime,
        Memory(store=state_store),
        state_store,
        RuntimeConfig(max_steps=max_steps, timeout_sec=10),
    )
    return runtime, state_store


async def test_runtime_runs_final_answer_and_persists_terminal_state():
    llm = MockLLM([answer("完成")])
    runtime, store = build_runtime(llm)

    result = await runtime.run(Task(id="final", goal="测试目标", agent_profile="Reader"))

    assert result.status is TaskStatus.DONE
    assert result.answer == "完成"
    assert result.steps == 1
    assert result.usage["total"] == 15
    assert (await store.restore("final")).status is TaskStatus.DONE


async def test_runtime_executes_tool_then_returns_final_answer():
    echo = MockTool(name="echo", args_model=EchoArgs)
    llm = MockLLM([
        tool_calls(tool_call("echo", json.dumps({"text": "hello"}))),
        answer("工具已调用"),
    ])
    runtime, _ = build_runtime(llm, tools=[echo])

    result = await runtime.run(Task(id="tool", goal="调用 echo", agent_profile="Reader"))

    assert result.status is TaskStatus.DONE
    assert result.steps == 2
    assert echo.calls == [{"text": "hello", "times": 1}]


async def test_runtime_resumes_confirmed_call_once():
    email = MockTool(name="send_email", args_model=SideEffectArgs)
    llm = MockLLM([
        tool_calls(tool_call("send_email", json.dumps({"target": "user@example.test"}), id="mail-1")),
        answer("邮件已发送"),
    ])
    runtime, store = build_runtime(
        llm,
        tools=[email],
        policy=PolicyContext(confirm_actions=["send_email"]),
    )
    task = Task(id="confirm", goal="发送邮件", agent_profile="Writer")

    waiting = await runtime.run(task)
    assert waiting.status is TaskStatus.WAITING_CONFIRM
    assert email.calls == []

    completed = await runtime.resume("confirm", decision="approve")
    repeated = await runtime.resume("confirm", decision="approve")

    assert completed.status is TaskStatus.DONE
    assert repeated.status is TaskStatus.DONE
    assert email.calls == [{"target": "user@example.test", "amount": 1}]
    assert (await store.restore("confirm")).vars["confirm_decision"] == "approve"


async def test_runtime_rejects_confirmation_without_side_effect():
    email = MockTool(name="send_email", args_model=SideEffectArgs)
    llm = MockLLM([tool_calls(tool_call("send_email", '{"target":"x"}', id="mail-2"))])
    runtime, _ = build_runtime(
        llm,
        tools=[email],
        policy=PolicyContext(confirm_actions=["send_email"]),
    )

    await runtime.run(Task(id="reject", goal="发送邮件", agent_profile="Writer"))
    result = await runtime.resume("reject", decision="reject")

    assert result.status is TaskStatus.FAILED
    assert result.error == "confirm_rejected"
    assert email.calls == []


async def test_runtime_stops_at_max_steps():
    echo = MockTool(name="echo", args_model=EchoArgs, permission=PermissionLevel.ALLOW)
    llm = MockLLM([tool_calls(tool_call("echo", '{"text":"again"}'))])
    runtime, _ = build_runtime(llm, tools=[echo], max_steps=1)

    result = await runtime.run(Task(id="limit", goal="循环", agent_profile="Reader"))

    assert result.status is TaskStatus.FAILED
    assert result.error == "max_steps"
    assert result.steps == 1
