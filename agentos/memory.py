"""三层记忆：Working（短期）/ Session（中期）/ Persistent（长期）（契约 §5）。

- ``build_context`` 输出保证：``messages[0]`` 为 system 提示、末条为当前最新观测；
  总 token 估算不超过 ``token_budget``（超限裁剪工作记忆）。
- 检索与注入不阻塞事件循环（查询走 ``asyncio.to_thread``/异步存储）。
- ``remember`` 后可按 ``meta.unique_key`` 去重（如「已处理论文」）。
"""

from __future__ import annotations

import re
from collections import deque
from typing import Any, Iterable

from agentos.types import AgentState, Context, MemoryItem, new_id

__all__ = ["Memory", "SessionStore", "FullTextStore", "estimate_tokens", "DEFAULT_SYSTEM_PROMPT"]

DEFAULT_SYSTEM_PROMPT = (
    "你是一个运行在 Mini AgentOS 上的智能体。"
    "请严格根据工具返回的观察推进目标；需要外部信息时调用工具，"
    "信息足够时直接给出最终答案。不要编造工具未返回的内容。"
)

_TOKEN_PAT = re.compile(r"[\u4e00-\u9fff]|[A-Za-z0-9_]+|[^\sA-Za-z0-9_\u4e00-\u9fff]")


def estimate_tokens(text: str) -> int:
    """粗略 token 估算：中文按字、英文按词、其他按符号。"""
    if not text:
        return 0
    return len(_TOKEN_PAT.findall(text))


def _msg_tokens(m: dict) -> int:
    return estimate_tokens(str(m.get("content") or "")) + 4


def _truncate(text: str, max_tokens: int) -> str:
    """按 token 估算截断文本。"""
    if max_tokens <= 0:
        return ""
    toks = _TOKEN_PAT.findall(text or "")
    if len(toks) <= max_tokens:
        return text
    return "".join(toks[:max_tokens])


class SessionStore:
    """会话记忆：当前任务的完整历史（可选落 SQLite memory 表）。"""

    def __init__(self, store: Any | None = None) -> None:
        self.store = store

    async def add(self, task_id: str, text: str, meta: dict | None = None) -> MemoryItem:
        item = MemoryItem(id=new_id(), text=text, kind="session", meta={"task_id": task_id, **(meta or {})})
        if self.store is not None and hasattr(self.store, "memory_add"):
            await self.store.memory_add(
                id=item.id, kind="session", task_id=task_id, text=text, meta=item.meta
            )
        return item

    async def recent(self, task_id: str, limit: int = 20) -> list[MemoryItem]:
        if self.store is not None and hasattr(self.store, "memory_list"):
            rows = await self.store.memory_list(task_id=task_id, kind="session", limit=limit)
            rows = sorted(rows, key=lambda r: r["ts"])
            return [MemoryItem(id=r["id"], text=r["text"], kind="session", meta=r["meta"]) for r in rows]
        return []


class FullTextStore:
    """长期记忆：全文索引（line 级倒排），跨会话、可去重。"""

    def __init__(self, store: Any | None = None) -> None:
        self.store = store
        self._items: list[MemoryItem] = []

    async def add(self, item: MemoryItem) -> None:
        self._items.append(item)
        if self.store is not None and hasattr(self.store, "memory_add"):
            await self.store.memory_add(
                id=item.id,
                kind="persistent",
                task_id=item.meta.get("task_id"),
                text=item.text,
                meta=item.meta,
            )

    async def search(self, query: str, top_k: int = 5, *, min_length: int = 1) -> list[MemoryItem]:
        raw_terms = [t.lower() for t in re.findall(r"[A-Za-z0-9_\u4e00-\u9fff]+", query or "") if len(t) >= min_length]

        def _do() -> list[MemoryItem]:
            # 保留最长的高信息量检索词；对过长的词额外补充其 bigram 子词
            pruned: list[str] = []
            for t in sorted(set(raw_terms), key=len, reverse=True):
                if not any(t in p for p in pruned):
                    pruned.append(t)
            terms = list(pruned)
            for t in pruned:
                if len(t) > 2:
                    terms.extend(t[i : i + 2] for i in range(len(t) - 1))
            scored: list[tuple[int, MemoryItem]] = []
            for it in self._items:
                low = it.text.lower()
                score = sum(low.count(t) for t in terms) if terms else 0
                if score:
                    scored.append((score, it))
            scored.sort(key=lambda x: x[0], reverse=True)
            return [it for _, it in scored[:top_k]]

        import asyncio

        return await asyncio.to_thread(_do)

    def __len__(self) -> int:
        return len(self._items)


