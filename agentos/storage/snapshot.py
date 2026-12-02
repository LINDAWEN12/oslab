"""增量快照编码 / 解码（对应 ``docs/04-数据模型与持久化.md`` §2）。

diff 结构::

    {"step": 7, "changed": ["messages", "vars.papers"], "set": {...}, "removed": []}

- 拍平视图：``messages``/``usage`` 等整体比较，``vars.*`` 逐键比较；
- 恢复：从基线全量状态出发，按 step 升序回放 diff。
"""

from __future__ import annotations

import copy
import json
from typing import Any

from agentos.types import AgentState

__all__ = ["flat_view", "compute_diff", "apply_diff", "replay", "dumps", "loads"]


def dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str)


def loads(s: str) -> Any:
    return json.loads(s) if s else None


def flat_view(state: AgentState) -> dict[str, Any]:
    flat: dict[str, Any] = {}
    d = state.to_dict()
    for k, v in d.items():
        if k == "vars":
            for vk, vv in (v or {}).items():
                flat[f"vars.{vk}"] = vv
        else:
            flat[k] = v
    return flat


def compute_diff(prev: dict[str, Any], cur: dict[str, Any], step: int) -> dict[str, Any]:
    """计算 ``cur`` 相对 ``prev``（拍平视图）的增量。"""
    changed: list[str] = []
    removed: list[str] = []
    set_: dict[str, Any] = {}
    for key, val in cur.items():
        if key not in prev or prev[key] != val:
            changed.append(key)
            set_[key] = val
    for key in prev:
        if key not in cur:
            removed.append(key)
    return {"step": step, "changed": sorted(changed), "set": set_, "removed": sorted(removed)}


def apply_diff(flat: dict[str, Any], diff: dict[str, Any]) -> dict[str, Any]:
    out = dict(flat)
    for k, v in (diff.get("set") or {}).items():
        out[k] = v
    for k in diff.get("removed") or []:
        out.pop(k, None)
    return out


def unflatten(flat: dict[str, Any]) -> dict[str, Any]:
    """把拍平视图还原为 ``AgentState.to_dict()`` 结构。"""
    d: dict[str, Any] = {}
    vars_: dict[str, Any] = {}
    for k, v in flat.items():
        if k.startswith("vars."):
            vars_[k[len("vars.") :]] = v
        else:
            d[k] = v
    d["vars"] = vars_
    return d


def replay(base_flat: dict[str, Any], diffs_ascending: list[dict[str, Any]]) -> dict[str, Any]:
    """从基线拍平视图出发回放增量。"""
    out = copy.deepcopy(dict(base_flat))
    for dfn in sorted(diffs_ascending, key=lambda x: x.get("step", 0)):
        out = apply_diff(out, dfn)
    return out
