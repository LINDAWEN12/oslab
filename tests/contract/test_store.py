"""契约测试：StateStore（契约 §4 / 数据模型文档 §2-§4）。"""


from __future__ import annotations

import asyncio

import pytest

from agentos.events import EventBus, EventType
from agentos.store import StateStore
from agentos.types import AgentState, Observation, Task, TaskStatus


def make_state(task_id: str, step: int, text: str, papers=None) -> AgentState:
    return AgentState(
        task_id=task_id,
        step=step,
        goal="跟踪论文",
        messages=[{"role": "user", "content": text}],
        last_observation=Observation(kind="tool_result", payload={"n": step}),
        status=TaskStatus.RUNNING,
        vars={"papers": papers or [], "count": step},
        created_at=1.0,
        updated_at=1.0 + step,
        usage={"total": step * 10},
    )


@pytest.fixture
async def store():
    s = StateStore(":memory:")
    yield s
    s.close()


async def test_save_and_load_roundtrip(store):
    await store.enqueue(Task(id="t1", goal="g", agent_profile="Reader"))
    st = make_state("t1", 0, "hello")
    await store.save(st)
    back = await store.load("t1")
    assert back == st


async def test_restore_returns_latest_and_step_monotonic(store):
    await store.enqueue(Task(id="t1", goal="g", agent_profile="Reader"))
    for step in range(4):
        await store.save(make_state("t1", step, f"m{step}"))
        await store.checkpoint("t1", step)

    latest = await store.restore("t1")
    assert latest.step == 3

    prev = -1
    for k in range(4):
        r = await store.restore("t1", k)
        assert r.step == k
        assert r.step >= prev
        prev = r.step


async def test_restore_specific_step_returns_that_state(store):
    await store.enqueue(Task(id="t1", goal="g", agent_profile="Reader"))
    states = []
    for step in range(5):
        st = make_state("t1", step, f"m{step}", papers=[f"p{i}" for i in range(step)])
        states.append(st)
        await store.save(st)
        await store.checkpoint("t1", step)
    for k in range(5):
        r = await store.restore("t1", k)
        assert r.messages == states[k].messages
        assert r.vars == states[k].vars
        assert r.usage == states[k].usage


async def test_incremental_snapshot_is_diff(store):
    await store.enqueue(Task(id="t1", goal="g", agent_profile="Reader"))
    await store.save(make_state("t1", 0, "a"))
    await store.checkpoint("t1", 0)
    await store.save(make_state("t1", 1, "a", papers=["x"]))
    await store.checkpoint("t1", 1)
    hist = await store.history("t1")
    assert [h["step"] for h in hist] == [0, 1]
    assert "vars.papers" in hist[1]["changed"]


async def test_restore_none_when_no_snapshot(store):
    assert await store.restore("nope") is None
    assert await store.load("nope") is None


async def test_set_status_persists(store):
    await store.enqueue(Task(id="t1", goal="g", agent_profile="Reader"))
    await store.save(make_state("t1", 0, "a"))
    await store.set_status("t1", TaskStatus.WAITING_CONFIRM)
    assert await store.get_status("t1") is TaskStatus.WAITING_CONFIRM
    assert (await store.load("t1")).status is TaskStatus.WAITING_CONFIRM


async def test_task_queue_operations(store):
    await store.enqueue(Task(id="a", goal="g", agent_profile="Collector"))
    await store.enqueue(Task(id="b", goal="g", agent_profile="Reader", depends_on=["a"]))
    pend = await store.pending_tasks()
    assert {t.id for t in pend} == {"a", "b"}
    await store.mark_done("a")
    assert await store.get_status("a") is TaskStatus.DONE
    assert [t.id for t in await store.pending_tasks()] == ["b"]
    task_b = await store.get_task("b")
    assert task_b.depends_on == ["a"]


async def test_recoverable_tasks(store):
    for tid, status in [("r1", TaskStatus.RUNNING), ("w1", TaskStatus.WAITING_CONFIRM), ("d1", TaskStatus.DONE)]:
        await store.enqueue(Task(id=tid, goal="g", agent_profile="Reader"))
        await store.mark_status(tid, status)
    rec = await store.recoverable_tasks()
    assert [t.id for t in rec["running"]] == ["r1"]
    assert [t.id for t in rec["waiting_confirm"]] == ["w1"]


async def test_kv_get_set_update_atomic(store):
    assert await store.kv_get("k") is None
    await store.kv_set("k", {"n": 1})
    assert await store.kv_get("k") == {"n": 1}

    async def bump(v):
        return {"n": (v or {"n": 0})["n"] + 1}

    await store.kv_update("k", bump)
    assert await store.kv_get("k") == {"n": 2}


async def test_kv_update_concurrent_no_race(store):
    await store.kv_set("counter", 0)

    async def inc(_v):
        await asyncio.sleep(0)
        return (await store.kv_get.__self__.kv_get("counter")) + 1 if False else None  # unreachable

    # 纯粹依赖 kv_update 的原子性
    async def add_one(v):
        return (v or 0) + 1

    await asyncio.gather(*[store.kv_update("counter", add_one) for _ in range(50)])
    assert await store.kv_get("counter") == 50


async def test_restore_emits_snapshot_restored_event():
    bus = EventBus()
    s = StateStore(":memory:", events=bus)
    await s.enqueue(Task(id="t1", goal="g", agent_profile="Reader"))
    await s.save(make_state("t1", 0, "a"))
    await s.checkpoint("t1", 0)
    await s.restore("t1")
    restored = [e for e in bus.recent(50) if e.type == EventType.SNAPSHOT_RESTORED]
    assert len(restored) == 1
    assert restored[0].data == {"step": 0, "requested_step": None, "source": "latest"}
    s.close()


async def test_persistence_across_reopen(tmp_path):
    db = tmp_path / "os.db"
    s1 = StateStore(db, wal=True)
    await s1.enqueue(Task(id="t1", goal="g", agent_profile="Reader"))
    await s1.save(make_state("t1", 0, "a"))
    await s1.checkpoint("t1", 0)
    await s1.save(make_state("t1", 1, "b"))
    await s1.checkpoint("t1", 1)
    s1.close()

    s2 = StateStore(db, wal=True)
    r = await s2.restore("t1")
    assert r.step == 1 and r.messages == [{"role": "user", "content": "b"}]
    s2.close()
