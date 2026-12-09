"""分工 A：DeepSeek / OpenAI-compatible 解析稳健性补充测试。

覆盖：
- 多个 tool_calls 的完整解析（顺序、id、name、arguments）；
- gateway 缺失 id 时的兜底 call_i；
- dict / list 形态的 arguments 统一序列化为 JSON 字符串；
- None 等异常类型 arguments 归一为 '{}'；
- deepseek-reasoner 的 reasoning_content 不污染 content。
"""

from __future__ import annotations

import json

from agentos.model_config import ModelConfig, OpenAICompatibleClient, TransportResponse
from agentos.types import FinishReason


class FakeTransport:
    def __init__(self, data):
        self._data = data
        self.calls: list[dict] = []

    async def post(self, url, *, headers, json_body):
        self.calls.append({"url": url, "headers": headers, "json": json_body})
        return TransportResponse(status=200, headers={}, data=self._data)

    async def aclose(self):
        pass


def make_client(transport):
    cfg = ModelConfig(base_url="https://api.test/v1", api_key="k", model_name="m", temperature=0.0)
    return OpenAICompatibleClient(cfg, transport=transport, retry=0, backoff_base=0.0)


def _tool_body(tool_calls, finish_reason="tool_calls"):
    return {
        "choices": [{"message": {"content": None, "tool_calls": tool_calls}, "finish_reason": finish_reason}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 2, "total_tokens": 3},
    }


async def test_multiple_tool_calls_parsed_in_order():
    body = _tool_body(
        [
            {"id": "c1", "type": "function", "function": {"name": "read_file", "arguments": '{"path": "a"}'}},
            {"id": "c2", "type": "function", "function": {"name": "write_file", "arguments": '{"path": "b"}'}},
            {"id": "c3", "type": "function", "function": {"name": "search_mock", "arguments": '{"query": "cr"}'}},
        ]
    )
    client = make_client(FakeTransport(body))
    resp = await client.chat([{"role": "user", "content": "hi"}], tools=[{"type": "function"}])
    assert resp.finish_reason is FinishReason.TOOL
    assert [c.id for c in resp.tool_calls] == ["c1", "c2", "c3"]
    assert [c.name for c in resp.tool_calls] == ["read_file", "write_file", "search_mock"]
    assert resp.tool_calls[1].arguments == '{"path": "b"}'


async def test_missing_tool_call_id_generates_fallback():
    body = _tool_body([{"type": "function", "function": {"name": "read_file", "arguments": "{}"}}])
    client = make_client(FakeTransport(body))
    resp = await client.chat([{"role": "user", "content": "hi"}], tools=[{"type": "function"}])
    assert resp.tool_calls[0].id == "call_0"


async def test_dict_arguments_serialized_to_json_string():
    body = _tool_body(
        [{"id": "c1", "type": "function", "function": {"name": "write_file", "arguments": {"path": "b", "content": "x"}}}]
    )
    client = make_client(FakeTransport(body))
    resp = await client.chat([{"role": "user", "content": "hi"}], tools=[{"type": "function"}])
    assert isinstance(resp.tool_calls[0].arguments, str)
    assert json.loads(resp.tool_calls[0].arguments) == {"path": "b", "content": "x"}


async def test_list_arguments_serialized_to_json_string():
    body = _tool_body(
        [{"id": "c1", "type": "function", "function": {"name": "batch", "arguments": [1, 2, 3]}}]
    )
    client = make_client(FakeTransport(body))
    resp = await client.chat([{"role": "user", "content": "hi"}], tools=[{"type": "function"}])
    assert resp.tool_calls[0].arguments == "[1, 2, 3]"


async def test_null_arguments_falls_back_to_empty_json():
    body = _tool_body([{"id": "c1", "type": "function", "function": {"name": "x", "arguments": None}}])
    client = make_client(FakeTransport(body))
    resp = await client.chat([{"role": "user", "content": "hi"}], tools=[{"type": "function"}])
    assert resp.tool_calls[0].arguments == "{}"


async def test_reasoning_content_ignored_keeps_final_content():
    body = {
        "choices": [
            {"message": {"content": "final answer", "reasoning_content": "long CoT ..."}, "finish_reason": "stop"}
        ]
    }
    client = make_client(FakeTransport(body))
    resp = await client.chat([{"role": "user", "content": "hi"}])
    assert resp.content == "final answer"
    assert "reasoning" not in (resp.content or "")


async def test_reasoning_only_content_stays_none():
    body = {"choices": [{"message": {"content": None, "reasoning_content": "thinking..."}, "finish_reason": "stop"}]}
    client = make_client(FakeTransport(body))
    resp = await client.chat([{"role": "user", "content": "hi"}])
    assert resp.content is None
