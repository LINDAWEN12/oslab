"""FastAPI Web 面板（分工 C）：四视图 + 人工确认交互。

路由冻结见 ``docs/08-AI增强路线分工.md`` §9；数据直接复用 ``StateStore`` 的
任务/事件/审计/快照表，确认动作走 ``AgentRuntime.resume``，与 CLI 语义一致。

默认只监听 ``127.0.0.1``，避免把本地 Agent 内核暴露到局域网。
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from agentos.types import TaskStatus

__all__ = ["ConfirmBody", "create_app", "run_web"]

STATIC_DIR = Path(__file__).resolve().parent / "static"


class ConfirmBody(BaseModel):
    decision: Literal["approve", "reject"]
    approved_args: dict[str, Any] | None = None


def _system(request: Request) -> Any:
    return request.app.state.system


def _task_row(task: Any, status: TaskStatus | None, steps: list[int]) -> dict[str, Any]:
    return {
        "id": task.id,
        "goal": task.goal,
        "profile": task.agent_profile,
        "status": status.value if status else None,
        "depends_on": list(task.depends_on or []),
        "step": steps[-1] if steps else 0,
    }


def create_app(system: Any | None = None, *, offline_demo: bool = False) -> FastAPI:
    """构造 ASGI 应用；``system`` 仅测试注入，生产由 lifespan 内部构建。"""
    from cli.main import build_system  # 延迟导入：避免 panel.web ↔ cli.main 循环依赖

    owns_system = system is None

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.system = system or build_system(offline_demo=offline_demo)
        try:
            yield
        finally:
            if owns_system:
                app.state.system.store.close()

    app = FastAPI(title="Mini AgentOS", version="0.1.0", lifespan=lifespan)

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        return {"ok": True, "name": "Mini AgentOS"}

    @app.get("/api/tasks")
    async def list_tasks(request: Request) -> dict[str, Any]:
        store = _system(request).store
        rows = []
        for task in await store.all_tasks():
            status = await store.get_status(task.id)
            steps = await store.list_snapshots(task.id)
            rows.append(_task_row(task, status, steps))
        return {"tasks": rows}

    @app.get("/api/tasks/{task_id}/events")
    async def task_events(
        request: Request,
        task_id: str,
        limit: int = Query(200, ge=1, le=1000),
    ) -> dict[str, Any]:
        store = _system(request).store
        if await store.get_status(task_id) is None:
            raise HTTPException(status_code=404, detail="unknown task")
        events = await store.events_history(task_id=task_id, limit=limit)
        return {"task_id": task_id, "events": events}

    @app.get("/api/tasks/{task_id}/audit")
    async def task_audit(request: Request, task_id: str) -> dict[str, Any]:
        store = _system(request).store
        if await store.get_status(task_id) is None:
            raise HTTPException(status_code=404, detail="unknown task")
        return {"task_id": task_id, "audit": await store.audit_log(task_id)}

    @app.get("/api/tasks/{task_id}/snapshots")
    async def task_snapshots(request: Request, task_id: str) -> dict[str, Any]:
        store = _system(request).store
        if await store.get_status(task_id) is None:
            raise HTTPException(status_code=404, detail="unknown task")
        steps = await store.list_snapshots(task_id)
        return {"task_id": task_id, "steps": steps, "latest": steps[-1] if steps else None}

    @app.post("/api/tasks/{task_id}/confirm")
    async def confirm(request: Request, task_id: str, body: ConfirmBody) -> dict[str, Any]:
        system_ = _system(request)
        status = await system_.store.get_status(task_id)
        if status is None:
            raise HTTPException(status_code=404, detail="unknown task")
        if status is not TaskStatus.WAITING_CONFIRM:
            raise HTTPException(
                status_code=409,
                detail=f"task is {status.value}, not waiting_confirm",
            )
        try:
            result = await system_.runtime.resume(
                task_id,
                decision=body.decision,
                approved_args=body.approved_args,
            )
        except KeyError as exc:  # 状态行存在但快照缺失
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"result": result.to_dict()}

    return app


def run_web(host: str = "127.0.0.1", port: int = 8000, *, offline_demo: bool = False) -> None:
    """启动 Web 面板；缺少 web 依赖时给出安装提示。"""
    try:
        import uvicorn
    except ModuleNotFoundError as exc:  # pragma: no cover - 依赖缺失分支
        raise SystemExit('缺少 web 依赖，请先执行: python -m pip install -e ".[web]"') from exc
    uvicorn.run(create_app(offline_demo=offline_demo), host=host, port=port)
