"""分工 A：真实 LLM 冒烟脚本（scripts/smoke_llm.py）单元测试。

不联网：通过 monkeypatch 替换 ``load_settings`` 与 ``OpenAICompatibleClient``，
验证冒烟脚本的配置校验、脱敏、happy path 与 tool 路径。
"""

from __future__ import annotations

import scripts.smoke_llm as smoke
from agentos.types import FinishReason, LLMResponse, ToolCall


class _FakeModelSettings:
    def __init__(self, base_url="https://api.deepseek.com/v1", api_key="sk-abcdef123456", model_name="deepseek-chat"):
        self.base_url = base_url
        self.api_key = api_key
        self.model_name = model_name
        self.temperature = 0.0
        self.max_tokens = None


class _FakeSettings:
    def __init__(self, model=None):
        self.model = model or _FakeModelSettings()


class _FakeClient:
    """按调用顺序返回预设 LLMResponse。"""

    def __init__(self, *responses):
        self._responses = list(responses)
        self.last_error = None
        self.calls = 0

    async def chat(self, messages, tools=None):
        self.calls += 1
        return self._responses.pop(0) if len(self._responses) > 1 else self._responses[0]


def test_mask_redacts_key():
    assert smoke._mask("") == "<空>"
    assert smoke._mask("short") == "sh***"
    masked = smoke._mask("sk-abcdef123456")
    assert masked.startswith("sk-a") and masked.endswith("3456")
    assert "abcdef" not in masked


def test_check_config_reports_missing_fields():
    problems = smoke._check_config(_FakeSettings(_FakeModelSettings(base_url="", api_key="", model_name="")))
    assert len(problems) == 3
    assert smoke._check_config(_FakeSettings()) == []


async def test_run_fails_gracefully_without_config(monkeypatch):
    monkeypatch.setattr(smoke, "load_settings", lambda: _FakeSettings(_FakeModelSettings(base_url="", api_key="")))
    report = await smoke._run(tools=False)
    assert report["ok"] is False
    assert report["checks"]["config"] is False
    assert "未设置" in report["error"]


async def test_run_happy_path(monkeypatch):
    ok = LLMResponse(content="2", tool_calls=[], finish_reason=FinishReason.STOP, usage={"prompt": 1, "completion": 1, "total": 2})
    monkeypatch.setattr(smoke, "load_settings", lambda: _FakeSettings())
    monkeypatch.setattr(smoke, "OpenAICompatibleClient", lambda *a, **k: _FakeClient(ok))
    report = await smoke._run(tools=False)
    assert report["ok"] is True
    assert report["checks"]["chat"] is True
    assert report["content"] == "2"
    assert "tools" not in report["checks"]


async def test_run_tool_path(monkeypatch):
    tool = LLMResponse(
        content=None,
        tool_calls=[ToolCall(id="c1", name="echo", arguments='{"text": "ping"}')],
        finish_reason=FinishReason.TOOL,
        usage={},
    )
    chat_ok = LLMResponse(content="ok", tool_calls=[], finish_reason=FinishReason.STOP, usage={})
    # 第 1 次 chat（探活）→ chat_ok；第 2 次 chat（tool 路径）→ tool 响应
    monkeypatch.setattr(smoke, "load_settings", lambda: _FakeSettings())
    monkeypatch.setattr(smoke, "OpenAICompatibleClient", lambda *a, **k: _FakeClient(chat_ok, tool))
    report = await smoke._run(tools=True)
    assert report["ok"] is True
    assert report["checks"]["tools"] is True
    assert report["tool_calls"] == [{"id": "c1", "name": "echo", "arguments": '{"text": "ping"}'}]


async def test_run_chat_error(monkeypatch):
    err = LLMResponse(content=None, tool_calls=[], finish_reason=FinishReason.ERROR, usage={})
    client = _FakeClient(err)
    client.last_error = "boom"
    monkeypatch.setattr(smoke, "load_settings", lambda: _FakeSettings())
    monkeypatch.setattr(smoke, "OpenAICompatibleClient", lambda *a, **k: client)
    report = await smoke._run(tools=False)
    assert report["ok"] is False
    assert report["checks"]["chat"] is False
    assert "boom" in report["error"]
