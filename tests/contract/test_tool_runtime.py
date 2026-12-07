"""契约测试：CapabilityRegistry + ToolRuntime 四步链路（契约 §3、§6）。"""

from __future__ import annotations

import json

import pytest

from agentos.capability import CapabilityRegistry, FuncTool
from agentos.permission import PermissionEngine, PolicyContext
from agentos.tool_runtime import ToolRuntime
from agentos.tools.papers import write_brief_tool
from agentos.types import AgentState, PermissionLevel, TaskStatus, ToolCall, ToolResult

from tests.mocks.mock_store import MockStore
from tests.mocks.mock_tool import EchoArgs, MockTool, SideEffectArgs


def make_state(**kw) -> AgentState:
    base = dict(
        task_id="t1",
        step=1,
        goal="g",
        messages=[],
        last_observation=None,
        status=TaskStatus.RUNNING,
        vars={},
        created_at=0.0,
        updated_at=0.0,
    )
    base.update(kw)
    return AgentState(**base)


def build(allow=True, store=None):
    reg = CapabilityRegistry()
    echo = MockTool(name="echo", args_model=EchoArgs, permission=PermissionLevel.ALLOW)
    reg.register(echo)
    policy = PolicyContext()
    perm = PermissionEngine(policy, store=store)
    rt = ToolRuntime(reg, perm, store=store)
    return reg, echo, rt


# ----------------------------------------------------------------------
# Registry
# ----------------------------------------------------------------------
def test_registry_register_get_all_and_duplicate():
    reg = CapabilityRegistry()
    t = MockTool(name="echo")
    reg.register(t)
    assert reg.get("echo") is t
    assert reg.get("missing") is None
    assert reg.all() == [t]
    with pytest.raises(ValueError):
        reg.register(MockTool(name="echo"))


def test_openai_schemas_single_source():
    reg = CapabilityRegistry()
    reg.register(MockTool(name="echo", args_model=EchoArgs))
    schemas = reg.openai_schemas()
    assert len(schemas) == 1
    fn = schemas[0]["function"]
    assert schemas[0]["type"] == "function"
    assert fn["name"] == "echo"
    expected = EchoArgs.model_json_schema()
    assert fn["parameters"]["properties"] == expected["properties"]
    assert set(fn["parameters"]["required"]) == set(expected.get("required", []))


# ----------------------------------------------------------------------
# ToolRuntime 四步
# ----------------------------------------------------------------------
async def test_unknown_tool():
    reg, echo, rt = build()
    obs = await rt.execute([ToolCall(id="1", name="nope", arguments="{}")], make_state())
    assert obs[0].kind == "error" and obs[0].error_code == "unknown_tool"
    assert echo.calls == []


async def test_invalid_args_no_side_effect():
    reg, echo, rt = build()
    obs = await rt.execute([ToolCall(id="1", name="echo", arguments='{"text": 123, "times": "x"}')], make_state())
    assert obs[0].kind == "error" and obs[0].error_code == "invalid_args"
    assert echo.calls == []
    assert echo.side_effects == []


async def test_allow_executes_tool_and_standardizes_result():
    reg, echo, rt = build()
    obs = await rt.execute([ToolCall(id="1", name="echo", arguments='{"text": "hi", "times": 2}')], make_state())
    assert obs[0].kind == "tool_result"
    assert obs[0].payload == {"echo": "hihi"}
    assert echo.calls == [{"text": "hi", "times": 2}]


async def test_deny_short_circuits_single_call_without_side_effect():
    reg = CapabilityRegistry()
    danger = MockTool(name="rm", args_model=SideEffectArgs, permission=PermissionLevel.ALLOW)
    reg.register(danger)
    perm = PermissionEngine(PolicyContext(deny_actions=["rm"]))
    rt = ToolRuntime(reg, perm)
    obs = await rt.execute([ToolCall(id="1", name="rm", arguments='{"target": "/"}')], make_state())
    assert obs[0].kind == "denied" and obs[0].error_code == "denied"
    assert danger.calls == [] and danger.side_effects == []


async def test_confirm_returns_pending_and_short_circuits_remaining_calls():
    reg = CapabilityRegistry()
    email = MockTool(name="send_email", args_model=SideEffectArgs, permission=PermissionLevel.ALLOW)
    echo = MockTool(name="echo", args_model=EchoArgs)
    reg.register(email)
    reg.register(echo)
    perm = PermissionEngine(PolicyContext(confirm_actions=["send_email"]))
    rt = ToolRuntime(reg, perm)
    st = make_state()
    obs = await rt.execute(
        [
            ToolCall(id="1", name="send_email", arguments='{"target": "a@b"}'),
            ToolCall(id="2", name="echo", arguments='{"text": "x"}'),
        ],
        st,
    )
    assert len(obs) == 1
    assert obs[0].kind == "pending"
    assert email.calls == []  # 未执行
    assert echo.calls == []  # 短路
    assert st.vars["pending_confirm"]["tool"] == "send_email"


