"""真实 LLM 冒烟脚本：验证 OpenAI-compatible 端点（含 DeepSeek）是否联调成功。

用法（在仓库根执行，自动加载 ``.env`` / 环境变量）：

    python -m scripts.smoke_llm
    python -m scripts.smoke_llm --tools          # 额外测试 tool_calls 解析
    python -m scripts.smoke_llm --json           # 只输出 JSON，便于脚本/CI 使用

脚本永不抛异常到调用方：任何失败都以 ``exit code 1`` + 诊断信息返回，
方便作为 CI / 答辩前自检的“一键探活”。

检查项：
1. 配置是否齐全（``LLM_BASE_URL`` / ``LLM_API_KEY`` / ``LLM_MODEL_NAME``）；
2. 一次最简单的 ``chat`` 调用是否成功（``finish_reason != error``）；
3. 用量统计（prompt / completion / total tokens）是否可读；
4. 可选：带 tools 的调用是否能把 ``tool_calls`` 解析成结构化 ``ToolCall``。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from typing import Any

from agentos.config import PROJECT_ROOT, load_settings
from agentos.model_config import ModelConfig, OpenAICompatibleClient
from agentos.types import FinishReason

# ----------------------------------------------------------------------
# 一个最小的 tool 定义，用于验证 gateway 是否正确透传 tool_calls
# ----------------------------------------------------------------------
_SMOKE_TOOL = {
    "type": "function",
    "function": {
        "name": "echo",
        "description": "回显给定文本，仅用于探活。",
        "parameters": {
            "type": "object",
            "properties": {"text": {"type": "string", "description": "要回显的文本"}},
            "required": ["text"],
        },
    },
}


def _mask(key: str) -> str:
    """对 API Key 做脱敏，避免打印到日志/终端。"""
    if not key:
        return "<空>"
    if len(key) <= 8:
        return key[:2] + "***"
    return f"{key[:4]}***{key[-4:]}"


def _check_config(settings) -> list[str]:
    problems: list[str] = []
    if not settings.model.base_url:
        problems.append("LLM_BASE_URL 未设置（.env 或环境变量）")
    if not settings.model.api_key:
        problems.append("LLM_API_KEY 未设置（.env 或环境变量）")
    if not settings.model.model_name:
        problems.append("LLM_MODEL_NAME 未设置")
    return problems


async def _run(tools: bool) -> dict[str, Any]:
    settings = load_settings()
    report: dict[str, Any] = {
        "ok": False,
        "base_url": settings.model.base_url,
        "model_name": settings.model.model_name,
        "api_key": _mask(settings.model.api_key),
        "checks": {},
    }

    problems = _check_config(settings)
    if problems:
        report["error"] = "；".join(problems)
        report["checks"]["config"] = False
        return report
    report["checks"]["config"] = True

    client = OpenAICompatibleClient(
        ModelConfig(
            base_url=settings.model.base_url,
            api_key=settings.model.api_key,
            model_name=settings.model.model_name,
            temperature=0.0,
            max_tokens=64,
        ),
        retry=1,
        backoff_base=0.5,
    )

    messages = [
        {"role": "system", "content": "你是一个测试助手，只回复一个词。"},
        {"role": "user", "content": "用一句话回答：1+1 等于几？"},
    ]
    resp = await client.chat(messages)
    report["checks"]["chat"] = resp.finish_reason is not FinishReason.ERROR
    report["finish_reason"] = resp.finish_reason.value
    report["content"] = (resp.content or "")[:200]
    report["usage"] = resp.usage
    if resp.finish_reason is FinishReason.ERROR:
        report["error"] = client.last_error or "chat 调用失败（未知错误）"
        return report

    if tools:
        tool_messages = [
            {"role": "system", "content": "你可以调用 echo 工具。"},
            {"role": "user", "content": "请调用 echo 工具回显文本 'ping'。"},
        ]
        tresp = await client.chat(tool_messages, tools=[_SMOKE_TOOL])
        report["checks"]["tools"] = tresp.finish_reason is FinishReason.TOOL
        report["tool_calls"] = [
            {"id": c.id, "name": c.name, "arguments": c.arguments} for c in tresp.tool_calls
        ]
        if tresp.finish_reason is FinishReason.ERROR:
            report["checks"]["tools"] = False
            report["tool_error"] = client.last_error

    report["ok"] = all(report["checks"].values())
    return report


def main(argv: list[str] | None = None) -> int:
    # 与 CLI 一致：锚定仓库根，使 .env / config.yaml 的查找稳定
    os.chdir(PROJECT_ROOT)
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tools", action="store_true", help="额外验证 tool_calls 解析")
    parser.add_argument("--json", action="store_true", help="只输出 JSON 报告")
    args = parser.parse_args(argv)

    report = asyncio.run(_run(tools=args.tools))

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("=== LLM 冒烟检查 ===")
        print(f"base_url : {report['base_url'] or '<空>'}")
        print(f"model    : {report['model_name'] or '<空>'}")
        print(f"api_key  : {report['api_key']}")
        for name, passed in report.get("checks", {}).items():
            print(f"[{'PASS' if passed else 'FAIL'}] {name}")
        if report.get("content"):
            print(f"content  : {report['content']!r}")
        if report.get("usage"):
            print(f"usage    : {report['usage']}")
        if "tool_calls" in report:
            print(f"tool_calls: {report['tool_calls']}")
        if report.get("ok"):
            print("结果: OK")
        else:
            print(f"结果: FAILED  {report.get('error', '')}")

    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
