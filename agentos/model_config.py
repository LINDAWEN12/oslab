"""模型配置与 OpenAI-compatible 客户端（契约 §2）。

- ``ModelConfig``：只改配置即可切换模型（deepseek / gpt-4o-mini / 任意 OpenAI 兼容端点）。
- ``LLMClient.chat``：**永不抛异常**；网络/接口错误转换为 ``finish_reason=ERROR``。
- 内置重试 + 指数退避，保留 ``Retry-After`` 语义。
"""

from __future__ import annotations

import asyncio
import json
import random
from dataclasses import dataclass
from typing import Any

import httpx

from agentos.types import FinishReason, LLMResponse, ToolCall

__all__ = ["ModelConfig", "OpenAICompatibleClient", "HttpTransport", "MalformedResponse"]


@dataclass
class ModelConfig:
    base_url: str
    api_key: str
    model_name: str
    temperature: float = 0.2
    max_tokens: int | None = None


class MalformedResponse(RuntimeError):
    """可重试的响应解析错误。"""


class HttpTransport:
    """薄封装 httpx，便于测试替换。"""

    def __init__(self, timeout: float = 60.0) -> None:
        self._client = httpx.AsyncClient(timeout=timeout)

    async def post(self, url: str, *, headers: dict, json_body: dict) -> "TransportResponse":
        r = await self._client.post(url, headers=headers, json=json_body)
        return TransportResponse(status=r.status_code, headers=dict(r.headers), data=r.json())

    async def aclose(self) -> None:
        await self._client.aclose()


@dataclass
class TransportResponse:
    status: int
    headers: dict[str, str]
    data: dict[str, Any]


class OpenAICompatibleClient:
    """OpenAI-compatible ``chat/completions`` 客户端。"""

    def __init__(
        self,
        cfg: ModelConfig,
        *,
        transport: Any | None = None,
        retry: int = 2,
        backoff_base: float = 1.0,
        sleep=asyncio.sleep,
    ) -> None:
        self.cfg = cfg
        self.retry = retry
        self.backoff_base = backoff_base
        self._transport = transport or HttpTransport()
        self._sleep = sleep
        self.last_error: str | None = None

    # ------------------------------------------------------------------
    def _url(self) -> str:
        base = self.cfg.base_url.rstrip("/")
        if base.endswith("/chat/completions"):
            return base
        return f"{base}/chat/completions"

    def _body(self, messages: list[dict], tools: list[dict] | None) -> dict:
        body: dict[str, Any] = {
            "model": self.cfg.model_name,
            "messages": messages,
            "temperature": self.cfg.temperature,
        }
        if self.cfg.max_tokens is not None:
            body["max_tokens"] = self.cfg.max_tokens
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        return body

    # ------------------------------------------------------------------
    async def chat(self, messages: list[dict], tools: list[dict] | None = None) -> LLMResponse:
        headers = {
            "Authorization": f"Bearer {self.cfg.api_key}",
            "Content-Type": "application/json",
        }
        body = self._body(messages, tools)
        last_err: Exception | None = None

        for attempt in range(self.retry + 1):
            try:
                resp = await self._transport.post(self._url(), headers=headers, json_body=body)
                self._raise_for_status(resp)
                return self._parse(resp.data)
            except (httpx.HTTPError, MalformedResponse, KeyError, ValueError, IndexError) as exc:
                last_err = exc
                if attempt >= self.retry:
                    break
                await self._sleep(self._backoff(attempt, locals().get("resp")))
            except Exception as exc:  # 网络库未预期异常同样收敛为 ERROR
                last_err = exc
                if attempt >= self.retry:
                    break
                await self._sleep(self._backoff(attempt, None))

        self.last_error = str(last_err)
        return LLMResponse(
            content=None,
            tool_calls=[],
            finish_reason=FinishReason.ERROR,
            usage={"prompt": 0, "completion": 0, "total": 0},
        )

    # ------------------------------------------------------------------
    def _raise_for_status(self, resp: TransportResponse) -> None:
        if 200 <= resp.status < 300:
            return
        if resp.status in (408, 409, 429) or resp.status >= 500:
            raise MalformedResponse(f"http {resp.status}: {resp.data}")
        # 4xx（鉴权/参数）不可重试，但仍收敛为 ERROR
        raise MalformedResponse(f"http {resp.status}: {resp.data}")

    def _backoff(self, attempt: int, resp: TransportResponse | None) -> float:
        if resp is not None:
            ra = resp.headers.get("retry-after") or resp.headers.get("Retry-After")
            if ra:
                try:
                    return float(ra)
                except ValueError:
                    pass
        base = self.backoff_base * (2**attempt)
        return base + random.uniform(0, base * 0.1)

    def _parse(self, data: dict[str, Any]) -> LLMResponse:
        choice = (data.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        content = msg.get("content")
        # 兼容 deepseek-reasoner 等返回的 reasoning_content：仅保留正式 content，
        # 推理内容（reasoning_content）不进入消息/记忆，避免污染上下文与工具解析。
        # 若正式 content 为空但存在 reasoning_content，也不回填（保持契约：content 可为 None）。
        raw_calls = msg.get("tool_calls") or []
        calls: list[ToolCall] = []
        for i, c in enumerate(raw_calls):
            fn = c.get("function") or {}
            args = fn.get("arguments")
            # 部分 gateway 会把 arguments 直接给成对象；统一序列化为字符串契约。
            if isinstance(args, (dict, list)):
                args = json.dumps(args, ensure_ascii=False)
            calls.append(
                ToolCall(
                    id=c.get("id") or f"call_{i}",
                    name=fn.get("name", ""),
                    arguments=args or "{}",
                )
            )
        fr_raw = choice.get("finish_reason")
        if calls:
            fr = FinishReason.TOOL
        elif fr_raw == "length":
            fr = FinishReason.LENGTH
        elif fr_raw in (None, "", "stop", "end_turn"):
            fr = FinishReason.STOP
        else:
            fr = FinishReason.STOP
        usage_raw = data.get("usage") or {}
        usage = {
            "prompt": int(usage_raw.get("prompt_tokens", 0) or 0),
            "completion": int(usage_raw.get("completion_tokens", 0) or 0),
            "total": int(usage_raw.get("total_tokens", 0) or 0),
        }
        if usage["total"] == 0:
            usage["total"] = usage["prompt"] + usage["completion"]
        return LLMResponse(content=content, tool_calls=calls, finish_reason=fr, usage=usage)


def dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False)
