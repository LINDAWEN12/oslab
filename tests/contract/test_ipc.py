from __future__ import annotations

import asyncio

from agentos.ipc import MessageBus, SharedState
from agentos.store import StateStore
from agentos.types import AgentMessage, collect_subscription


async def test_message_bus_delivers_in_order_and_persists_history():
    store = StateStore(":memory:")
    bus = MessageBus(store, max_queue_size=2)
    received = asyncio.create_task(collect_subscription(bus.subscribe("papers"), limit=3))
    await asyncio.sleep(0)

    for index in range(3):
        await bus.publish(
            "papers",
            AgentMessage(id=str(index), topic="papers", sender="Collector", payload={"n": index}, ts=index),
        )

    messages = await received
    assert [message.payload["n"] for message in messages] == [0, 1, 2]
    assert [message.id for message in await bus.history("papers")] == ["0", "1", "2"]
    await bus.close()
    store.close()


async def test_message_bus_applies_backpressure_instead_of_dropping():
    bus = MessageBus(max_queue_size=1)
    stream = bus.subscribe("events", maxsize=1).__aiter__()
    await bus.publish("events", AgentMessage("1", "events", "A", 1, 1))
    second_publish = asyncio.create_task(bus.publish("events", AgentMessage("2", "events", "A", 2, 2)))
    await asyncio.sleep(0)
    assert not second_publish.done()
    first = await anext(stream)
    await second_publish
    assert (await anext(stream)).payload == 2
    assert first.payload == 1
    await stream.aclose()
    await bus.close()


async def test_shared_state_atomic_update_under_concurrency():
    store = StateStore(":memory:")
    shared = SharedState(store)
    await shared.set("count", 0)

    async def increment(_):
        await shared.update("count", lambda value: value + 1)

    await asyncio.gather(*(increment(i) for i in range(100)))
    assert await shared.get("count") == 100
    store.close()


async def test_shared_state_append_supports_deduplication():
    shared = SharedState(StateStore(":memory:"))
    assert await shared.append("papers", {"id": "p1"}, unique_key="id")
    assert not await shared.append("papers", {"id": "p1"}, unique_key="id")
    assert await shared.get("papers") == [{"id": "p1"}]
