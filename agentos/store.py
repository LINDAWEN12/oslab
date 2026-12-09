"""StateStore：SQLite（WAL）持久化、增量快照、恢复、任务队列、共享 KV（契约 §4）。

设计要点
- 单连接 + ``asyncio.Lock`` 串行写；读写通过 ``asyncio.to_thread`` 释放事件循环；
- WAL 模式允许读写并发；``kv_update`` 用 ``BEGIN IMMEDIATE`` 保证原子读-改-写；
- 快照编码：「基线全量基线 + 每步增量」，``restore`` 回放得到目标步状态。
"""

from __future__ import annotations

import asyncio
import copy
import inspect
import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Callable

from agentos.events import EventBus, EventType, NULL_BUS
from agentos.storage.schema import SCHEMA_SQL
from agentos.storage.snapshot import compute_diff, dumps, flat_view, loads, replay, unflatten
from agentos.types import AgentState, Task, TaskStatus

__all__ = ["StateStore"]


class StateStore:
    def __init__(
        self,
        db_path: str | Path = ":memory:",
        *,
        wal: bool = True,
        events: EventBus | None = None,
    ) -> None:
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        if wal and self.db_path != ":memory:":
            self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA synchronous=NORMAL;")
        self._conn.executescript(SCHEMA_SQL)
        # 同一连接会被 asyncio.to_thread 的多个线程并发使用（Web/调度并发读），
        # sqlite3 不允许这种并发，用线程锁串行化所有访问（事件持久化共用此锁）。
        self._db_lock = threading.RLock()
        self._write_lock = asyncio.Lock()
        self.events = events or NULL_BUS
        if events is not None:
            events.attach_sqlite(self._conn, lock=self._db_lock)

    # ------------------------------------------------------------------
    # 基础设施
    # ------------------------------------------------------------------
    def close(self) -> None:
        with self._db_lock:
            self._conn.close()

    def _locked(self, fn: Callable[[sqlite3.Connection], Any]) -> Any:
        with self._db_lock:
            return fn(self._conn)

    async def _write(self, fn: Callable[[sqlite3.Connection], Any]) -> Any:
        async with self._write_lock:
            return await asyncio.to_thread(self._locked, fn)

    async def _read(self, fn: Callable[[sqlite3.Connection], Any]) -> Any:
        return await asyncio.to_thread(self._locked, fn)

    # ------------------------------------------------------------------
    # 状态：save / load / set_status
    # ------------------------------------------------------------------
    async def save(self, state: AgentState) -> None:
        state.updated_at = state.updated_at or time.time()
        payload = dumps(state.to_dict())

        def _do(conn: sqlite3.Connection) -> None:
            conn.execute("BEGIN")
            try:
                conn.execute(
                    "INSERT OR REPLACE INTO states(task_id, step, state_json, updated_at) VALUES(?,?,?,?)",
                    (state.task_id, state.step, payload, state.updated_at),
                )
                conn.execute(
                    "UPDATE tasks SET status=?, updated_at=? WHERE id=?",
                    (state.status.value, time.time(), state.task_id),
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

        await self._write(_do)

    async def load(self, task_id: str) -> AgentState | None:
        def _do(conn: sqlite3.Connection):
            row = conn.execute("SELECT state_json FROM states WHERE task_id=?", (task_id,)).fetchone()
            return row["state_json"] if row else None

        raw = await self._read(_do)
        return AgentState.from_dict(loads(raw)) if raw else None

    async def set_status(self, task_id: str, status: TaskStatus) -> None:
        def _do(conn: sqlite3.Connection) -> None:
            conn.execute("BEGIN")
            try:
                conn.execute(
                    "UPDATE tasks SET status=?, updated_at=? WHERE id=?",
                    (status.value, time.time(), task_id),
                )
                row = conn.execute("SELECT state_json FROM states WHERE task_id=?", (task_id,)).fetchone()
                if row:
                    d = loads(row["state_json"])
                    d["status"] = status.value
                    d["updated_at"] = time.time()
                    conn.execute(
                        "UPDATE states SET state_json=?, updated_at=? WHERE task_id=?",
                        (dumps(d), time.time(), task_id),
                    )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

        await self._write(_do)

    async def get_status(self, task_id: str) -> TaskStatus | None:
        def _do(conn: sqlite3.Connection):
            row = conn.execute("SELECT status FROM tasks WHERE id=?", (task_id,)).fetchone()
            return row["status"] if row else None

        v = await self._read(_do)
        return TaskStatus(v) if v else None

    # ------------------------------------------------------------------
    # 快照：checkpoint / restore / history
    # ------------------------------------------------------------------
    async def checkpoint(self, task_id: str, step: int) -> None:
        """保存第 ``step`` 步相对上一步的增量快照。"""

        def _do(conn: sqlite3.Connection) -> None:
            cur = _current_flat(conn, task_id)
            if cur is None:
                raise KeyError(f"no state for task {task_id}")
            # 只看 step-1 及更早的快照：同一 step 可能被再次 checkpoint（如 reject 分支
            # 不推进 step 直接落终态），若把本 step 的旧快照算进基线，diff 会退化成
            # 残缺的增量覆盖掉原基线，restore 回放时字段缺失。
            prev_flat = _flat_at(conn, task_id, upto=step - 1)
            diff = compute_diff(prev_flat if prev_flat is not None else {}, cur, step)
            conn.execute("BEGIN")
            try:
                conn.execute(
                    "INSERT OR REPLACE INTO snapshots(task_id, step, diff_json, created_at) VALUES(?,?,?,?)",
                    (task_id, step, dumps(diff), time.time()),
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

        await self._write(_do)
        self.events.emit(EventType.SNAPSHOT_SAVED, task_id=task_id, step=step, data={"step": step})

    async def restore(self, task_id: str, step: int | None = None) -> AgentState | None:
        """恢复状态：``step=None`` 取最近快照；否则恢复到 ``<= step`` 的最近快照。"""

        def _do(conn: sqlite3.Connection):
            target = step
            if target is None:
                row = conn.execute("SELECT MAX(step) AS s FROM snapshots WHERE task_id=?", (task_id,)).fetchone()
                target = row["s"] if row and row["s"] is not None else None
            if target is None:
                return None
            if target < _first_snapshot_step(conn, task_id):
                return None
            flat = _flat_at(conn, task_id, upto=target)
            if flat is None:
                return None
            return dumps(unflatten(flat))

        raw = await self._read(_do)
        if not raw:
            return None
        state = AgentState.from_dict(loads(raw))
        self.events.emit(
            EventType.SNAPSHOT_RESTORED,
            task_id=task_id,
            step=state.step,
            data={"step": state.step, "requested_step": step, "source": "latest" if step is None else "explicit"},
        )
        return state

    async def history(self, task_id: str) -> list[dict]:
        def _do(conn: sqlite3.Connection):
            rows = conn.execute(
                "SELECT step, diff_json, created_at FROM snapshots WHERE task_id=? ORDER BY step ASC",
                (task_id,),
            ).fetchall()
            return [
                {
                    "step": r["step"],
                    "changed": loads(r["diff_json"]).get("changed", []),
                    "created_at": r["created_at"],
                }
                for r in rows
            ]

        return await self._read(_do)

    async def list_snapshots(self, task_id: str) -> list[int]:
        def _do(conn: sqlite3.Connection):
            rows = conn.execute(
                "SELECT step FROM snapshots WHERE task_id=? ORDER BY step ASC", (task_id,)
            ).fetchall()
            return [r["step"] for r in rows]

        return await self._read(_do)

    # ------------------------------------------------------------------
    # 任务：enqueue / pending_tasks / mark_done
    # ------------------------------------------------------------------
    async def enqueue(self, task: Task) -> None:
        def _do(conn: sqlite3.Connection) -> None:
            ts = time.time()
            conn.execute(
                """INSERT INTO tasks(id, goal, agent_profile, status, trigger_json, depends_on, payload_json, created_at, updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET goal=excluded.goal, agent_profile=excluded.agent_profile,
                       trigger_json=excluded.trigger_json, depends_on=excluded.depends_on,
                       payload_json=excluded.payload_json, updated_at=excluded.updated_at""",
                (
                    task.id,
                    task.goal,
                    task.agent_profile,
                    TaskStatus.PENDING.value,
                    dumps(task.trigger),
                    dumps(task.depends_on),
                    dumps(task.payload),
                    task.created_at or ts,
                    ts,
                ),
            )

        await self._write(_do)

    async def pending_tasks(self) -> list[Task]:
        return await self.tasks_by_status(TaskStatus.PENDING)

    async def tasks_by_status(self, status: TaskStatus) -> list[Task]:
        def _do(conn: sqlite3.Connection):
            rows = conn.execute(
                "SELECT * FROM tasks WHERE status=? ORDER BY created_at ASC", (status.value,)
            ).fetchall()
            return [_row_to_task(r) for r in rows]

        return await self._read(_do)

    async def get_task(self, task_id: str) -> Task | None:
        def _do(conn: sqlite3.Connection):
            r = conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
            return _row_to_task(r) if r else None

        return await self._read(_do)

    async def all_tasks(self) -> list[Task]:
        def _do(conn: sqlite3.Connection):
            rows = conn.execute("SELECT * FROM tasks ORDER BY created_at ASC").fetchall()
            return [_row_to_task(r) for r in rows]

        return await self._read(_do)

    async def mark_done(self, task_id: str) -> None:
        def _do(conn: sqlite3.Connection) -> None:
            conn.execute(
                "UPDATE tasks SET status=?, updated_at=? WHERE id=?",
                (TaskStatus.DONE.value, time.time(), task_id),
            )

        await self._write(_do)

    async def mark_status(self, task_id: str, status: TaskStatus) -> None:
        def _do(conn: sqlite3.Connection) -> None:
            conn.execute(
                "UPDATE tasks SET status=?, updated_at=? WHERE id=?",
                (status.value, time.time(), task_id),
            )

        await self._write(_do)

    async def reset_task(self, task_id: str) -> None:
        """把任务重置为 ``pending`` 并清除状态/快照（同日重跑演示用；事件与审计保留）。"""

        def _do(conn: sqlite3.Connection) -> None:
            conn.execute("BEGIN")
            try:
                conn.execute("DELETE FROM snapshots WHERE task_id=?", (task_id,))
                conn.execute("DELETE FROM states WHERE task_id=?", (task_id,))
                conn.execute(
                    "UPDATE tasks SET status=?, updated_at=? WHERE id=?",
                    (TaskStatus.PENDING.value, time.time(), task_id),
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

        await self._write(_do)

    # ------------------------------------------------------------------
    # 共享状态 KV
    # ------------------------------------------------------------------
    async def kv_get(self, key: str) -> Any:
        def _do(conn: sqlite3.Connection):
            row = conn.execute("SELECT val_json FROM kv WHERE key=?", (key,)).fetchone()
            return row["val_json"] if row else None

        raw = await self._read(_do)
        return loads(raw) if raw is not None else None

    async def kv_set(self, key: str, val: Any) -> None:
        def _do(conn: sqlite3.Connection) -> None:
            conn.execute(
                "INSERT OR REPLACE INTO kv(key, val_json, updated_at) VALUES(?,?,?)",
                (key, dumps(val), time.time()),
            )

        await self._write(_do)

    async def kv_update(self, key: str, fn: Callable[[Any], Any]) -> Any:
        """原子读-改-写（``BEGIN IMMEDIATE`` 事务 + 写锁）。``fn`` 可为同步或异步。"""

        async with self._write_lock:

            def _read_tx(conn: sqlite3.Connection):
                with self._db_lock:
                    conn.execute("BEGIN IMMEDIATE")
                    row = conn.execute("SELECT val_json FROM kv WHERE key=?", (key,)).fetchone()
                    return loads(row["val_json"]) if row and row["val_json"] else None

            old = await asyncio.to_thread(_read_tx, self._conn)
            new = fn(copy.deepcopy(old))
            if inspect.isawaitable(new):
                new = await new

            def _commit(conn: sqlite3.Connection) -> None:
                with self._db_lock:
                    try:
                        conn.execute(
                            "INSERT OR REPLACE INTO kv(key, val_json, updated_at) VALUES(?,?,?)",
                            (key, dumps(new), time.time()),
                        )
                        conn.execute("COMMIT")
                    except Exception:
                        conn.execute("ROLLBACK")
                        raise

            await asyncio.to_thread(_commit, self._conn)
            return copy.deepcopy(new)

    # ------------------------------------------------------------------
    # 审计日志
    # ------------------------------------------------------------------
    async def audit(
        self,
        *,
        id: str,
        task_id: str | None,
        step: int | None,
        tool: str,
        args_json: str,
        decision: str,
        reason: str = "",
        ts: float | None = None,
    ) -> None:
        def _do(conn: sqlite3.Connection) -> None:
            conn.execute(
                "INSERT OR REPLACE INTO audit_log(id, task_id, step, tool, args_json, decision, reason, ts) VALUES(?,?,?,?,?,?,?,?)",
                (id, task_id, step, tool, args_json, decision, reason, ts or time.time()),
            )

        await self._write(_do)

    async def audit_log(self, task_id: str | None = None) -> list[dict]:
        def _do(conn: sqlite3.Connection):
            if task_id:
                rows = conn.execute(
                    "SELECT * FROM audit_log WHERE task_id=? ORDER BY ts ASC", (task_id,)
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM audit_log ORDER BY ts ASC").fetchall()
            return [dict(r) for r in rows]

        return await self._read(_do)

    async def events_history(
        self, *, task_id: str | None = None, limit: int = 1000
    ) -> list[dict[str, Any]]:
        def _do(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            table = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='events'"
            ).fetchone()
            if table is None:
                return []
            if task_id is None:
                rows = conn.execute(
                    "SELECT id, ts, type, task_id, agent, step, data_json FROM events ORDER BY ts DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, ts, type, task_id, agent, step, data_json FROM events WHERE task_id=? ORDER BY ts DESC LIMIT ?",
                    (task_id, limit),
                ).fetchall()
            return [
                {
                    "id": row["id"],
                    "ts": row["ts"],
                    "type": row["type"],
                    "task_id": row["task_id"],
                    "agent": row["agent"],
                    "step": row["step"],
                    "data": loads(row["data_json"]) or {},
                }
                for row in reversed(rows)
            ]

        return await self._read(_do)

    # ------------------------------------------------------------------
    # 启动自恢复扫描
    # ------------------------------------------------------------------
    async def recoverable_tasks(self) -> dict[str, list[Task]]:
        """返回需要恢复的任务：``{"running": [...], "waiting_confirm": [...]}``。"""
        return {
            "running": await self.tasks_by_status(TaskStatus.RUNNING),
            "waiting_confirm": await self.tasks_by_status(TaskStatus.WAITING_CONFIRM),
        }

    # ------------------------------------------------------------------
    # 记忆表（Memory 复用）
    # ------------------------------------------------------------------
    async def memory_add(
        self, *, id: str, kind: str, task_id: str | None, text: str, meta: dict, ts: float | None = None
    ) -> None:
        def _do(conn: sqlite3.Connection) -> None:
            conn.execute(
                "INSERT OR REPLACE INTO memory(id, kind, task_id, text, meta_json, ts) VALUES(?,?,?,?,?,?)",
                (id, kind, task_id, text, dumps(meta), ts or time.time()),
            )

        await self._write(_do)

    async def memory_list(
        self, *, task_id: str | None = None, kind: str | None = None, limit: int = 100
    ) -> list[dict]:
        def _do(conn: sqlite3.Connection):
            q = "SELECT * FROM memory WHERE 1=1"
            args: list[Any] = []
            if task_id is not None:
                q += " AND task_id=?"
                args.append(task_id)
            if kind is not None:
                q += " AND kind=?"
                args.append(kind)
            q += " ORDER BY ts DESC LIMIT ?"
            args.append(limit)
            rows = conn.execute(q, args).fetchall()
            return [
                {
                    "id": r["id"],
                    "kind": r["kind"],
                    "task_id": r["task_id"],
                    "text": r["text"],
                    "meta": loads(r["meta_json"]) or {},
                    "ts": r["ts"],
                }
                for r in rows
            ]

        return await self._read(_do)

    async def memory_clear(self, *, kind: str = "persistent") -> None:
        def _do(conn: sqlite3.Connection) -> None:
            conn.execute("DELETE FROM memory WHERE kind=?", (kind,))

        await self._write(_do)


# ----------------------------------------------------------------------
# 内部工具：快照回放
# ----------------------------------------------------------------------
def _row_to_task(r: sqlite3.Row) -> Task:
    return Task(
        id=r["id"],
        goal=r["goal"],
        agent_profile=r["agent_profile"],
        trigger=loads(r["trigger_json"]) or {},
        depends_on=loads(r["depends_on"]) or [],
        created_at=r["created_at"],
        payload=loads(r["payload_json"]) or {},
    )


def _current_flat(conn: sqlite3.Connection, task_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT state_json FROM states WHERE task_id=?", (task_id,)).fetchone()
    if not row:
        return None
    return flat_view(AgentState.from_dict(loads(row["state_json"])))


def _first_snapshot_step(conn: sqlite3.Connection, task_id: str) -> int | None:
    row = conn.execute("SELECT MIN(step) AS s FROM snapshots WHERE task_id=?", (task_id,)).fetchone()
    return row["s"] if row and row["s"] is not None else None


def _flat_at(conn: sqlite3.Connection, task_id: str, *, upto: int) -> dict[str, Any] | None:
    """回放得到 ``<= upto`` 的最近快照的状态（拍平视图）。

    - 以 step 最小的快照为基线：基线状态 = 该快照 ``set``（checkpoint 时相对空状态的全量）；
    - 依次回放后续快照的增量。
    """
    rows = conn.execute(
        "SELECT step, diff_json FROM snapshots WHERE task_id=? AND step<=? ORDER BY step ASC",
        (task_id, upto),
    ).fetchall()
    if not rows:
        return None
    first = loads(rows[0]["diff_json"])
    base = dict(first.get("set") or {})
    diffs = [loads(r["diff_json"]) for r in rows[1:]]
    return replay(base, diffs)
