"""能力接入：Tool 协议实现基类与 CapabilityRegistry（契约 §3）。

- ``openai_schemas()`` **严格**由 ``args_model.model_json_schema()`` 导出，
  保证「模型看到的参数定义 == Tool Runtime 校验所用的模型」。
- 重复注册同名工具抛 ``ValueError``。
"""

from __future__ import annotations

from typing import Any, Callable, Iterable

from pydantic import BaseModel

from agentos.types import PermissionLevel, Tool, ToolResult

__all__ = ["FuncTool", "CapabilityRegistry"]


class FuncTool:
    """把 (name, args_model, async 函数) 快速封装为 Tool。"""

    def __init__(
        self,
        name: str,
        description: str,
        args_model: type[BaseModel],
        fn: Callable[..., Any],
        permission: PermissionLevel = PermissionLevel.ALLOW,
    ) -> None:
        self.name = name
        self.description = description
        self.args_model = args_model
        self.permission = permission
        self._fn = fn
        self.call_count = 0
        # 供 Permission 使用：声明式元数据（如 email 动作）
        self.action: str = name
        self.extra_meta: dict[str, Any] = {}

    async def __call__(self, **kwargs) -> ToolResult:
        self.call_count += 1
        out = self._fn(**kwargs)
        if hasattr(out, "__await__"):
            out = await out
        if isinstance(out, ToolResult):
            return out
        return ToolResult(ok=True, data=out)


class CapabilityRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    # ------------------------------------------------------------------
    def register(self, tool: Tool) -> None:
        name = getattr(tool, "name", None)
        if not name:
            raise ValueError("tool.name is required")
        if name in self._tools:
            raise ValueError(f"duplicate tool registration: {name}")
        self._tools[name] = tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def all(self) -> list[Tool]:
        return list(self._tools.values())

    def names(self) -> list[str]:
        return list(self._tools)

    def __len__(self) -> int:
        return len(self._tools)

    # ------------------------------------------------------------------
    def openai_schemas(self) -> list[dict]:
        schemas: list[dict] = []
        for tool in self._tools.values():
            schema = tool.args_model.model_json_schema()
            # 去掉 pydantic 生成的标题等冗余字段不影响语义，保留原始结构
            params = {
                "type": "object",
                "properties": schema.get("properties", {}),
                "required": schema.get("required", []),
            }
            if "description" in schema:
                params["description"] = schema["description"]
            if "$defs" in schema:
                params["$defs"] = schema["$defs"]
            schemas.append(
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": params,
                    },
                }
            )
        return schemas

    def tool_schema(self, name: str) -> dict | None:
        for s in self.openai_schemas():
            if s["function"]["name"] == name:
                return s
        return None
