"""长期记忆后端抽象与实现（分工 B，docs/08 §3）。

接口 ``PersistentBackend``（已冻结）：

    async add(item: MemoryItem) -> None
    async search(query: str, top_k: int, *, min_length: int = 1) -> list[MemoryItem]
    def __len__() -> int
    async clear() -> None
    def is_degraded -> bool        # 是否已降级到 fallback 后端

实现：

- ``MemoryBackend``：默认。仓库既有的 bigram 全文打分逻辑（从 ``memory.py`` 迁入，
  行为与原 ``FullTextStore`` 完全一致，保证不破坏既有测试）。
- ``VectorBackend``：真向量检索。``embedder`` 可选注入 ``sentence-transformers``（真语义），
  缺依赖/模型/离线时自动降级到 ``MemoryBackend`` 兜底；永远不抛异常。
- ``FTSBackend``：SQLite FTS5 全文检索（持久化到 ``agentos/storage/``），缺 FTS5 时降级。
"""

from __future__ import annotations

import asyncio
import math
import os
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any, Callable, Protocol, runtime_checkable

from agentos.types import MemoryItem

__all__ = [
    "PersistentBackend",
    "MemoryBackend",
    "VectorBackend",
    "FTSBackend",
    "build_backend",
    "BACKEND_NAMES",
]

BACKEND_NAMES = ("memory", "fulltext", "vector", "fts")

_STORE_MAX = 2000  # VectorBackend 内存中保留的最近条目上限

_TOKEN_RE = re.compile(r"[A-Za-z0-9_\u4e00-\u9fff]+")

Embedder = Callable[[list[str]], list[list[float]]]


@runtime_checkable
class PersistentBackend(Protocol):
    """长期记忆后端协议（契约见 docs/08 §3）。"""

    async def add(self, item: MemoryItem) -> None: ...

    async def search(
        self, query: str, top_k: int = 5, *, min_length: int = 1
    ) -> list[MemoryItem]: ...

    def __len__(self) -> int: ...

    async def clear(self) -> None: ...

    @property
    def is_degraded(self) -> bool: ...


# ----------------------------------------------------------------------
# MemoryBackend：既有 bigram 全文逻辑（默认，行为不变）
# ----------------------------------------------------------------------
class MemoryBackend:
    """内存全文索引（line 级倒排 + bigram 打分），跨会话、可去重。"""

    def __init__(self, store: Any | None = None) -> None:
        self.store = store
        self._items: list[MemoryItem] = []

    @property
    def is_degraded(self) -> bool:
        return False

    async def add(self, item: MemoryItem) -> None:
        self._items.append(item)
        if self.store is not None and hasattr(self.store, "memory_add"):
            await self.store.memory_add(
                id=item.id,
                kind="persistent",
                task_id=item.meta.get("task_id"),
                text=item.text,
                meta=item.meta,
            )

    async def search(
        self, query: str, top_k: int = 5, *, min_length: int = 1
    ) -> list[MemoryItem]:
        raw_terms = [t.lower() for t in _TOKEN_RE.findall(query or "") if len(t) >= min_length]

        def _do() -> list[MemoryItem]:
            # 保留最长的高信息量检索词；对过长的词额外补充其 bigram 子词
            pruned: list[str] = []
            for t in sorted(set(raw_terms), key=len, reverse=True):
                if not any(t in p for p in pruned):
                    pruned.append(t)
            terms = list(pruned)
            for t in pruned:
                if len(t) > 2:
                    terms.extend(t[i : i + 2] for i in range(len(t) - 1))
            scored: list[tuple[int, MemoryItem]] = []
            for it in self._items:
                low = it.text.lower()
                score = sum(low.count(t) for t in terms) if terms else 0
                if score:
                    scored.append((score, it))
            scored.sort(key=lambda x: x[0], reverse=True)
            return [it for _, it in scored[:top_k]]

        return await asyncio.to_thread(_do)

    def __len__(self) -> int:
        return len(self._items)

    async def clear(self) -> None:
        self._items.clear()


