"""契约测试：公共类型（``agentos/types.py``）可构造、枚举值稳定。"""

from __future__ import annotations

import dataclasses

import pytest

from agentos import types as T


def test_task_status_values_stable():
    assert [s.value for s in T.TaskStatus] == [
        "pending",
        "running",
        "waiting_confirm",
        "done",
        "failed",
        "timeout",
    ]
    assert T.TaskStatus.DONE.is_terminal and T.TaskStatus.TIMEOUT.is_terminal
    assert not T.TaskStatus.RUNNING.is_terminal


def test_permission_and_finish_reason_values_stable():
    assert [p.value for p in T.PermissionLevel] == ["allow", "confirm", "deny"]
    assert [f.value for f in T.FinishReason] == ["stop", "tool_calls", "length", "error"]


def test_tool_call_and_observation_construct():
    c = T.ToolCall(id="1", name="read_file", arguments='{"path": "a.txt"}')
    assert c.to_openai()["function"]["name"] == "read_file"
    o = T.Observation(kind="tool_result", payload=[{"ok": True}])
    assert o.error_code is None
    assert T.Observation.from_dict(o.to_dict()) == o


def test_llm_response_usage_default():
    r = T.LLMResponse(content="hi", tool_calls=[], finish_reason=T.FinishReason.STOP)
    assert r.usage == {}


def test_task_result_to_dict():
    tr = T.TaskResult(task_id="t1", status=T.TaskStatus.DONE, answer="ok", steps=2, usage={"total": 30})
    d = tr.to_dict()
    assert d["status"] == "done"
    assert d["usage"]["total"] == 30


def test_task_defaults():
    t = T.Task(id="t1", goal="g", agent_profile="Reader")
    assert t.created_at > 0
    assert t.depends_on == [] and t.trigger == {} and t.payload == {}


def test_agent_state_roundtrip():
    st = T.AgentState(
        task_id="t1",
        step=3,
        goal="goal",
        messages=[{"role": "system", "content": "s"}],
        last_observation=T.Observation(kind="tool_result", payload={"a": 1}),
        status=T.TaskStatus.RUNNING,
        vars={"x": 1},
        created_at=1.0,
        updated_at=2.0,
        usage={"total": 42},
    )
    back = T.AgentState.from_dict(st.to_dict())
    assert back == st


def test_memory_item_and_message_and_event():
    mi = T.MemoryItem(id="m1", text="hello", kind="working")
    assert mi.meta == {}
    msg = T.AgentMessage(id="m", topic="papers", sender="Collector", payload={"n": 1}, ts=1.0)
    assert msg.to_dict()["topic"] == "papers"
    ev = T.Event(id="e", ts=1.0, type="task.started", task_id="t1", step=0)
    assert ev.to_dict()["data"] == {}


def test_new_id_and_now():
    a, b = T.new_id(), T.new_id()
    assert a != b and len(a) == 32
    assert T.now() > 0


def test_protocols_are_runtime_checkable():
    class Fake:
        async def chat(self, messages, tools=None):
            return T.LLMResponse(content="", tool_calls=[], finish_reason=T.FinishReason.STOP)

    assert isinstance(Fake(), T.LLMClient)
