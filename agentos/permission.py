"""行为级权限引擎（契约 §6 / 设计文档 §3.9）。

判定对象是「动作 + 参数」，返回三态：``ALLOW`` / ``CONFIRM`` / ``DENY``。

判定顺序（优先级从高到低）:
1. 工具名在 ``deny_actions`` → DENY（reason=deny_action）
2. 工具名在 ``confirm_actions`` → CONFIRM（reason=confirm_action）
3. 文件写入类工具（``write_file``）路径不在工作目录白名单 → DENY（reason=path_outside_workspace）
4. 文件读取/写入路径白名单内 → ALLOW
5. 网络类工具（``search_mock``/``search_arxiv``）域名不在白名单 → DENY（reason=domain_not_allowed）
6. 工具自身 ``permission`` 声明（CONFIRM/DENY）→ 对应等级
7. 其余 → ALLOW

每次判定写入 ``audit_log`` 并发布 ``permission.decision`` 事件。
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from pydantic import BaseModel

from agentos.events import NULL_BUS, EventBus, EventType
from agentos.types import AgentState, PermissionLevel, Tool, new_id

__all__ = ["PermissionEngine", "PolicyContext", "is_within"]

#: 视为「写入类」的工具名（工作目录外一律 DENY）
WRITE_TOOLS = {"write_file", "append_file", "delete_data", "write_brief", "save_report"}
#: 视为「读取类」的文件工具名（工作目录外一律 DENY）
READ_TOOLS = {"read_file", "list_dir"}
#: 视为「网络类」并检查域名的工具名
NETWORK_TOOLS = {"search_mock", "search_arxiv", "fetch_url", "fetch_papers"}
#: 携带文件路径参数的工具（用于路径白名单判定）
PATH_FIELD_BY_TOOL = {
    "write_file": "path",
    "append_file": "path",
    "read_file": "path",
    "list_dir": "path",
    "write_brief": "report_dir",
}


class PolicyContext:
    """权限判定所需的策略快照（来自 config.yaml ``security``）。"""

    def __init__(
        self,
        workspace_allowlist: list[str] | None = None,
        domain_allowlist: list[str] | None = None,
        confirm_actions: list[str] | None = None,
        deny_actions: list[str] | None = None,
    ) -> None:
        # 显式传入的空列表表示「全部拒绝/不放行」，不能退回默认值
        self.workspace_allowlist = [
            Path(p).resolve() for p in (["./workspace"] if workspace_allowlist is None else workspace_allowlist)
        ]
        self.domain_allowlist = list(
            ["export.arxiv.org", "arxiv.org"] if domain_allowlist is None else domain_allowlist
        )
        self.confirm_actions = set(["send_email"] if confirm_actions is None else confirm_actions)
        self.deny_actions = set(["delete_data", "rm", "drop"] if deny_actions is None else deny_actions)


def is_within(path: Path, roots: list[Path]) -> bool:
    try:
        rp = path.resolve()
    except OSError:  # pragma: no cover
        return False
    for root in roots:
        try:
            rp.relative_to(root)
            return True
        except ValueError:
            continue
    return False


class PermissionEngine:
    def __init__(self, policy: PolicyContext | None = None, *, store: Any | None = None, events: EventBus | None = None) -> None:
        self.policy = policy or PolicyContext()
        self.store = store
        self.events = events or NULL_BUS

    # ------------------------------------------------------------------
    async def check(self, tool: Tool, args: BaseModel, state: AgentState) -> PermissionLevel:
        decision, reason = self._decide(tool, args)
        await self._record(tool, args, decision, reason, state)
        return decision

    def _decide(self, tool: Tool, args: BaseModel) -> tuple[PermissionLevel, str]:
        name = tool.name
        data = args.model_dump()

        if name in self.policy.deny_actions:
            return PermissionLevel.DENY, "deny_action"

        if name in self.policy.confirm_actions:
            return PermissionLevel.CONFIRM, "confirm_action"

        target = self._path_target(name, data)
        if target is not None and not is_within(target, self.policy.workspace_allowlist):
            return PermissionLevel.DENY, "path_outside_workspace"

        if name in NETWORK_TOOLS:
            url = data.get("url") or data.get("base_url")
            domain = data.get("domain")
            if not domain and url:
                domain = urlparse(url).hostname or ""
            if domain and not self._domain_ok(domain):
                return PermissionLevel.DENY, "domain_not_allowed"

        declared = getattr(tool, "permission", PermissionLevel.ALLOW)
        if isinstance(declared, str):
            declared = PermissionLevel(declared)
        if declared == PermissionLevel.DENY:
            return PermissionLevel.DENY, "tool_declared_deny"
        if declared == PermissionLevel.CONFIRM:
            return PermissionLevel.CONFIRM, "tool_declared_confirm"
        return PermissionLevel.ALLOW, "allowed"

    def _path_target(self, name: str, data: dict[str, Any]) -> Path | None:
        """返回工具实际会读写的路径，用于工作目录白名单判定。

        ``write_brief`` 的落盘路径是 ``report_dir / f"{date}.md"``，
        只校验 ``report_dir`` 会被 ``date="../../x"`` 这类参数穿越绕过。
        """
        if name == "write_brief":
            report_dir = data.get("report_dir") or "./workspace/reports"
            date = str(data.get("date") or "")
            return Path(report_dir) / f"{date}.md"
        if name in WRITE_TOOLS or name in READ_TOOLS:
            field = PATH_FIELD_BY_TOOL.get(name, "path")
            value = data.get(field)
            return Path(value) if value else None
        return None

    def _domain_ok(self, domain: str) -> bool:
        d = domain.lower().strip()
        for allowed in self.policy.domain_allowlist:
            a = allowed.lower().strip()
            if d == a or d.endswith("." + a):
                return True
        return False

    # ------------------------------------------------------------------
    async def _record(
        self, tool: Tool, args: BaseModel, decision: PermissionLevel, reason: str, state: AgentState
    ) -> None:
        try:
            args_json = args.model_dump_json()
        except Exception:  # pragma: no cover
            args_json = json.dumps(args.model_dump(), default=str)
        entry = {
            "tool": tool.name,
            "decision": decision.value,
            "reason": reason,
            "args": args.model_dump(),
        }
        self.events.emit(
            EventType.PERMISSION_DECISION,
            task_id=state.task_id,
            step=state.step,
            data=entry,
        )
        if self.store is not None and hasattr(self.store, "audit"):
            await self.store.audit(
                id=new_id(),
                task_id=state.task_id,
                step=state.step,
                tool=tool.name,
                args_json=args_json,
                decision=decision.value,
                reason=reason,
                ts=time.time(),
            )