# ----------------------------------------------------------------------
# VectorBackend：真向量检索（sentence-transformers），失败/离线自动降级
# ----------------------------------------------------------------------
_DEFAULT_MODEL = os.environ.get(
    "AGENTOS_EMBED_MODEL", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
)
_EMBEDDER_CACHE: Embedder | None = None
_EMBEDDER_TRIED = False


def _load_sentence_transformer(model_name: str):
    """加载 ``SentenceTransformer``：先联网，失败再仅用本地缓存重试。

    返回模型对象；彻底失败抛最后一个异常。设计为「本地已缓存即可离线可用」，
    避免一次 HF HEAD 请求失败就把真模型判死。
    """
    from sentence_transformers import SentenceTransformer  # type: ignore

    try:
        return SentenceTransformer(model_name)
    except Exception as first:  # 网络抖动/离线：退回本地缓存
        try:
            return SentenceTransformer(model_name, local_files_only=True)
        except Exception:
            raise first


def _default_embedder() -> Embedder | None:
    """尝试加载 ``sentence-transformers``；无依赖/无模型返回 ``None``（触发降级）。

    结果会被缓存（进程内只加载一次）。失败时通过 ``AGENTOS_DEBUG_MEMORY`` 环境变量
    可输出真实异常，便于联调排查，而不是静默降级。
    """
    global _EMBEDDER_CACHE, _EMBEDDER_TRIED
    if _EMBEDDER_TRIED:
        return _EMBEDDER_CACHE
    _EMBEDDER_TRIED = True
    try:
        model = _load_sentence_transformer(_DEFAULT_MODEL)
    except Exception as exc:  # pragma: no cover - 依赖缺失/下载失败分支
        if os.environ.get("AGENTOS_DEBUG_MEMORY"):
            import traceback

            traceback.print_exc()
            print(f"[memory] embedder 加载失败: {type(exc).__name__}: {exc}", file=sys.stderr)
        _EMBEDDER_CACHE = None
        return None

    def _embed(texts: list[str]) -> list[list[float]]:
        vecs = model.encode(list(texts), normalize_embeddings=True)
        return [list(map(float, v)) for v in vecs]

    _EMBEDDER_CACHE = _embed
    return _embed


def _cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


