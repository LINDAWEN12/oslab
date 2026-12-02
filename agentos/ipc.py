"""Semantic message bus and atomic shared state built on StateStore."""

from __future__ import annotations

import asyncio
from typing import Any, AsyncIterator

from agentos.events import EventBus, EventType, NULL_BUS
from agentos.types import AgentMessage

__all__ = ["MessageBus", "SharedState"]


class MessageBus:
    def __init__(
        self,
        store: Any | None = None,
        *,
        events: EventBus | None = None,
        max_queue_size: int = 128,
    ) -> None:
        if max_queue_size < 1:
            raise ValueError("max_queue_size must be positive")
        self.store = store
        self.events = events or NULL_BUS
        self.max_queue_size = max_queue_size
        self._subscribers: dict[str, list[asyncio.Queue[AgentMessage | None]]] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._closed = False

    async def publish(self, topic: str, msg: AgentMessage) -> None:
        if self._closed:
            raise RuntimeError("message bus is closed")
        if msg.topic != topic:
            raise ValueError("message topic does not match publish topic")
        lock = self._locks.setdefault(topic, asyncio.Lock())
        async with lock:
            if self.store is not None and hasattr(self.store, "kv_update"):
                await self.store.kv_update(
                    self._history_key(topic),
                    lambda rows: [*(rows or []), msg.to_dict()],
                )
            for queue in tuple(self._subscribers.get(topic, [])):
                await queue.put(msg)
            self.events.emit(
                EventType.MESSAGE_PUBLISH,
                task_id=None,
                agent=msg.sender,
                data={"topic": topic, "msg_id": msg.id, "sender": msg.sender},
            )

    def subscribe(self, topic: str, *, maxsize: int | None = None) -> AsyncIterator[AgentMessage]:
        size = maxsize or self.max_queue_size
        if size < 1:
            raise ValueError("maxsize must be positive")
        queue: asyncio.Queue[AgentMessage | None] = asyncio.Queue(maxsize=size)
        if self._closed:
            queue.put_nowait(None)
        else:
            self._subscribers.setdefault(topic, []).append(queue)

        async def _iterate() -> AsyncIterator[AgentMessage]:
            lock = self._locks.setdefault(topic, asyncio.Lock())
            try:
                while True:
                    message = await queue.get()
                    if message is None:
                        return
                    yield message
            finally:
                async with lock:
                    subscribers = self._subscribers.get(topic, [])
                    if queue in subscribers:
                        subscribers.remove(queue)

        return _iterate()

    async def history(self, topic: str, *, limit: int | None = None) -> list[AgentMessage]:
        if self.store is None or not hasattr(self.store, "kv_get"):
            return []
        rows = await self.store.kv_get(self._history_key(topic)) or []
        messages = [AgentMessage(**row) for row in rows]
        if limit is None:
            return messages
        return [] if limit <= 0 else messages[-limit:]

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        for topic, queues in tuple(self._subscribers.items()):
            lock = self._locks.setdefault(topic, asyncio.Lock())
            async with lock:
                for queue in tuple(queues):
                    if queue.full():
                        queue.get_nowait()
                    queue.put_nowait(None)
                queues.clear()

    @staticmethod
    def _history_key(topic: str) -> str:
        return f"message_bus:{topic}"


class SharedState:
    def __init__(self, store: Any) -> None:
        if store is None or not all(hasattr(store, name) for name in ("kv_get", "kv_set", "kv_update")):
            raise TypeError("SharedState requires a store implementing kv_get/kv_set/kv_update")
        self.store = store

    async def get(self, key: str) -> Any:
        return await self.store.kv_get(key)

    async def set(self, key: str, val: Any) -> None:
        await self.store.kv_set(key, val)

    async def update(self, key: str, fn) -> Any:
        if not callable(fn):
            raise TypeError("fn must be callable")
        return await self.store.kv_update(key, fn)

    async def append(self, key: str, value: Any, *, unique_key: str | None = None) -> bool:
        appended = False

        def append_once(existing: Any) -> list[Any]:
            nonlocal appended
            items = list(existing or [])
            if unique_key is not None:
                for item in items:
                    if isinstance(item, dict) and item.get(unique_key) == (
                        value.get(unique_key) if isinstance(value, dict) else None
                    ):
                        return items
            items.append(value)
            appended = True
            return items

        await self.store.kv_update(key, append_once)
        return appended
