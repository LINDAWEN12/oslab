"""契约测试：Memory 三层结构与 build_context 约束（契约 §5）。

另含分工 B 的后端切换 / 向量召回 / 降级 / FTS 用例（docs/08 §3）。
"""

from __future__ import annotations

import pytest

from agentos.config import PROJECT_ROOT, load_settings
from agentos.memory import Memory, estimate_tokens
from agentos.memory_backends import (
    FTSBackend,
    MemoryBackend,
    VectorBackend,
    build_backend,
)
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


# ======================================================================
# 分工 B：长期记忆后端（docs/08 §3）
# ======================================================================
def _char_embedder(texts):
    """确定性玩具 embedding：按字符哈希分桶，语义相近（共享字符）→ 向量相近。

    用于离线可复现地验证「向量召回语义相关项」，不依赖 sentence-transformers。
    """
    out = []
    for t in texts:
        v = [0.0] * 8
        for ch in t:
            v[ord(ch) % 8] += 1.0
        out.append(v)
    return out


def test_build_backend_selects_by_name():
    assert isinstance(build_backend("memory"), MemoryBackend)
    assert isinstance(build_backend("fulltext"), MemoryBackend)
    assert isinstance(build_backend("vector"), VectorBackend)
    assert isinstance(build_backend("fts"), FTSBackend)
    # 未知值回退默认全文后端
    assert isinstance(build_backend("nope"), MemoryBackend)


async def test_memory_backend_switch_default_is_fulltext():
    # 不传 backend_name 时默认为 memory/fulltext，行为与旧 FullTextStore 一致
    m = Memory()
    assert isinstance(m.persistent, MemoryBackend)
    await m.remember(MemoryItem(id="1", text="提示注入防御研究", kind="persistent"))
    hits = await m.retrieve("提示注入", top_k=1)
    assert hits and "提示注入" in hits[0].text


async def test_memory_with_vector_backend_recalls_semantic():
    m = Memory(backend_name="vector", embedder=_char_embedder)
    assert isinstance(m.persistent, VectorBackend)
    await m.remember(MemoryItem(id="a", text="提示注入防御 prompt injection", kind="persistent"))
    await m.remember(MemoryItem(id="b", text="量子计算量子纠缠", kind="persistent"))
    hits = await m.retrieve("prompt injection 提示注入", top_k=1)
    assert hits and "提示注入" in hits[0].text


async def test_vector_backend_degrades_when_embedder_fails():
    def boom(_texts):
        raise RuntimeError("model unavailable")

    vb = VectorBackend(embedder=boom)
    await vb.add(MemoryItem(id="x", text="降级测试 提示注入", kind="persistent"))
    assert vb.is_degraded
    # 降级后仍用全文兜底召回，且不抛异常
    hits = await vb.search("提示注入", top_k=1)
    assert hits and "提示注入" in hits[0].text
    # 降级后继续 add 也走兜底
    await vb.add(MemoryItem(id="y", text="更多 提示注入 内容", kind="persistent"))
    assert len(vb) == 2


async def test_vector_backend_similarity_order_and_threshold():
    vb = VectorBackend(embedder=_char_embedder, min_score=0.0)
    await vb.add(MemoryItem(id="rel", text="论文提示注入防御", kind="persistent"))
    await vb.add(MemoryItem(id="irr", text="完全无关的天气内容", kind="persistent"))
    hits = await vb.search("提示注入防御", top_k=2)
    assert hits and hits[0].id == "rel"


async def test_vector_backend_restores_persisted_items_and_clear_removes_them(tmp_path):
    db_path = tmp_path / "state.db"
    store = StateStore(str(db_path))
    item = MemoryItem(id="persisted", text="持久化向量记忆", kind="persistent")
    first = Memory(store=store, backend_name="vector", embedder=_char_embedder)
    assert await first.remember(item)
    store.close()

    store = StateStore(str(db_path))
    restarted = Memory(store=store, backend_name="vector", embedder=_char_embedder)
    hits = await restarted.retrieve("持久化向量记忆")
    assert [hit.id for hit in hits] == ["persisted"]

    await restarted.persistent.clear()
    store.close()

    store = StateStore(str(db_path))
    after_clear = Memory(store=store, backend_name="vector", embedder=_char_embedder)
    assert await after_clear.retrieve("持久化向量记忆") == []
    store.close()


async def test_fts_backend_roundtrip_and_clear():
    fb = FTSBackend()  # 内存库
    if fb.is_degraded:  # 该 SQLite 未编译 FTS5 → 跳过（降级路径已有 VectorBackend 覆盖）
        pytest.skip("SQLite FTS5/trigram 不可用")
    await fb.add(MemoryItem(id="f1", text="提示注入防御研究", kind="persistent"))
    hits = await fb.search("提示注入", top_k=1)
    assert hits and "提示注入" in hits[0].text
    assert len(fb) == 1
    await fb.clear()
    assert len(fb) == 0


async def test_fts_backend_matches_short_cjk_queries_and_persists(tmp_path):
    db_path = tmp_path / "memory-fts.db"
    first = FTSBackend(db_path)
    if first.is_degraded:
        pytest.skip("SQLite FTS5/trigram 不可用")
    await first.add(MemoryItem(id="short", text="长期记忆需要可检索", kind="persistent"))

    hits = await first.search("记忆", top_k=1)
    assert [hit.id for hit in hits] == ["short"]

    reopened = FTSBackend(db_path)
    assert [hit.id for hit in await reopened.search("记忆", top_k=1)] == ["short"]
    await reopened.clear()


def test_relative_fts_path_is_resolved_from_project_root(tmp_path):
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        'memory:\n  persistent_backend_path: "data/memory.db"\n',
        encoding="utf-8",
    )
    settings = load_settings(config_path, env_file=tmp_path / ".env-missing")
    assert settings.memory.persistent_backend_path == str(PROJECT_ROOT / "data" / "memory.db")


async def test_vector_backend_dedup_compatible_with_memory_layer():
    # 去重逻辑在 Memory 层，与后端无关：切到 vector 后 unique_key 去重仍生效
    m = Memory(backend_name="vector", embedder=_char_embedder)
    item = MemoryItem(id="x", text="处理 2401.0001", kind="persistent", meta={"unique_key": "2401.0001"})
    assert await m.remember(item) is True
    assert await m.remember(item) is False
    assert m.is_processed("2401.0001")