class VectorBackend:
    """向量记忆后端。

    - 编码：``embedder(texts) -> list[vector]``；缺省用 ``sentence-transformers``。
    - 检索：查询编码 → 余弦相似度 top-k，``min_score`` 阈值过滤（默认 0.0）。
    - 降级：embedder 不可用 / 编码抛异常 → 自动切换到 ``fallback``（默认 ``MemoryBackend``），
      ``is_degraded`` 置 True，检索语义与全文一致，永不抛异常。
    """

    def __init__(
        self,
        store: Any | None = None,
        *,
        embedder: Embedder | None = None,
        min_score: float = 0.0,
    ) -> None:
        self.store = store
        self.min_score = min_score
        self._fallback = MemoryBackend(store)
        self._degraded = False
        self._embedder: Embedder | None = None
        self._vectors: list[list[float]] = []
        self._items: list[MemoryItem] = []
        self._loaded = False
        # 延迟加载：仅在首次真正需要编码时才去 import / 下载模型
        self._embedder_explicit = embedder is not None
        self._embedder = embedder

    # -- 内部 --
    def _resolve_embedder(self) -> Embedder | None:
        if self._embedder is None and not self._embedder_explicit:
            self._embedder = _default_embedder()
        return self._embedder

    def _degrade(self, item: MemoryItem | None = None) -> None:
        self._degraded = True
        if item is not None:
            self._fallback._items.append(item)

    async def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        if self.store is None or not hasattr(self.store, "memory_list"):
            return

        rows = await self.store.memory_list(kind="persistent", limit=_STORE_MAX)
        items = [
            MemoryItem(
                id=row["id"],
                text=row["text"],
                kind="persistent",
                meta=row.get("meta") or {},
            )
            for row in reversed(rows)
        ]
        if not items:
            return

        embedder = self._resolve_embedder()
        if embedder is None:
            self._degraded = True
            self._fallback._items.extend(items)
            return
        try:
            vectors = await asyncio.to_thread(embedder, [item.text for item in items])
            if len(vectors) != len(items):
                raise ValueError("embedder returned a different number of vectors")
            self._items.extend(items)
            self._vectors.extend(vectors)
        except Exception:
            self._degraded = True
            self._fallback._items.extend(items)

    @property
    def is_degraded(self) -> bool:
        return self._degraded

    async def add(self, item: MemoryItem) -> None:
        await self._ensure_loaded()
        if self.store is not None and hasattr(self.store, "memory_add"):
            await self.store.memory_add(
                id=item.id,
                kind="persistent",
                task_id=item.meta.get("task_id"),
                text=item.text,
                meta=item.meta,
            )
        if self._degraded:
            self._fallback._items.append(item)
            return
        embedder = self._resolve_embedder()
        if embedder is None:
            self._degrade(item)
            return
        try:
            vec = (await asyncio.to_thread(embedder, [item.text]))[0]
        except Exception:
            self._degrade(item)
            return
        self._items.append(item)
        self._vectors.append(vec)
        if len(self._items) > _STORE_MAX:
            del self._items[0]
            del self._vectors[0]

    async def search(
        self, query: str, top_k: int = 5, *, min_length: int = 1
    ) -> list[MemoryItem]:
        if not query or not query.strip():
            return []
        await self._ensure_loaded()
        if self._degraded:
            return await self._fallback.search(query, top_k, min_length=min_length)
        embedder = self._resolve_embedder()
        if embedder is None:
            self._degraded = True
            self._fallback._items.extend(self._items)
            return await self._fallback.search(query, top_k, min_length=min_length)
        if not self._items:
            return []
        try:
            qvec = (await asyncio.to_thread(embedder, [query or ""]))[0]
        except Exception:
            self._degraded = True
            self._fallback._items.extend(self._items)
            return await self._fallback.search(query, top_k, min_length=min_length)
        scored = [(_cosine(qvec, vec), it) for vec, it in zip(self._vectors, self._items)]
        scored = [(s, it) for s, it in scored if s >= self.min_score]
        scored.sort(key=lambda x: x[0], reverse=True)
        return [it for _, it in scored[:top_k]]

    def __len__(self) -> int:
        return len(self._items) if not self._degraded else len(self._fallback)

    async def clear(self) -> None:
        self._items.clear()
        self._vectors.clear()
        await self._fallback.clear()
        self._loaded = True
        if self.store is not None and hasattr(self.store, "memory_clear"):
            await self.store.memory_clear(kind="persistent")


# ----------------------------------------------------------------------
# FTSBackend：SQLite FTS5 全文检索（可选）
# ----------------------------------------------------------------------
def _fts_query(query: str) -> str:
    """把自由文本转成 FTS5 安全查询。

    使用 ``trigram`` 分词器：对 CJK 子串匹配友好。整段查询按「短语」处理，
    既避免特殊字符破坏语法，又能命中含该子串的条目。
    """
    q = (query or "").strip().replace('"', " ").strip()
    if not q:
        return ""
    return '"' + q + '"'


