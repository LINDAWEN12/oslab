"""契约测试：PermissionEngine 三态决策与审计（契约 §6 / 设计文档 §3.9）。"""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import BaseModel

from agentos.permission import PermissionEngine, PolicyContext, is_within
from agentos.tools import delete_data_tool, read_file_tool, send_email_tool, write_file_tool, write_brief_tool
from agentos.tools.delete_data import DeleteDataArgs
from agentos.tools.read_file import ReadFileArgs
from agentos.tools.send_email import SendEmailArgs
from agentos.tools.write_file import WriteFileArgs
from agentos.tools.papers import WriteBriefArgs
from agentos.tools.search import SearchArxivArgs, search_arxiv_tool
from agentos.events import EventBus, EventType
from agentos.types import AgentState, PermissionLevel, TaskStatus
from tests.mocks.mock_tool import MockTool


def make_state(step=0) -> AgentState:
    return AgentState(
        task_id="t1",
        step=step,
        goal="g",
        messages=[],
        last_observation=None,
        status=TaskStatus.RUNNING,
        vars={},
        created_at=0.0,
        updated_at=0.0,
    )


@pytest.fixture
def workspace(tmp_path):
    return tmp_path / "workspace"


def engine(workspace, **kw):
    policy = PolicyContext(
        workspace_allowlist=[str(workspace)],
        domain_allowlist=["export.arxiv.org", "arxiv.org"],
        **kw,
    )
    return PermissionEngine(policy)


async def test_read_file_inside_workspace_is_allow(workspace):
    e = engine(workspace)
    d = await e.check(read_file_tool, ReadFileArgs(path=str(workspace / "a.txt")), make_state())
    assert d is PermissionLevel.ALLOW


async def test_write_file_outside_workspace_is_deny(workspace):
    e = engine(workspace)
    d = await e.check(write_file_tool, WriteFileArgs(path="/etc/passwd", content="x"), make_state())
    assert d is PermissionLevel.DENY


async def test_write_file_inside_workspace_is_allow(workspace):
    e = engine(workspace)
    d = await e.check(write_file_tool, WriteFileArgs(path=str(workspace / "r.md"), content="x"), make_state())
    assert d is PermissionLevel.ALLOW


async def test_path_traversal_is_denied(workspace):
    e = engine(workspace)
    d = await e.check(write_file_tool, WriteFileArgs(path=str(workspace / ".." / "evil.txt"), content="x"), make_state())
    assert d is PermissionLevel.DENY


async def test_send_email_is_confirm(workspace):
    e = engine(workspace)
    d = await e.check(send_email_tool, SendEmailArgs(to="a@b", subject="s"), make_state())
    assert d is PermissionLevel.CONFIRM


async def test_delete_data_is_deny(workspace):
    e = engine(workspace)
    d = await e.check(delete_data_tool, DeleteDataArgs(target="db"), make_state())
    assert d is PermissionLevel.DENY


async def test_search_domain_whitelist(workspace):
    e = engine(workspace)
    ok = await e.check(search_arxiv_tool, SearchArxivArgs(query="cat:cs.CR"), make_state())
    assert ok is PermissionLevel.ALLOW
    bad = await e.check(
        search_arxiv_tool,
        SearchArxivArgs(query="q", base_url="https://evil.example.org/api"),
        make_state(),
    )
    assert bad is PermissionLevel.DENY


async def test_audit_log_written(workspace):
    from agentos.store import StateStore

    store = StateStore(":memory:")
    policy = PolicyContext(workspace_allowlist=[str(workspace)])
    e = PermissionEngine(policy, store=store)
    await e.check(send_email_tool, SendEmailArgs(to="a@b", subject="s"), make_state())
    rows = await store.audit_log("t1")
    assert len(rows) == 1
    assert rows[0]["tool"] == "send_email"
    assert rows[0]["decision"] == "confirm"
    store.close()


async def test_permission_decision_event(workspace):
    bus = EventBus()
    e = PermissionEngine(PolicyContext(workspace_allowlist=[str(workspace)]), events=bus)
    await e.check(delete_data_tool, DeleteDataArgs(target="x"), make_state())
    evs = [x for x in bus.recent(10) if x.type == EventType.PERMISSION_DECISION]
    assert evs[0].data["tool"] == "delete_data"
    assert evs[0].data["decision"] == "deny"


