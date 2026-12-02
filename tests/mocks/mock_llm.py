"""可预设响应的 MockLLM（契约测试 / 离线开发用）。"""

from __future__ import annotations

from typing import Any

from agentos.types import FinishReason, LLMResponse, ToolCall


def tool_call(name: str, arguments: str, id: str | None = None) -> ToolCall:
    """便捷构造工具调用。"""
    return ToolCall(id=id or f"call_{name}_{abs(hash(arguments)) % 10_000}", name=name, arguments=arguments)


def answer(text: str) -> LLMResponse:
    return LLMResponse(content=text, tool_calls=[], finish_reason=FinishReason.STOP, usage={"prompt": 10, "completion": 5, "total": 15})


def tool_calls(*calls: ToolCall) -> LLMResponse:
    return LLMResponse(content=None, tool_calls=list(calls), finish_reason=FinishReason.TOOL, usage={"prompt": 12, "completion": 6, "total": 18})


class MockLLM:
    """按顺序返回预设响应；记录每次调用的入参。

    - ``responses``: 预设响应列表（耗尽后重复最后一个）。
    - ``calls``: 每次 ``chat`` 的 ``(messages, tools)`` 记录。
    - ``raise_on``: 可选，指定第 n 次调用（0-based）抛出异常，用于验证 Runtime 兜底。
    """

    def __init__(self, responses: list[LLMResponse] | None = None) -> None:
        self.responses: list[LLMResponse] = list(responses or [])
        self.calls: list[dict[str, Any]] = []
        self.raise_on: set[int] = set()

    def push(self, resp: LLMResponse) -> "MockLLM":
        self.responses.append(resp)
        return self

    @property
    def call_count(self) -> int:
        return len(self.calls)

    async def chat(self, messages: list[dict], tools: list[dict] | None = None) -> LLMResponse:
        idx = len(self.calls)
        self.calls.append({"messages": [dict(m) for m in messages], "tools": tools})
        if idx in self.raise_on:
            raise RuntimeError(f"mock llm boom at call {idx}")
        if not self.responses:
            return LLMResponse(content="(no scripted response)", tool_calls=[], finish_reason=FinishReason.STOP, usage={})
        return self.responses[min(idx, len(self.responses) - 1)]
