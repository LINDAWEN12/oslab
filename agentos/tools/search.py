"""论文检索工具：Mock 数据源 + 可选真实 arXiv。

- ``search_mock``：从内置 fixtures 检索（离线、可复现，演示/实验默认使用）；
- ``search_arxiv``：真实 ``export.arxiv.org``，权限引擎按域名白名单判定。
"""

from __future__ import annotations

import asyncio
import xml.etree.ElementTree as ET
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

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._transport = transport

    async def __call__(
        self, query: str = "cat:cs.CR", limit: int = 5, base_url: str = "https://export.arxiv.org/api/query"
    ) -> ToolResult:
        params = {"search_query": query, "start": 0, "max_results": limit, "sortBy": "submittedDate", "sortOrder": "descending"}
        try:
            async with httpx.AsyncClient(timeout=30, transport=self._transport) as client:
                r = await client.get(base_url, params=params)
                r.raise_for_status()
                text = r.text
        except Exception as exc:  # 网络失败标准化为 tool 失败（由 Runtime 决策）
            return ToolResult(ok=False, error=f"arxiv fetch failed: {exc}")
        papers = parse_arxiv_atom(text)
        return ToolResult(ok=True, data=papers[:limit])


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
