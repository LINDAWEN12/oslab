"""Deterministic offline model script used by the repeatable demo."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

from agentos.tools.search import MOCK_PAPERS
from agentos.types import FinishReason, LLMResponse, ToolCall


class PaperDemoModel:
    def __init__(self, *, run_date: date | None = None, report_dir: str | Path = "./workspace/reports") -> None:
        self.report_dir = str(report_dir)
        self.reset(run_date or date.today())

    def reset(self, run_date: date) -> None:
        day = run_date.isoformat()
        selected = MOCK_PAPERS[:2]
        content = "\n".join(
            [
                f"# 网络安全论文日报（{day}）",
                "",
                "## 值得关注",
                *[
                    f"- **{paper['title']}**：{paper['abstract']}"
                    for paper in selected
                ],
                "",
                "本简报由离线演示模型生成，论文数据来自内置 Mock 数据集。",
            ]
        )
        self.responses = [
            self._tool("fetch_papers", {"query": "cat:cs.CR", "limit": 5}),
            self._answer("Collector 已完成论文抓取。"),
            self._tool("get_pool", {"limit": 10}),
            self._tool("save_draft", {"papers": selected}),
            self._answer("Reader 已筛选并保存两篇论文摘要。"),
            self._tool("get_draft", {}),
            self._tool(
                "write_brief",
                {"date": day, "content": content, "report_dir": self.report_dir},
            ),
            self._answer("Writer 已生成每日简报。"),
        ]
        self.calls = 0

    async def chat(self, messages: list[dict], tools: list[dict] | None = None) -> LLMResponse:
        if self.calls >= len(self.responses):
            return self._answer("演示流程已完成。")
        response = self.responses[self.calls]
        self.calls += 1
        return response

    @staticmethod
    def _tool(name: str, args: dict[str, Any]) -> LLMResponse:
        return LLMResponse(
            content=None,
            tool_calls=[
                ToolCall(
                    id=f"demo-{name}",
                    name=name,
                    arguments=json.dumps(args, ensure_ascii=False),
                )
            ],
            finish_reason=FinishReason.TOOL,
            usage={"prompt": 20, "completion": 8, "total": 28},
        )

    @staticmethod
    def _answer(text: str) -> LLMResponse:
        return LLMResponse(
            content=text,
            tool_calls=[],
            finish_reason=FinishReason.STOP,
            usage={"prompt": 20, "completion": 8, "total": 28},
        )
