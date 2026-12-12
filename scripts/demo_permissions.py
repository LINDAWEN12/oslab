"""权限三态 / 参数校验 / Confirm 演示脚本（REC-3/4/5 操作卡配套）。

复用真实的 ``CapabilityRegistry`` + ``PermissionEngine`` + ``ToolRuntime`` + SQLite 审计，
不依赖网络与真实模型：

    python scripts/demo_permissions.py --scenario allow-deny   # REC-3
    python scripts/demo_permissions.py --scenario invalid      # REC-5
    python scripts/demo_permissions.py --scenario confirm      # REC-4 前置：制造挂起任务
    python scripts/demo_permissions.py --scenario all          # 依次跑完

``confirm`` 场景默认使用 ``data/agentos.db``（与 CLI 相同），随后可在另一终端执行
脚本打印的 ``python -m cli confirm <task_id> approve --offline`` 完成人工确认。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agentos.config import PROJECT_ROOT, Settings
from agentos.console import configure_stdio
from agentos.types import (
    AgentState,
    FinishReason,
    LLMResponse,
    Task,
    TaskStatus,
    ToolCall,
)
from agentos.tools.delete_data import DELETED
from agentos.tools.send_email import SENT
from cli.main import build_system

RULE = "=" * 68


def _run_id(prefix: str) -> str:
    """每次运行用独立 task_id，避免历次审计/事件混进本次画面。"""
    return f"{prefix}-{time.strftime('%m%d-%H%M%S')}"


class ScriptedEmailModel:
    """第一次返回 send_email 调用（制造挂起），之后返回最终答案（演示续跑）。"""

    def __init__(self, to: str = "demo@example.test") -> None:
        self.to = to
        self.calls = 0

    async def chat(self, messages, tools=None):
        self.calls += 1
        if self.calls == 1:
            return LLMResponse(
                content=None,
                tool_calls=[
                    ToolCall(
                        id="demo-send-email",
                        name="send_email",
                        arguments=json.dumps(
                            {"to": self.to, "subject": "Mini AgentOS 演示"}, ensure_ascii=False
                        ),
                    )
                ],
                finish_reason=FinishReason.TOOL,
                usage={"total": 12},
            )
        return LLMResponse(
            content="演示：邮件已发送（离线模型）。",
            tool_calls=[],
            finish_reason=FinishReason.STOP,
            usage={"total": 6},
        )


def _settings() -> Settings:
    settings = Settings()
    settings.storage.db_path = str(PROJECT_ROOT / "data" / "agentos.db")
    settings.storage.wal = False
    settings.security.workspace_allowlist = [str((PROJECT_ROOT / "workspace").resolve())]
    settings.app.report_dir = str(PROJECT_ROOT / "workspace" / "reports")
    return settings


def _state(task_id: str) -> AgentState:
    return AgentState(
        task_id=task_id,
        step=1,
        goal="权限演示",
        messages=[],
        last_observation=None,
        status=TaskStatus.RUNNING,
        vars={},
        created_at=0.0,
        updated_at=0.0,
    )


def _decision(obs) -> str:
    return {
        "tool_result": "ALLOW",
        "denied": "DENY",
        "pending": "CONFIRM",
        "error": f"ERROR({obs.error_code})",
    }.get(obs.kind, obs.kind.upper())


async def _call(system, state: AgentState, name: str, args: dict[str, Any]):
    call = ToolCall(id=f"demo-{name}", name=name, arguments=json.dumps(args, ensure_ascii=False))
    return await system.runtime.tools.execute_one(call, state)


async def _print_audit(system, task_id: str) -> None:
    rows = await system.store.audit_log(task_id)
    print("\n--- audit_log（SQLite）---")
    for row in rows:
        print(f"  {row['tool']:<12} {row['decision']:<8} {row['reason']}")


async def scenario_allow_deny(system) -> int:
    print(RULE)
    print("REC-3  权限 Allow / Deny（读白名单内=allow；越权写/删=deny 且无副作用）")
    print(RULE)
    task_id = _run_id("rec3-allow-deny")
    state = _state(task_id)
    ws_file = PROJECT_ROOT / "workspace" / "rec3-demo.txt"
    outside = PROJECT_ROOT.parent / "agentos_demo_outside.txt"
    for path in (ws_file, outside):
        if path.exists():
            path.unlink()

    cases = [
        ("write_file", {"path": "./workspace/rec3-demo.txt", "content": "hello permission"}),
        ("read_file", {"path": "./workspace/rec3-demo.txt"}),
        ("write_file", {"path": "../agentos_demo_outside.txt", "content": "should be blocked"}),
        ("delete_data", {"target": "demo-database"}),
    ]
    for idx, (name, args) in enumerate(cases, 1):
        obs = await _call(system, state, name, args)
        detail = ""
        if obs.kind == "tool_result":
            payload = obs.payload if isinstance(obs.payload, dict) else {}
            if "bytes" in payload:
                detail = f"bytes={payload['bytes']}"
            elif "content" in payload:
                detail = f"content={len(str(payload['content']))}B"
            else:
                detail = "ok"
        elif obs.kind == "denied":
            detail = "无副作用"
        summary = args.get("path") or args.get("target") or json.dumps(args, ensure_ascii=False)
        print(f"  [{idx}] {name:<11} {str(summary):<40} -> {_decision(obs):<5} {detail}")

    print(f"\n[校验] 工作区外文件是否被创建: {outside.exists()}（期望 False）")
    print(f"[校验] delete_data 副作用记录数: {len(DELETED)}（期望 0）")
    await _print_audit(system, task_id)
    return 0


async def scenario_invalid(system) -> int:
    print(RULE)
    print("REC-5  参数校验（非法参数 -> error_code=invalid_args / unknown_tool，不产生副作用）")
    print(RULE)
    task_id = _run_id("rec5-invalid")
    state = _state(task_id)
    evil = PROJECT_ROOT.parent / "evil.md"
    if evil.exists():
        evil.unlink()

    cases = [
        ("read_file", {"path": 123}, "path 类型错误"),
        ("read_file", {}, "缺少必填字段 path"),
        ("write_brief", {"date": "../../evil", "content": "x"}, "date 非法（路径穿越）"),
        ("rm_rf", {"target": "/"}, "工具不存在"),
    ]
    for idx, (name, args, why) in enumerate(cases, 1):
        obs = await _call(system, state, name, args)
        code = obs.error_code or "-"
        print(f"  [{idx}] {name:<11} {why:<24} -> kind={obs.kind:<12} error_code={code}")

    print(f"\n[校验] 越权文件 ../evil.md 是否被创建: {evil.exists()}（期望 False）")
    return 0


async def scenario_confirm(system, *, decide: str | None = None) -> int:
    print(RULE)
    print("REC-4  权限 Confirm（send_email -> waiting_confirm -> 人工 approve/reject）")
    print(RULE)
    task_id = _run_id("rec-confirm")
    system.runtime.model = ScriptedEmailModel()
    task = Task(id=task_id, goal="发送一封演示邮件", agent_profile="Writer")
    result = await system.runtime.run(task)
    print(f"  任务: {task_id}")
    print(f"  状态: {result.status.value}（期望 waiting_confirm）")
    pending = await system.store.load(task_id)
    print(f"  挂起调用: {json.dumps(pending.vars.get('pending_confirm'), ensure_ascii=False)}")
    await _print_audit(system, task_id)

    if decide:
        before = len(SENT)
        resumed = await system.runtime.resume(task_id, decision=decide)
        print(f"\n  人工决策: {decide}")
        print(f"  续跑结果: status={resumed.status.value}, error={resumed.error}")
        print(f"  邮件副作用: 新增 {len(SENT) - before} 条（approve=1，reject=0）")
        await _print_audit(system, task_id)
    else:
        print("\n下一步（另开终端，按上行实际 task_id 复制）:")
        print(f"  python -m cli confirm {task_id} approve --offline   # 批准并续跑（幂等）")
        print(f"  python -m cli confirm {task_id} reject  --offline   # 拒绝 -> FAILED，无副作用")
        print(f"  python -m cli status {task_id}")
    return 0


async def main_async(args) -> int:
    system = build_system(settings=_settings(), offline_demo=True)
    try:
        if args.scenario in ("allow-deny", "all"):
            print()
            await scenario_allow_deny(system)
        if args.scenario in ("invalid", "all"):
            print()
            await scenario_invalid(system)
        if args.scenario in ("confirm", "all"):
            print()
            await scenario_confirm(system, decide=args.decide)
        print()
        return 0
    finally:
        system.store.close()


def main() -> None:
    configure_stdio()
    parser = argparse.ArgumentParser(description="权限三态 / 参数校验 / Confirm 演示")
    parser.add_argument(
        "--scenario",
        choices=["allow-deny", "invalid", "confirm", "all"],
        default="all",
    )
    parser.add_argument(
        "--decide",
        choices=["approve", "reject"],
        help="confirm 场景创建挂起任务后立即做一次人工决策（可选）",
    )
    main_args = parser.parse_args()
    raise SystemExit(asyncio.run(main_async(main_args)))


if __name__ == "__main__":
    main()
