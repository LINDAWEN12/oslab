"""契约测试：Web API 四视图 + confirm 交互（docs/08 §9）。"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import date

import httpx

from agentos.config import Settings
from agentos.tools.send_email import SENT
from agentos.types import FinishReason, LLMResponse, Task, TaskStatus, ToolCall
from cli.main import _run_demo, build_system
from panel.web import create_app


class ScriptedToolModel:
    """第一次返回工具调用制造 waiting_confirm，确认后续跑返回最终答案。"""

    def __init__(self, name: str, arguments: str) -> None:
        self.name = name
        self.arguments = arguments
        self.calls = 0

    async def chat(self, messages, tools=None):
        self.calls += 1
        if self.calls == 1:
            return LLMResponse(
                content=None,
                tool_calls=[ToolCall(id="web-call", name=self.name, arguments=self.arguments)],
                finish_reason=FinishReason.TOOL,
                usage={"total": 10},
            )
        return LLMResponse(
            content="done", tool_calls=[], finish_reason=FinishReason.STOP, usage={"total": 5}
        )


def make_system(tmp_path):
    settings = Settings()
    settings.storage.db_path = str(tmp_path / "web.sqlite")
    settings.storage.wal = False
    settings.security.workspace_allowlist = [str(tmp_path)]
    settings.app.report_dir = str(tmp_path / "reports")
    return build_system(settings=settings, offline_demo=True)


@asynccontextmanager
async def web_client(system):
    """手动跑 lifespan：保证 system 注入，且所有请求与 runtime 在同一事件循环。"""
    app = create_app(system=system)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client


async def test_web_four_views_after_demo(tmp_path):
    system = make_system(tmp_path)
    try:
        await _run_demo(system, date(2026, 12, 7))
        async with web_client(system) as client:
            assert (await client.get("/api/health")).json()["ok"] is True

            html = await client.get("/")
            assert html.status_code == 200 and "Mini AgentOS" in html.text

            tasks = (await client.get("/api/tasks")).json()["tasks"]
            assert len(tasks) == 3
            assert {t["status"] for t in tasks} == {"done"}
            tid = next(t["id"] for t in tasks if t["id"].endswith("collector"))

            events = (
                await client.get(f"/api/tasks/{tid}/events", params={"limit": 50})
            ).json()["events"]
            assert events and all(e["task_id"] == tid for e in events)

            audit = (await client.get(f"/api/tasks/{tid}/audit")).json()["audit"]
            assert audit and audit[0]["tool"] == "fetch_papers"

            snap = (await client.get(f"/api/tasks/{tid}/snapshots")).json()
            assert snap["steps"] == [1, 2]
            assert snap["latest"] == 2
    finally:
        system.store.close()


async def test_web_confirm_approve_resumes_and_rejects_repeat(tmp_path):
    system = make_system(tmp_path)
    system.runtime.model = ScriptedToolModel("send_email", '{"to": "web-approve@example.test", "subject": "s"}')
    task = Task(id="web-approve", goal="发邮件", agent_profile="Writer")
    try:
        await system.runtime.run(task)
        assert await system.store.get_status(task.id) is TaskStatus.WAITING_CONFIRM

        async with web_client(system) as client:
            listed = (await client.get("/api/tasks")).json()["tasks"]
            assert listed[0]["status"] == "waiting_confirm"

            approved = await client.post(
                f"/api/tasks/{task.id}/confirm", json={"decision": "approve"}
            )
            assert approved.status_code == 200
            assert approved.json()["result"]["status"] == "done"

            again = await client.post(
                f"/api/tasks/{task.id}/confirm", json={"decision": "approve"}
            )
            assert again.status_code == 409

            audit = (await client.get(f"/api/tasks/{task.id}/audit")).json()["audit"]
            assert audit[-1]["decision"] == "approve"
            assert any(rec["to"] == "web-approve@example.test" for rec in SENT)
    finally:
        system.store.close()


async def test_web_confirm_reject_is_terminal_without_side_effect(tmp_path):
    target = "web-reject@example.test"
    system = make_system(tmp_path)
    system.runtime.model = ScriptedToolModel("send_email", f'{{"to": "{target}", "subject": "s"}}')
    task = Task(id="web-reject", goal="发邮件", agent_profile="Writer")
    try:
        await system.runtime.run(task)

        async with web_client(system) as client:
            rejected = await client.post(
                f"/api/tasks/{task.id}/confirm", json={"decision": "reject"}
            )
            assert rejected.status_code == 200
            body = rejected.json()["result"]
            assert body["status"] == "failed"
            assert body["error"] == "confirm_rejected"

            again = await client.post(
                f"/api/tasks/{task.id}/confirm", json={"decision": "reject"}
            )
            assert again.status_code == 409

        assert not any(rec["to"] == target for rec in SENT)
    finally:
        system.store.close()


async def test_web_concurrent_reads_are_safe(tmp_path):
    """并发读同一 SQLite 连接不能触发 sqlite3.InterfaceError（面板轮询 + 多请求并发）。"""
    system = make_system(tmp_path)
    try:
        await _run_demo(system, date(2026, 12, 7))
        async with web_client(system) as client:
            tasks = (await client.get("/api/tasks")).json()["tasks"]
            tid = tasks[0]["id"]

            async def read_once() -> int:
                a, b, c = await asyncio.gather(
                    client.get(f"/api/tasks/{tid}/events?limit=50"),
                    client.get(f"/api/tasks/{tid}/audit"),
                    client.get("/api/tasks"),
                )
                return a.status_code + b.status_code + c.status_code

            codes = await asyncio.gather(*(read_once() for _ in range(15)))
            assert set(codes) == {600}  # 3 个请求各 200
    finally:
        system.store.close()


async def test_web_error_codes(tmp_path):
    system = make_system(tmp_path)
    try:
        await system.store.enqueue(Task(id="pending-task", goal="未开始", agent_profile="default"))
        async with web_client(system) as client:
            assert (await client.get("/api/tasks/missing/events")).status_code == 404
            assert (
                await client.post("/api/tasks/missing/confirm", json={"decision": "approve"})
            ).status_code == 404

            bad_body = await client.post(
                "/api/tasks/pending-task/confirm", json={"decision": "maybe"}
            )
            assert bad_body.status_code == 422

            not_waiting = await client.post(
                "/api/tasks/pending-task/confirm", json={"decision": "approve"}
            )
            assert not_waiting.status_code == 409
    finally:
        system.store.close()