async def test_tool_exception_becomes_tool_error():
    def boom(**kw):
        raise RuntimeError("kaboom")

    reg = CapabilityRegistry()
    reg.register(MockTool(name="echo", behavior=boom))
    rt = ToolRuntime(reg, PermissionEngine(PolicyContext()))
    obs = await rt.execute([ToolCall(id="1", name="echo", arguments='{"text": "x"}')], make_state())
    assert obs[0].kind == "error" and obs[0].error_code == "tool_error"


async def test_multiple_calls_execute_in_order():
    reg = CapabilityRegistry()
    echo = MockTool(name="echo")
    reg.register(echo)
    rt = ToolRuntime(reg, PermissionEngine(PolicyContext()))
    obs = await rt.execute(
        [
            ToolCall(id="1", name="echo", arguments='{"text": "a"}'),
            ToolCall(id="2", name="echo", arguments='{"text": "b"}'),
        ],
        make_state(),
    )
    assert [o.payload["echo"] for o in obs] == ["a", "b"]
    assert [c["text"] for c in echo.calls] == ["a", "b"]


# ----------------------------------------------------------------------
# CONFIRM 挂起 / 批准（契约 §6 + §7）
# ----------------------------------------------------------------------
async def test_confirm_sets_waiting_status_on_store():
    reg = CapabilityRegistry()
    email = MockTool(name="send_email", args_model=SideEffectArgs, permission=PermissionLevel.CONFIRM)
    reg.register(email)
    store = MockStore()
    perm = PermissionEngine(PolicyContext(confirm_actions=["send_email"]), store=store)
    rt = ToolRuntime(reg, perm, store=store)
    st = make_state()

    obs = await rt.execute([ToolCall(id="1", name="send_email", arguments='{"target": "a@b"}')], st)

    assert obs[0].kind == "pending"
    assert store.statuses["t1"] == TaskStatus.WAITING_CONFIRM
    assert email.calls == []
    assert st.vars["confirm_decision"] is None


async def test_approved_confirm_executes_tool_exactly_once():
    reg = CapabilityRegistry()
    email = MockTool(name="send_email", args_model=SideEffectArgs, permission=PermissionLevel.CONFIRM)
    reg.register(email)
    rt = ToolRuntime(reg, PermissionEngine(PolicyContext(confirm_actions=["send_email"])))
    st = make_state()
    call = ToolCall(id="1", name="send_email", arguments='{"target": "a@b"}')

    pending = await rt.execute_one(call, st)
    assert pending.kind == "pending"

    done = await rt.execute_one(call, st, approved=True, approved_args={"target": "a@b", "amount": 2})
    assert done.kind == "tool_result"
    assert email.calls == [{"target": "a@b", "amount": 2}]


# ----------------------------------------------------------------------
# write_brief 路径穿越
# ----------------------------------------------------------------------
async def test_write_brief_rejects_traversal_date_as_invalid_args(tmp_path):
    reg = CapabilityRegistry()
    reg.register(write_brief_tool)
    rt = ToolRuntime(reg, PermissionEngine(PolicyContext(workspace_allowlist=[str(tmp_path)])))
    st = make_state()
    arguments = json.dumps(
        {"date": "../../evil", "content": "x", "report_dir": str(tmp_path)}
    )

    obs = await rt.execute([ToolCall(id="1", name="write_brief", arguments=arguments)], st)

    assert obs[0].kind == "error" and obs[0].error_code == "invalid_args"
    assert not (tmp_path.parent / "evil.md").exists()


async def test_write_brief_writes_inside_workspace(tmp_path):
    reg = CapabilityRegistry()
    reg.register(write_brief_tool)
    rt = ToolRuntime(reg, PermissionEngine(PolicyContext(workspace_allowlist=[str(tmp_path)])))
    st = make_state()
    arguments = json.dumps(
        {"date": "2026-12-03", "content": "# brief", "report_dir": str(tmp_path)}
    )

    obs = await rt.execute([ToolCall(id="1", name="write_brief", arguments=arguments)], st)

    assert obs[0].kind == "tool_result"
    assert (tmp_path / "2026-12-03.md").read_text(encoding="utf-8") == "# brief"
