"""分工 A 稳健化测试：arXiv 缓存命中 / 降级路径 / 限速。

全部离线：用 ``httpx.MockTransport`` 或注入 fake transport，绝不真正联网。
``clock``/``sleep`` 可注入，使限速断言可在毫秒级完成。
"""

from __future__ import annotations

import json

import httpx

from agentos.tools.search import MOCK_PAPERS, SearchArxivTool, parse_arxiv_atom


# ----------------------------------------------------------------------
# 构造一个最小的 arXiv Atom 响应
# ----------------------------------------------------------------------
def _atom(entries: int = 2) -> str:
    items = []
    for i in range(entries):
        items.append(
            f"""
  <entry>
    <id>http://arxiv.org/abs/2501.{i:04d}v1</id>
    <published>2025-01-0{i + 1}T00:00:00Z</published>
    <title>Sample Paper {i}</title>
    <summary>  Abstract   number {i}  </summary>
    <author><name>Author {i}</name></author>
    <category term="cs.CR" />
  </entry>"""
        )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">{"".join(items)}
</feed>"""


def _ok_transport(xml: str, counter: dict | None = None) -> httpx.MockTransport:
    counter = counter if counter is not None else {"n": 0}

    async def handler(request: httpx.Request) -> httpx.Response:
        counter["n"] += 1
        return httpx.Response(200, text=xml)

    return httpx.MockTransport(handler)


def _failing_transport(counter: dict | None = None) -> httpx.MockTransport:
    counter = counter if counter is not None else {"n": 0}

    async def handler(request: httpx.Request) -> httpx.Response:
        counter["n"] += 1
        raise httpx.ConnectError("boom", request=request)

    return httpx.MockTransport(handler)


# ----------------------------------------------------------------------
# parse_arxiv_atom 基础正确性
# ----------------------------------------------------------------------
def test_parse_arxiv_atom_extracts_fields():
    papers = parse_arxiv_atom(_atom(entries=2))
    assert len(papers) == 2
    assert papers[0]["id"] == "2501.0000v1"
    assert papers[0]["title"] == "Sample Paper 0"
    assert papers[0]["abstract"] == "Abstract number 0"  # 空白已归一
    assert papers[0]["authors"] == ["Author 0"]
    assert papers[0]["categories"] == ["cs.CR"]
    assert papers[0]["published"] == "2025-01-01"


# ----------------------------------------------------------------------
# 缓存命中：内存缓存 / 磁盘缓存
# ----------------------------------------------------------------------
async def test_memory_cache_hit_avoids_second_request():
    counter = {"n": 0}
    tool = SearchArxivTool(transport=_ok_transport(_atom(2), counter), min_interval=0)
    first = await tool(query="cat:cs.CR", limit=5)
    second = await tool(query="cat:cs.CR", limit=5)

    assert first.ok and second.ok
    assert counter["n"] == 1  # 第二次命中内存缓存，未再发请求
    assert tool.cache_hits == 1
    assert tool.call_count == 2


async def test_disk_cache_survives_new_instance(tmp_path):
    counter = {"n": 0}
    tool1 = SearchArxivTool(
        transport=_ok_transport(_atom(3), counter), min_interval=0, cache_dir=tmp_path
    )
    first = await tool1(query="cat:cs.CR", limit=5)
    assert first.ok
    assert counter["n"] == 1
    # 磁盘上应存在缓存文件
    assert list(tmp_path.glob("arxiv_*.json"))

    # 新实例 + 断网 transport：仍应从磁盘缓存命中，不发请求
    tool2 = SearchArxivTool(
        transport=_failing_transport(), min_interval=0, cache_dir=tmp_path
    )
    second = await tool2(query="cat:cs.CR", limit=5)
    assert second.ok
    assert second.data == first.data
    assert tool2.cache_hits == 1


async def test_disk_cache_file_is_readable_list(tmp_path):
    tool = SearchArxivTool(transport=_ok_transport(_atom(2)), min_interval=0, cache_dir=tmp_path)
    await tool(query="cat:cs.CR", limit=5)
    cache_file = next(tmp_path.glob("arxiv_*.json"))
    payload = json.loads(cache_file.read_text(encoding="utf-8"))
    assert isinstance(payload, list) and len(payload) == 2


# ----------------------------------------------------------------------
# 降级路径
# ----------------------------------------------------------------------
async def test_failure_degrades_to_mock_by_default():
    tool = SearchArxivTool(transport=_failing_transport(), min_interval=0)
    result = await tool(query="cat:cs.CR", limit=3)
    assert result.ok is True
    assert result.error and "degraded" in result.error
    assert tool.degraded == 1
    # 降级数据来自内置 mock 池
    assert len(result.data) == 3
    assert all(p["id"] in {m["id"] for m in MOCK_PAPERS} for p in result.data)


async def test_failure_without_degrade_returns_error():
    tool = SearchArxivTool(
        transport=_failing_transport(), min_interval=0, degrade_to_mock=False
    )
    result = await tool(query="cat:cs.CR", limit=3)
    assert result.ok is False
    assert result.error and "failed" in result.error
    assert tool.degraded == 0


async def test_degraded_result_is_not_cached():
    """降级数据不应写入缓存：恢复网络后应重新真实抓取。"""
    # 首次：断网 → 降级
    counter = {"n": 0}
    tool = SearchArxivTool(transport=_failing_transport(counter), min_interval=0)
    first = await tool(query="cat:cs.CR", limit=2)
    assert first.ok and "degraded" in (first.error or "")
    # 第二次换成功 transport（同一实例改为复用 transport 不现实，用新实例验证不缓存）
    tool2 = SearchArxivTool(transport=_ok_transport(_atom(2), counter), min_interval=0)
    second = await tool2(query="cat:cs.CR", limit=2)
    assert second.ok
    assert "degraded" not in (second.error or "")
    assert tool2.cache_hits == 0
    assert counter["n"] == 2  # 两次都真正发了请求


# ----------------------------------------------------------------------
# 限速
# ----------------------------------------------------------------------
async def test_rate_limit_sleeps_between_requests():
    now = {"t": 0.0}
    sleeps: list[float] = []

    def clock() -> float:
        return now["t"]

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        now["t"] += seconds

    tool = SearchArxivTool(
        transport=_ok_transport(_atom(1)),
        min_interval=3.0,
        clock=clock,
        sleep=fake_sleep,
    )
    # 不同 query，避免缓存命中；第 1 次请求后时间未推进 → 第 2 次需等待约 3s
    await tool(query="cat:cs.A", limit=1)
    await tool(query="cat:cs.B", limit=1)
    assert sleeps and sleeps[0] > 0
    assert abs(sleeps[0] - 3.0) < 1e-6


async def test_rate_limit_no_sleep_when_interval_elapsed():
    now = {"t": 0.0}
    sleeps: list[float] = []

    def clock() -> float:
        return now["t"]

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        now["t"] += seconds

    tool = SearchArxivTool(
        transport=_ok_transport(_atom(1)), min_interval=3.0, clock=clock, sleep=fake_sleep
    )
    await tool(query="cat:cs.A", limit=1)
    now["t"] += 10.0  # 模拟间隔已过
    await tool(query="cat:cs.B", limit=1)
    assert sleeps == []  # 无需等待