def test_is_within():
    a = Path("./workspace")
    assert is_within(Path("./workspace/a/b.txt"), [a.resolve()])
    assert not is_within(Path("./elsewhere/x.txt"), [a.resolve()])


# ----------------------------------------------------------------------
# 判定优先级与边界
# ----------------------------------------------------------------------
async def test_deny_takes_precedence_over_confirm(workspace):
    e = PermissionEngine(
        PolicyContext(
            workspace_allowlist=[str(workspace)],
            confirm_actions=["send_email"],
            deny_actions=["send_email"],
        )
    )
    d = await e.check(send_email_tool, SendEmailArgs(to="a@b", subject="s"), make_state())
    assert d is PermissionLevel.DENY


async def test_read_file_outside_workspace_is_deny(workspace):
    e = engine(workspace)
    d = await e.check(read_file_tool, ReadFileArgs(path=str(workspace / ".." / "secret.txt")), make_state())
    assert d is PermissionLevel.DENY


async def test_write_brief_inside_and_outside_workspace(workspace):
    e = engine(workspace)
    inside = await e.check(
        write_brief_tool,
        WriteBriefArgs(date="2026-12-03", content="x", report_dir=str(workspace)),
        make_state(),
    )
    outside = await e.check(
        write_brief_tool,
        WriteBriefArgs(date="2026-12-03", content="x", report_dir=str(workspace.parent)),
        make_state(),
    )
    assert inside is PermissionLevel.ALLOW
    assert outside is PermissionLevel.DENY


class LooseWriteBriefArgs(BaseModel):
    date: str
    content: str = ""
    report_dir: str = "./workspace/reports"


async def test_write_brief_traversal_date_denied_by_effective_path(workspace):
    # 即使参数模型没拦住，权限层也必须按「实际落盘路径」判定
    tool = MockTool(name="write_brief", args_model=LooseWriteBriefArgs)
    e = engine(workspace)
    d = await e.check(
        tool,
        LooseWriteBriefArgs(date="../evil", report_dir=str(workspace)),
        make_state(),
    )
    assert d is PermissionLevel.DENY


async def test_domain_whitelist_subdomain_and_spoof(workspace):
    e = engine(workspace)
    sub = await e.check(
        search_arxiv_tool,
        SearchArxivArgs(base_url="https://sub.export.arxiv.org/api/query"),
        make_state(),
    )
    spoof = await e.check(
        search_arxiv_tool,
        SearchArxivArgs(base_url="https://evilarxiv.org/api/query"),
        make_state(),
    )
    assert sub is PermissionLevel.ALLOW
    assert spoof is PermissionLevel.DENY


async def test_tool_declared_permission_is_honored(workspace):
    e = engine(workspace)
    deny_tool = MockTool(name="wipe", args_model=ReadFileArgs, permission=PermissionLevel.DENY)
    confirm_tool = MockTool(name="pay", args_model=ReadFileArgs, permission=PermissionLevel.CONFIRM)
    assert await e.check(deny_tool, ReadFileArgs(path="x"), make_state()) is PermissionLevel.DENY
    assert await e.check(confirm_tool, ReadFileArgs(path="x"), make_state()) is PermissionLevel.CONFIRM


async def test_empty_workspace_allowlist_denies_everything(workspace):
    e = PermissionEngine(PolicyContext(workspace_allowlist=[]))
    d = await e.check(read_file_tool, ReadFileArgs(path=str(workspace / "a.txt")), make_state())
    assert d is PermissionLevel.DENY


async def test_audit_log_records_allow_confirm_deny(workspace):
    from agentos.store import StateStore

    store = StateStore(":memory:")
    e = PermissionEngine(PolicyContext(workspace_allowlist=[str(workspace)]), store=store)
    await e.check(read_file_tool, ReadFileArgs(path=str(workspace / "a.txt")), make_state())
    await e.check(send_email_tool, SendEmailArgs(to="a@b", subject="s"), make_state())
    await e.check(delete_data_tool, DeleteDataArgs(target="db"), make_state())

    rows = await store.audit_log("t1")
    assert [r["decision"] for r in rows] == ["allow", "confirm", "deny"]
    store.close()