class FTSBackend:
    """SQLite FTS5 全文后端；数据持久化到独立库文件。

    FTS5 不可用（编译未启用）或查询异常 → 降级到 ``MemoryBackend``。
    """

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = str(db_path) if db_path else ":memory:"
        self._degraded = False
        self._fallback = MemoryBackend()
        self._conn: sqlite3.Connection | None = None
        try:
            if self.db_path != ":memory:":
                Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
            self._conn.executescript(
                "CREATE VIRTUAL TABLE IF NOT EXISTS mem USING fts5("
                "id UNINDEXED, text, task_id UNINDEXED, meta UNINDEXED, ts UNINDEXED, "
                "tokenize='trigram');"
            )
            self._conn.commit()
        except sqlite3.Error:
            self._degraded = True
            self._conn = None

    @property
    def is_degraded(self) -> bool:
        return self._degraded

    async def add(self, item: MemoryItem) -> None:
        if self._degraded or self._conn is None:
            await self._fallback.add(item)
            return
        import json

        def _do() -> None:
            self._conn.execute(
                "INSERT INTO mem(id, text, task_id, meta, ts) VALUES(?,?,?,?,?)",
                (
                    item.id,
                    item.text,
                    item.meta.get("task_id"),
                    json.dumps(item.meta, ensure_ascii=False, default=str),
                    item.meta.get("ts", 0),
                ),
            )
            self._conn.commit()

        try:
            await asyncio.to_thread(_do)
        except sqlite3.Error:
            self._degraded = True
            await self._fallback.add(item)

    async def search(
        self, query: str, top_k: int = 5, *, min_length: int = 1
    ) -> list[MemoryItem]:
        if self._degraded or self._conn is None:
            return await self._fallback.search(query, top_k, min_length=min_length)
        raw_query = (query or "").strip()
        if not raw_query:
            return []
        if len(raw_query) < 3:
            if len(raw_query) < min_length:
                return []

            def _search_short() -> list[MemoryItem]:
                import json

                rows = self._conn.execute(
                    "SELECT id, text, meta FROM mem "
                    "WHERE instr(lower(text), lower(?)) > 0 "
                    "ORDER BY ts DESC LIMIT ?",
                    (raw_query, top_k),
                ).fetchall()
                return [
                    MemoryItem(id=r[0], text=r[1], kind="persistent", meta=json.loads(r[2] or "{}"))
                    for r in rows
                ]

            try:
                return await asyncio.to_thread(_search_short)
            except sqlite3.Error:
                self._degraded = True
                return await self._fallback.search(query, top_k, min_length=min_length)
        match = _fts_query(query)

        def _do() -> list[MemoryItem]:
            import json

            rows = self._conn.execute(
                "SELECT id, text, meta FROM mem WHERE mem MATCH ? ORDER BY rank LIMIT ?",
                (match, top_k),
            ).fetchall()
            return [
                MemoryItem(id=r[0], text=r[1], kind="persistent", meta=json.loads(r[2] or "{}"))
                for r in rows
            ]

        try:
            return await asyncio.to_thread(_do)
        except sqlite3.Error:
            self._degraded = True
            return await self._fallback.search(query, top_k, min_length=min_length)

    def __len__(self) -> int:
        if self._degraded or self._conn is None:
            return len(self._fallback)
        row = self._conn.execute("SELECT COUNT(*) FROM mem").fetchone()
        return int(row[0]) if row else 0

    async def clear(self) -> None:
        if self._degraded or self._conn is None:
            await self._fallback.clear()
            return

        def _do() -> None:
            self._conn.execute("DELETE FROM mem")
            self._conn.commit()

        await asyncio.to_thread(_do)
        await self._fallback.clear()


# ----------------------------------------------------------------------
# 工厂
# ----------------------------------------------------------------------
def build_backend(
    name: str,
    *,
    store: Any | None = None,
    fts_path: str | Path | None = None,
    embedder: Embedder | None = None,
) -> PersistentBackend:
    """按 ``config.memory.persistent_backend`` 选择后端（未知值回退 ``MemoryBackend``）。"""
    key = (name or "memory").strip().lower()
    if key == "vector":
        return VectorBackend(store, embedder=embedder)
    if key == "fts":
        return FTSBackend(fts_path)
    # "memory" / "fulltext" / 其它 → 既有全文后端（默认，行为不变）
    return MemoryBackend(store)
