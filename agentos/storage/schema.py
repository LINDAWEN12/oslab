"""SQLite schema（对应 ``docs/04-数据模型与持久化.md`` §1）。"""

from __future__ import annotations

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS tasks (
    id            TEXT PRIMARY KEY,
    goal          TEXT NOT NULL,
    agent_profile TEXT NOT NULL,
    status        TEXT NOT NULL,
    trigger_json  TEXT NOT NULL DEFAULT '{}',
    depends_on    TEXT NOT NULL DEFAULT '[]',
    payload_json  TEXT NOT NULL DEFAULT '{}',
    created_at    REAL NOT NULL,
    updated_at    REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
CREATE INDEX IF NOT EXISTS idx_tasks_profile ON tasks(agent_profile);

CREATE TABLE IF NOT EXISTS states (
    task_id       TEXT PRIMARY KEY,
    step          INTEGER NOT NULL,
    state_json    TEXT NOT NULL,
    updated_at    REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS snapshots (
    task_id    TEXT NOT NULL,
    step       INTEGER NOT NULL,
    diff_json  TEXT NOT NULL,
    created_at REAL NOT NULL,
    PRIMARY KEY (task_id, step)
);

CREATE TABLE IF NOT EXISTS messages (
    id        TEXT PRIMARY KEY,
    topic     TEXT NOT NULL,
    sender    TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    ts        REAL NOT NULL,
    consumed  INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_messages_topic_ts ON messages(topic, ts);

CREATE TABLE IF NOT EXISTS kv (
    key        TEXT PRIMARY KEY,
    val_json   TEXT NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS memory (
    id       TEXT PRIMARY KEY,
    kind     TEXT NOT NULL,
    task_id  TEXT,
    text     TEXT NOT NULL,
    meta_json TEXT NOT NULL DEFAULT '{}',
    ts       REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_memory_task ON memory(task_id);
CREATE INDEX IF NOT EXISTS idx_memory_kind ON memory(kind);

CREATE TABLE IF NOT EXISTS audit_log (
    id        TEXT PRIMARY KEY,
    task_id   TEXT,
    step      INTEGER,
    tool      TEXT,
    args_json TEXT,
    decision  TEXT,
    reason    TEXT,
    ts        REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_task ON audit_log(task_id);
"""

# 基线快照步次：step = -1 保存 init_state 全量，作为增量回放起点
BASELINE_STEP = -1
