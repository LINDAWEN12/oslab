"""统一事件流（对应 ``docs/05-事件与日志schema.md``）。

内核各模块通过 ``EventBus.emit`` 发布结构化事件；只读面板订阅。
- 传输：进程内**有界** ``asyncio.Queue``；
- 可选持久化：JSONL 文件 / SQLite ``events`` 表（面板可回放）。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, AsyncIterator, Iterable

from agentos.types import Event, new_id

__all__ = ["EventBus", "NULL_BUS", "EventType"]


class EventType:
    """事件类型常量（与文档表格一致）。"""

    TASK_ENQUEUED = "task.enqueued"
    TASK_ACTIVATED = "task.activated"
    TASK_STARTED = "task.started"
    STATE_CHANGED = "state.changed"
    MODEL_CALLED = "model.called"
    TOOL_CALL = "tool.call"
    TOOL_RESULT = "tool.result"
    PERMISSION_DECISION = "permission.decision"
    TASK_WAITING_CONFIRM = "task.waiting_confirm"
    MESSAGE_PUBLISH = "message.publish"
    SNAPSHOT_SAVED = "snapshot.saved"
    SNAPSHOT_RESTORED = "snapshot.restored"
    TASK_FINISHED = "task.finished"
    RUNTIME_ERROR = "runtime.error"


class EventBus:
    """有界事件总线。

    - ``emit`` 永不阻塞：队列满时丢弃最旧事件（面板是只读观测者，不能拖慢内核）。
    - ``subscribe`` 返回独立队列的异步迭代器，保证每个订阅者都看到自己订阅后的事件。
    - ``attach_jsonl`` / ``attach_sqlite`` 追加持久化。
    """

    def __init__(self, maxsize: int = 2000) -> None:
        self._maxsize = maxsize
        self._subscribers: list[asyncio.Queue[Event]] = []
        self._log: list[Event] = []
        self._jsonl_path: Path | None = None
        self._conn: sqlite3.Connection | None = None
        self._conn_lock: threading.RLock | None = None
        self._loop_lock = asyncio.Lock()

    # ------------------------------------------------------------------
    # 发布
    # ------------------------------------------------------------------
    def emit(
        self,
        type: str,
        *,
        task_id: str | None = None,
        agent: str | None = None,
        step: int | None = None,
        data: dict | None = None,
    ) -> Event:
        ev = Event(id=new_id(), ts=time.time(), type=type, task_id=task_id, agent=agent, step=step, data=data or {})
        self._log.append(ev)
        if len(self._log) > self._maxsize * 2:
            del self._log[: self._maxsize]
        for q in self._subscribers:
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:  # pragma: no cover
                    pass
            q.put_nowait(ev)
        self._persist(ev)
        return ev

    # ------------------------------------------------------------------
    # 订阅
    # ------------------------------------------------------------------
    def subscribe(self, maxsize: int | None = None) -> AsyncIterator[Event]:
        q: asyncio.Queue[Event] = asyncio.Queue(maxsize=maxsize or self._maxsize)
        self._subscribers.append(q)

        async def _gen() -> AsyncIterator[Event]:
            try:
                while True:
                    yield await q.get()
            finally:
                if q in self._subscribers:
                    self._subscribers.remove(q)

        return _gen()

    def recent(self, limit: int = 100, type_prefix: str | None = None) -> list[Event]:
        evs = [e for e in self._log if type_prefix is None or e.type.startswith(type_prefix)]
        return evs[-limit:]

    # ------------------------------------------------------------------
    # 持久化
    # ------------------------------------------------------------------
    def attach_jsonl(self, path: str | Path) -> None:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        self._jsonl_path = p

    def attach_sqlite(self, conn: sqlite3.Connection, *, lock: threading.RLock | None = None) -> None:
        # 连接可能被 StateStore 的线程池并发使用，写入须与 Store 共用同一把线程锁
        with (lock if lock is not None else contextlib.nullcontext()):
            conn.execute(
                """CREATE TABLE IF NOT EXISTS events (
                       id TEXT PRIMARY KEY, ts REAL NOT NULL, type TEXT NOT NULL,
                       task_id TEXT, agent TEXT, step INTEGER, data_json TEXT NOT NULL)"""
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_events_task ON events(task_id)")
            conn.commit()
        self._conn = conn
        self._conn_lock = lock

    def _persist(self, ev: Event) -> None:
        if self._jsonl_path is not None:
            with open(self._jsonl_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(ev.to_dict(), ensure_ascii=False) + "\n")
        if self._conn is not None:
            lock = self._conn_lock if self._conn_lock is not None else contextlib.nullcontext()
            with lock:
                self._conn.execute(
                    "INSERT OR REPLACE INTO events(id, ts, type, task_id, agent, step, data_json) VALUES(?,?,?,?,?,?,?)",
                    (ev.id, ev.ts, ev.type, ev.task_id, ev.agent, ev.step, json.dumps(ev.data, ensure_ascii=False, default=str)),
                )
                self._conn.commit()

    def load_jsonl(self, path: str | Path) -> list[Event]:
        """回放：从 JSONL 读取历史事件。"""
        p = Path(path)
        if not p.exists():
            return []
        out: list[Event] = []
        for line in p.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            d = json.loads(line)
            out.append(Event(**d))
        return out


class _NullBus(EventBus):
    """空总线：不需要观测时使用（避免装箱开销）。"""

    def emit(self, type: str, **kwargs: Any) -> Event:  # type: ignore[override]
        return Event(id="", ts=0.0, type=type)


NULL_BUS = _NullBus()
