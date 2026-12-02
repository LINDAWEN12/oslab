"""契约测试：Memory 三层结构与 build_context 约束（契约 §5）。"""

from __future__ import annotations

import pytest

from agentos.memory import Memory, estimate_tokens
from agentos.store import StateStore
from agentos.types import AgentState, MemoryItem, Observation, TaskStatus


def make_state(task_id="t1", step=0, messages=None, obs=None, goal="分析 cs.CR 新论文", processed=None) -> AgentState:
    return AgentState(
        task_id=task_id,
        step=step,
        goal=goal,
        messages=messages or [],
        last_observation=obs,
        status=TaskStatus.RUNNING,
        vars={"processed_ids": processed or []},
        created_at=0.0,
        updated_at=0.0,
    )


async def test_first_message_is_system_and_last_is_observation():
    m = Memory()
    st = make_state(
        messages=[
            {"role": "user", "content": "step1"},
            {"role": "assistant", "content": "thinking"},
        ],
        obs=Observation(kind="tool_result", payload={"papers": [1, 2]}),
    )
    ctx = await m.build_context(st)
    assert ctx.messages[0]["role"] == "system"
    assert ctx.messages[-1]["content"].startswith("【最新观察】")
    assert ctx.token_estimate > 0


async def test_only_one_system_prompt_and_goal_present():
    m = Memory()
    ctx = await m.build_context(make_state())
    systems = [x for x in ctx.messages if x["role"] == "system"]
    assert len(systems) == 1
    assert any(m0["role"] == "user" for m0 in ctx.messages)


async def test_token_budget_trims_working_memory():
    m = Memory(token_budget=120)
    long_msgs = [{"role": "user", "content": "word " * 100} for _ in range(30)]
    ctx = await m.build_context(make_state(messages=long_msgs))
    assert ctx.token_estimate <= 120
    assert ctx.messages[0]["role"] == "system"


async def test_persistent_retrieval_injection():
    m = Memory()
    await m.remember(MemoryItem(id="1", text="论文 2401.0001 已处理：提示注入防御", kind="persistent"))
    await m.remember(MemoryItem(id="2", text="无关内容：量子计算", kind="persistent"))
    hits = await m.retrieve("提示注入", top_k=1)
    assert hits and "提示注入" in hits[0].text
    ctx = await m.build_context(make_state())
    assert any("长期记忆检索结果" in x.get("content", "") for x in ctx.messages)


async def test_remember_dedup_by_unique_key():
    m = Memory()
    item = MemoryItem(id="x", text="处理 2401.0001", kind="persistent", meta={"unique_key": "2401.0001"})
    assert await m.remember(item) is True
    assert await m.remember(item) is False
    assert m.is_processed("2401.0001")


async def test_session_and_persistent_backed_by_store():
    store = StateStore(":memory:")
    m = Memory(store=store)
    await m.remember(MemoryItem(id="s1", text="会话记录", kind="session", meta={"task_id": "t1"}))
    await m.remember(MemoryItem(id="p1", text="长期知识", kind="persistent", meta={"task_id": "t1"}))
    sessions = await store.memory_list(task_id="t1", kind="session")
    persist = await store.memory_list(task_id="t1", kind="persistent")
    assert sessions and persist
    store.close()


async def test_dedup_against_store():
    store = StateStore(":memory:")
    m1 = Memory(store=store)
    item = MemoryItem(id="a", text="2401.0009 已读", kind="persistent", meta={"task_id": "t1", "unique_key": "2401.0009"})
    assert await m1.remember(item) is True
    m2 = Memory(store=store)
    same = MemoryItem(id="b", text="2401.0009 已读", kind="persistent", meta={"task_id": "t1", "unique_key": "2401.0009"})
    assert await m2.remember(same) is False
    store.close()


def test_estimate_tokens_basic():
    assert estimate_tokens("") == 0
    assert estimate_tokens("hello world") >= 2
    assert estimate_tokens("你好世界") == 4
