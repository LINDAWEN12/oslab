"""分工 B 真模型联调冒烟：用真实 sentence-transformers 验证向量记忆端到端行为。

验证项（全部用真 embedding，不注入玩具 embedder）：
1. 模型可加载（缺依赖/离线则报告降级，退出码 2）。
2. 语义召回：中文近义查询能召回相关项、且相关项排在无关项之前。
3. 空查询返回 []（不再误召回）。
4. 进程内持久化：写入 StateStore 后，新建 VectorBackend（模拟重启）能从库恢复并语义召回。
5. 降级：embedder 抛异常时平滑切全文兜底、不抛异常。

用法::

    python scripts/smoke_memory_vector.py            # 人类可读
    python scripts/smoke_memory_vector.py --json     # 机器可读（CI 用）
    python scripts/smoke_memory_vector.py --db PATH  # 指定持久化库（默认临时文件）

退出码：0 全 PASS；1 有 FAIL；2 缺 sentence-transformers（降级联调，不算失败）。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

# 允许从仓库根直接运行
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _result(name: str, ok: bool, detail: str) -> dict[str, Any]:
    return {"name": name, "ok": ok, "detail": detail}


async def _run(db_path: str) -> tuple[list[dict[str, Any]], bool]:
    from agentos.memory_backends import VectorBackend, _default_embedder
    from agentos.store import StateStore
    from agentos.types import MemoryItem

    results: list[dict[str, Any]] = []

    embedder = _default_embedder()
    if embedder is None:
        results.append(
            _result("model_load", False, "sentence-transformers 不可用（未安装/离线），无法真模型联调")
        )
        return results, False
    # 探针：确认维度
    probe = embedder(["探针"])
    results.append(_result("model_load", True, f"模型加载成功，向量维度={len(probe[0])}"))

    # 2) 语义召回（真模型）——中文近义 & 跨语言
    vb = VectorBackend(embedder=embedder, min_score=0.0)
    corpus = [
        MemoryItem(id="inj", text="提示注入攻击的防御方法研究", kind="persistent"),
        MemoryItem(id="rag", text="检索增强生成 RAG 的长期记忆设计", kind="persistent"),
        MemoryItem(id="quant", text="量子计算机的纠缠与退相干", kind="persistent"),
        MemoryItem(id="mail", text="SMTP 邮件发送与提醒机器人", kind="persistent"),
    ]
    for it in corpus:
        await vb.add(it)

    query = "如何防止 prompt injection 提示词注入"  # 中文 + 英文混写，语义指向 inj
    hits = await vb.search(query, top_k=4)
    hit_ids = [h.id for h in hits]
    inj_rank = hit_ids.index("inj") if "inj" in hit_ids else 99
    ok = bool(hits) and inj_rank == 0
    results.append(
        _result(
            "semantic_recall_zh",
            ok,
            f"query={query!r} -> 排序={hit_ids}（期望 inj 居首）",
        )
    )

    # 第二条查询：邮件语义
    hits2 = await vb.search("发邮件通知", top_k=2)
    ids2 = [h.id for h in hits2]
    results.append(
        _result("semantic_recall_email", bool(hits2) and ids2[0] == "mail", f"query='发邮件通知' -> {ids2}")
    )

    # 3) 空查询 -> []
    empty = await vb.search("", top_k=5)
    empty2 = await vb.search("   ", top_k=5)
    results.append(
        _result("empty_query", empty == [] and empty2 == [], f"search('')={len(empty)} search('   ')={len(empty2)}")
    )

    # 4) 持久化 + 重启恢复
    store = StateStore(db_path, wal=False)
    try:
        vb1 = VectorBackend(store=store, embedder=embedder)
        await vb1.add(MemoryItem(id="p1", text="向量记忆持久化：进程重启后仍需语义召回", kind="persistent"))
        await vb1.add(MemoryItem(id="p2", text="无关内容：今天天气晴朗适合出游", kind="persistent"))
        # 新建后端模拟重启（不同进程实例，仅共享 SQLite）
        vb2 = VectorBackend(store=store, embedder=embedder)
        recovered = await vb2.search("重启 恢复 记忆 召回", top_k=2)
        ids_r = [h.id for h in recovered]
        results.append(
            _result(
                "restart_recovery",
                "p1" in ids_r,
                f"重启后 search -> {ids_r}（期望包含 p1，来自 StateStore 重新编码）",
            )
        )
    finally:
        store.close()

    # 5) 降级
    def boom(_texts: list[str]) -> list[list[float]]:
        raise RuntimeError("embedder failure (smoke)")

    vbd = VectorBackend(embedder=boom)
    await vbd.add(MemoryItem(id="d1", text="降级兜底 提示注入", kind="persistent"))
    deg_hits = await vbd.search("提示注入", top_k=1)
    results.append(
        _result(
            "graceful_degrade",
            vbd.is_degraded and bool(deg_hits),
            f"is_degraded={vbd.is_degraded} hits={[h.id for h in deg_hits]}",
        )
    )

    return results, True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="分工 B 真模型联调冒烟")
    parser.add_argument("--json", action="store_true", help="只输出 JSON 报告")
    parser.add_argument("--db", default=None, help="持久化库路径（默认临时文件）")
    args = parser.parse_args(argv)

    if args.db:
        db_path = args.db
    else:
        fd, db_path = tempfile.mkstemp(suffix=".sqlite", prefix="memvec_")
        os.close(fd)

    results, model_ok = asyncio.run(_run(db_path))

    if args.json:
        print(json.dumps({"model_loaded": model_ok, "results": results}, ensure_ascii=False, indent=2))
    else:
        print("=== 分工 B 真模型联调冒烟 ===")
        for r in results:
            flag = "PASS" if r["ok"] else "FAIL"
            print(f"[{flag}] {r['name']}: {r['detail']}")
        passed = sum(1 for r in results if r["ok"])
        print(f"--- {passed}/{len(results)} PASS ---")

    if not model_ok:
        return 2
    return 0 if all(r["ok"] for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
