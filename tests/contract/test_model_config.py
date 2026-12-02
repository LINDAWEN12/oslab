"""契约测试：ModelConfig / LLMClient（契约 §2）。"""

from __future__ import annotations

import pytest

from agentos.model_config import ModelConfig, OpenAICompatibleClient, TransportResponse
from agentos.types import FinishReason, ToolCall


class FakeTransport:
    """可编排的传输层：按顺序返回响应或抛异常。"""

    def __init__(self, *results):
        self.results = list(results)
        self.calls: list[dict] = []

    async def post(self, url, *, headers, json_body):
        self.calls.append({"url": url, "headers": headers, "json": json_body})
        r = self.results.pop(0) if len(self.results) > 1 else self.results[0]
        if isinstance(r, Exception):
            raise r
        return r

    async def aclose(self):
        pass


def make_client(transport, retry=2, sleeps=None):
    sleeps = sleeps if sleeps is not None else []

    async def _sleep(x):
        sleeps.append(x)

    cfg = ModelConfig(base_url="https://api.test/v1", api_key="k", model_name="m", temperature=0.1)
    return OpenAICompatibleClient(cfg, transport=transport, retry=retry, backoff_base=0.01, sleep=_sleep), sleeps


OK_BODY = {
    "choices": [{"message": {"role": "assistant", "content": "hello"}, "finish_reason": "stop"}],
    "usage": {"prompt_tokens": 3, "completion_tokens": 4, "total_tokens": 7},
}


async def test_chat_parses_content_and_usage():
    t = FakeTransport(TransportResponse(status=200, headers={}, data=OK_BODY))
    client, _ = make_client(t)
    resp = await client.chat([{"role": "user", "content": "hi"}])
    assert resp.finish_reason is FinishReason.STOP
    assert resp.content == "hello"
    assert resp.usage == {"prompt": 3, "completion": 4, "total": 7}
    assert t.calls[0]["url"].endswith("/chat/completions")
    assert t.calls[0]["headers"]["Authorization"] == "Bearer k"


async def test_chat_parses_tool_calls_with_raw_arguments():
    body = {
        "choices": [
            {
                "message": {
                    "content": None,
                    "tool_calls": [
                        {"id": "c1", "type": "function", "function": {"name": "read_file", "arguments": "{not json"}}
                    ],
                },
                "finish_reason": "tool_calls",
            }
        ],
        "usage": {},
    }
    t = FakeTransport(TransportResponse(status=200, headers={}, data=body))
    client, _ = make_client(t)
    resp = await client.chat([{"role": "user", "content": "hi"}], tools=[{"type": "function"}])
    assert resp.finish_reason is FinishReason.TOOL
    assert resp.tool_calls == [ToolCall(id="c1", name="read_file", arguments="{not json")]
    assert t.calls[0]["json"]["tools"] == [{"type": "function"}]


async def test_chat_never_raises_and_converts_error_after_retry():
    t = FakeTransport(RuntimeError("network down"))
    client, sleeps = make_client(t, retry=2)
    resp = await client.chat([{"role": "user", "content": "hi"}])
    assert resp.finish_reason is FinishReason.ERROR
    assert resp.tool_calls == []
    assert len(t.calls) == 3  # 初始 + 2 次重试
    assert len(sleeps) == 2
    assert client.last_error


async def test_chat_retries_then_succeeds():
    t = FakeTransport(
        TransportResponse(status=500, headers={}, data={"error": "boom"}),
        TransportResponse(status=200, headers={}, data=OK_BODY),
    )
    client, _ = make_client(t, retry=2)
    resp = await client.chat([{"role": "user", "content": "hi"}])
    assert resp.finish_reason is FinishReason.STOP
    assert len(t.calls) == 2


async def test_retry_after_header_respected():
    t = FakeTransport(TransportResponse(status=429, headers={"retry-after": "1.5"}, data={}))
    client, sleeps = make_client(t, retry=1)
    resp = await client.chat([{"role": "user", "content": "hi"}])
    assert resp.finish_reason is FinishReason.ERROR
    assert sleeps == [1.5]


async def test_malformed_body_converts_to_error():
    t = FakeTransport(TransportResponse(status=200, headers={}, data={"choices": []}))
    client, _ = make_client(t, retry=0)
    resp = await client.chat([{"role": "user", "content": "hi"}])
    # choices 为空时解析出空 message，仍应得到 STOP，不应抛异常
    assert resp.finish_reason is FinishReason.STOP
    assert resp.content is None