class Memory:
    def __init__(
        self,
        *,
        store: Any | None = None,
        working_window: int = 8,
        token_budget: int = 6000,
        retrieve_top_k: int = 5,
        system_prompt: str = DEFAULT_SYSTEM_PROMPT,
    ) -> None:
        self.working: deque[dict] = deque(maxlen=max(2, working_window))
        self.session = SessionStore(store)
        self.persistent = FullTextStore(store)
        self._store = store
        self.working_window = working_window
        self.token_budget = token_budget
        self.retrieve_top_k = retrieve_top_k
        self.system_prompt = system_prompt
        self._processed_keys: set[str] = set()

    # ------------------------------------------------------------------
    async def build_context(self, state: AgentState) -> Context:
        system = {"role": "system", "content": self._system_text(state)}

        # 长期记忆检索 + 会话摘要注入
        query = f"{state.goal} " + " ".join(str(m.get("content") or "") for m in state.messages[-3:])
        hits = await self.persistent.search(query, top_k=self.retrieve_top_k, min_length=2)
        injected: list[dict] = []
        if hits:
            injected.append(
                {
                    "role": "system",
                    "content": "【长期记忆检索结果】\n" + "\n".join(f"- {h.text}" for h in hits),
                }
            )

        # 工作记忆：优先复用 state.messages，否则用 deque
        history = list(state.messages) if state.messages else list(self.working)
        if not history:
            history = [{"role": "user", "content": state.goal}]

        # 末条必须是当前最新观测
        tail = self._observation_message(state)
        if tail is not None:
            if history and history[-1].get("role") in ("tool",) and history[-1].get("content") == tail["content"]:
                history = history[:-1]
            history = [m for m in history if m.get("role") != "system"] + []
        else:
            history = [m for m in history if m.get("role") != "system"]

        messages = [system, *injected, *history]
        if tail is not None:
            messages.append(tail)

        messages = self._trim(messages, state)
        return Context(messages=messages, token_estimate=sum(_msg_tokens(m) for m in messages))

    def _system_text(self, state: AgentState) -> str:
        parts = [self.system_prompt, f"当前目标：{state.goal}", f"Agent 角色：{state.agent_profile}"]
        if state.vars.get("processed_ids"):
            parts.append(f"已处理条目：{', '.join(map(str, state.vars['processed_ids']))}")
        return "\n".join(parts)

    def _observation_message(self, state: AgentState) -> dict | None:
        obs = state.last_observation
        if obs is None:
            return None
        import json

        if obs.kind == "tool_result":
            content = json.dumps(obs.payload, ensure_ascii=False, default=str)
        elif obs.kind == "pending":
            content = "等待人工确认：该操作已挂起。"
        else:
            content = obs.message or obs.error_code or obs.kind
        return {"role": "user", "content": f"【最新观察】{obs.kind}: {content}"}

    def _trim(self, messages: list[dict], state: AgentState) -> list[dict]:
        # 保留：首条 system、注入 system、末条观察；从前往后丢弃最早的历史
        system = messages[0]
        injected = [m for m in messages[1:] if m.get("role") == "system"]
        rest = [m for m in messages[1:] if m.get("role") != "system"]
        fixed = [system, *injected]
        budget = self.token_budget - sum(_msg_tokens(m) for m in fixed)
        if budget <= 0:
            # 极端预算：仅保留系统提示（截断以满足上限）
            system["content"] = _truncate(system["content"], self.token_budget - 4)
            return [system]
        tail = rest[-1:] if rest and rest[-1].get("content", "").startswith("【最新观察】") else []
        body = rest[: len(rest) - len(tail)] if tail else rest

        kept: list[dict] = []
        used = sum(_msg_tokens(m) for m in tail)
        for m in reversed(body):
            t = _msg_tokens(m)
            if used + t > budget and (kept or tail):
                break
            trimmed = dict(m)
            trimmed["content"] = _truncate(str(m.get("content") or ""), max(8, budget - used))
            kept.append(trimmed)
            used += _msg_tokens(trimmed)
            if used >= budget:
                break
        kept.reverse()
        if not any(m.get("role") == "user" for m in kept) and budget > 8:
            kept.insert(0, {"role": "user", "content": _truncate(state.goal, max(8, budget - used))})
        return [*fixed, *kept, *tail]

    # ------------------------------------------------------------------
    async def remember(self, item: MemoryItem, *, unique_key: str | None = None) -> bool:
        """写入记忆；``unique_key`` 已存在则跳过（去重）。返回是否真正写入。"""
        key = unique_key or item.meta.get("unique_key")
        if key is not None:
            if key in self._processed_keys or (self._store is not None and key in await self._load_processed(item)):
                return False
            self._processed_keys.add(key)
        if item.kind == "session":
            await self.session.add(item.meta.get("task_id", ""), item.text, item.meta)
        elif item.kind == "persistent":
            await self.persistent.add(item)
        else:
            self.working.append({"role": "user", "content": item.text})
        return True

    async def _load_processed(self, item: MemoryItem) -> set[str]:
        if self._store is None or not hasattr(self._store, "memory_list"):
            return set()
        rows = await self._store.memory_list(task_id=item.meta.get("task_id"), kind="persistent", limit=500)
        return {r["meta"].get("unique_key") for r in rows if r["meta"].get("unique_key")}

    async def retrieve(self, query: str, top_k: int = 5) -> list[MemoryItem]:
        return await self.persistent.search(query, top_k=top_k)

    def is_processed(self, key: str) -> bool:
        return key in self._processed_keys
