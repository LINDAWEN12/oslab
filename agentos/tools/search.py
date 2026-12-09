"""论文检索工具：Mock 数据源 + 可选真实 arXiv。

- ``search_mock``：从内置 fixtures 检索（离线、可复现，演示/实验默认使用）；
- ``search_arxiv``：真实 ``export.arxiv.org``，权限引擎按域名白名单判定。

真实数据稳健化（分工 A）：
- **限速**：同一进程内相邻两次 arXiv 请求间隔 ≥ ``min_interval``（默认 3s）；
- **缓存**：按 ``(query, limit)`` 命中进程内缓存；可选磁盘缓存（``cache_dir``）供离线复现；
- **降级**：网络/解析失败时，若配置了 ``fallback`` 则回退到 Mock 数据（默认开启），
  保证 Collector→Reader→Writer 全链路在断网时仍能跑通；可通过 ``degrade_to_mock=False`` 关闭。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import httpx
from pydantic import BaseModel, Field

from agentos.capability import FuncTool
from agentos.types import PermissionLevel, ToolResult

# ----------------------------------------------------------------------
# Mock 论文池（网络安全 cs.CR 主题，字段与 arXiv Atom 对齐）
# ----------------------------------------------------------------------
MOCK_PAPERS: list[dict[str, Any]] = [
    {
        "id": "2401.0001",
        "title": "Detecting Supply-Chain Attacks in LLM Agent Toolchains",
        "abstract": "We study how malicious third-party tools can exfiltrate secrets from LLM agents and propose a permission-aware runtime that blocks such flows.",
        "authors": ["A. Chen", "B. Liu"],
        "categories": ["cs.CR", "cs.AI"],
        "published": "2024-01-02",
        "url": "https://arxiv.org/abs/2401.0001",
    },
    {
        "id": "2401.0002",
        "title": "Prompt Injection Defense for Autonomous Web Agents",
        "abstract": "Autonomous web agents are vulnerable to prompt injection from fetched pages. We present a sandboxed tool-runtime defense with capability gating.",
        "authors": ["C. Wang"],
        "categories": ["cs.CR"],
        "published": "2024-01-03",
        "url": "https://arxiv.org/abs/2401.0002",
    },
    {
        "id": "2401.0003",
        "title": "A Formal Semantics for Agent Operating Systems",
        "abstract": "We formalize scheduling, state checkpointing and permission decisions in agent operating systems, and prove crash-recovery consistency.",
        "authors": ["D. Zhao", "E. Sun"],
        "categories": ["cs.CR", "cs.OS"],
        "published": "2024-01-04",
        "url": "https://arxiv.org/abs/2401.0003",
    },
    {
        "id": "2401.0004",
        "title": "Graph Neural Networks for Malware Family Classification",
        "abstract": "A graph learning approach to classify malware families from API call graphs, improving F1 over baselines.",
        "authors": ["F. Xu"],
        "categories": ["cs.CR", "cs.LG"],
        "published": "2024-01-05",
        "url": "https://arxiv.org/abs/2401.0004",
    },
    {
        "id": "2401.0005",
        "title": "Zero-Knowledge Proofs for Private Query Auditing",
        "abstract": "Private query auditing with zero-knowledge proofs, enabling provable compliance without revealing logs.",
        "authors": ["G. Ma"],
        "categories": ["cs.CR"],
        "published": "2024-01-06",
        "url": "https://arxiv.org/abs/2401.0005",
    },
]


class SearchMockArgs(BaseModel):
    query: str = Field(default="", description="关键词，匹配标题与摘要")
    limit: int = Field(default=5, ge=1, le=20, description="返回条数上限")


class SearchMockTool:
    name = "search_mock"
    description = "从内置 Mock 论文库检索（离线可复现）"
    args_model = SearchMockArgs
    permission = PermissionLevel.ALLOW

    def __init__(self, papers: list[dict[str, Any]] | None = None) -> None:
        self.papers = papers or MOCK_PAPERS
        self.call_count = 0

    async def __call__(self, query: str = "", limit: int = 5) -> ToolResult:
        self.call_count += 1
        q = (query or "").lower().strip()
        if q:
            hits = [
                p
                for p in self.papers
                if q in p["title"].lower() or q in p["abstract"].lower() or any(q in c.lower() for c in p["categories"])
            ]
        else:
            hits = list(self.papers)
        return ToolResult(ok=True, data=hits[:limit])


class SearchArxivArgs(BaseModel):
    query: str = Field(default="cat:cs.CR", description="arXiv 查询串")
    limit: int = Field(default=5, ge=1, le=20, description="返回条数上限")
    base_url: str = Field(default="https://export.arxiv.org/api/query", description="arXiv API 地址")


_ARXIV_NS = {"a": "http://www.w3.org/2005/Atom"}


class SearchArxivTool:
    name = "search_arxiv"
    description = "从 arXiv 检索最新论文（需域名白名单）"
    args_model = SearchArxivArgs
    permission = PermissionLevel.ALLOW

    def __init__(
        self,
        transport: httpx.AsyncBaseTransport | None = None,
        *,
        min_interval: float = 3.0,
        cache_dir: str | Path | None = None,
        degrade_to_mock: bool = True,
        clock=time.monotonic,
        sleep=asyncio.sleep,
    ) -> None:
        self._transport = transport
        self.min_interval = min_interval
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.degrade_to_mock = degrade_to_mock
        self._clock = clock
        self._sleep = sleep
        self._last_request_at: float | None = None
        self._cache: dict[tuple[str, int], list[dict[str, Any]]] = {}
        self.call_count = 0
        self.cache_hits = 0
        self.degraded = 0

    # -- 缓存 -----------------------------------------------------------
    def _cache_key(self, query: str, limit: int) -> tuple[str, int]:
        return (query, limit)

    def _disk_path(self, query: str, limit: int) -> Path | None:
        if self.cache_dir is None:
            return None
        raw = f"{query}\x00{limit}".encode("utf-8")
        digest = hashlib.sha256(raw).hexdigest()[:16]
        return self.cache_dir / f"arxiv_{digest}.json"

    def _load_cache(self, query: str, limit: int) -> list[dict[str, Any]] | None:
        key = self._cache_key(query, limit)
        if key in self._cache:
            return self._cache[key]
        path = self._disk_path(query, limit)
        if path is not None and path.exists():
            try:
                papers = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(papers, list):
                    self._cache[key] = papers
                    return papers
            except (OSError, ValueError):
                pass
        return None

    def _store_cache(self, query: str, limit: int, papers: list[dict[str, Any]]) -> None:
        self._cache[self._cache_key(query, limit)] = papers
        path = self._disk_path(query, limit)
        if path is not None:
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(papers, ensure_ascii=False), encoding="utf-8")
            except OSError:
                pass

    # -- 限速 -----------------------------------------------------------
    async def _respect_rate_limit(self) -> None:
        if self._last_request_at is not None:
            elapsed = self._clock() - self._last_request_at
            wait = self.min_interval - elapsed
            if wait > 0:
                await self._sleep(wait)
        self._last_request_at = self._clock()

    async def __call__(
        self, query: str = "cat:cs.CR", limit: int = 5, base_url: str = "https://export.arxiv.org/api/query"
    ) -> ToolResult:
        self.call_count += 1
        cached = self._load_cache(query, limit)
        if cached is not None:
            self.cache_hits += 1
            return ToolResult(ok=True, data=cached[:limit])

        params = {"search_query": query, "start": 0, "max_results": limit, "sortBy": "submittedDate", "sortOrder": "descending"}
        try:
            await self._respect_rate_limit()
            async with httpx.AsyncClient(timeout=30, transport=self._transport) as client:
                r = await client.get(base_url, params=params)
                r.raise_for_status()
                text = r.text
            papers = parse_arxiv_atom(text)[:limit]
        except Exception as exc:  # 网络/解析失败 → 降级或标准化失败
            if self.degrade_to_mock:
                self.degraded += 1
                papers = _mock_fallback(query, limit)
                return ToolResult(ok=True, data=papers, error=f"arxiv degraded to mock: {exc}")
            return ToolResult(ok=False, error=f"arxiv fetch failed: {exc}")

        self._store_cache(query, limit, papers)
        return ToolResult(ok=True, data=papers)


def _mock_fallback(query: str, limit: int) -> list[dict[str, Any]]:
    """arXiv 不可用时的 Mock 降级：复用 SearchMockTool 的匹配逻辑（同步、无网络）。"""
    q = (query or "").lower().strip()
    candidates: list[dict[str, Any]] = list(MOCK_PAPERS)
    if q:
        hits = [
            p
            for p in candidates
            if q in p["title"].lower() or q in p["abstract"].lower() or any(q in c.lower() for c in p["categories"])
        ]
        # 查询串（如 ``cat:cs.CR``）通常匹配不到自然语言关键词，命中为空时退回全量
        if hits:
            candidates = hits
    return candidates[:limit]


def parse_arxiv_atom(xml_text: str) -> list[dict[str, Any]]:
    root = ET.fromstring(xml_text)
    out: list[dict[str, Any]] = []
    for entry in root.findall("a:entry", _ARXIV_NS):
        def _txt(tag: str) -> str:
            el = entry.find(tag, _ARXIV_NS)
            return (el.text or "").strip() if el is not None else ""

        aid = _txt("a:id").rsplit("/", 1)[-1]
        out.append(
            {
                "id": aid,
                "title": " ".join(_txt("a:title").split()),
                "abstract": " ".join(_txt("a:summary").split()),
                "authors": [a.findtext("a:name", default="", namespaces=_ARXIV_NS) for a in entry.findall("a:author", _ARXIV_NS)],
                "categories": [c.get("term", "") for c in entry.findall("a:category", _ARXIV_NS)],
                "published": _txt("a:published")[:10],
                "url": _txt("a:id"),
            }
        )
    return out


search_mock_tool = SearchMockTool()
search_arxiv_tool = SearchArxivTool()
