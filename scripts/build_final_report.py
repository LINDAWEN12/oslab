"""拼接最终报告：摘要/目录/图表索引 + 合入四份分章稿。

可复现：`python scripts/build_final_report.py` 生成 `docs/10-最终报告.md`。
分章稿的图片路径在合入时调整；编号标题按章、节、小节层级统一。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
REPORT_DIR = DOCS / "report"

HEADER = """# Mini AgentOS 最终报告

> 面向 AI Agent 的迷你操作系统内核：把进程调度、内存管理、系统调用、访问控制与 IPC 映射到 Agent 运行管理。
>
> 课程：AgentOS / AIOS 大作业（OS 实验课）
> 组员：林天问 241250034 ｜ 郭启涵 241250041 ｜ 戴安信 241250050 ｜ 陈陆源 241250070
> 验证基线：`python -m pytest -q` → **124 passed**（Windows 11 / Python 3.12，按 `requirements.lock` 安装）
> 版本：v1.0（2026-12）

---

## 摘要

大语言模型让 AI 具备了规划与调用工具的能力，但"谁来执行、状态存在哪里、它能做什么、什么时候运行"这些运行期问题并不由模型回答——它们恰好是操作系统几十年前就在解决的问题。本报告介绍 Mini AgentOS：一个用 9 个边界清晰、可单独测试的模块实现的迷你操作系统内核，把进程执行、CPU 调度、内存管理、文件系统/交换区、系统调用、访问控制、IPC、设备驱动与日志审计逐一映射到 Agent 运行管理。

内核以"显式四步状态机（`S_{t+1}=f_θ(S_t,o_t)`）+ 每步增量快照 + 行为级三态权限 + 工具调用四步中间件"为核心，配合定时/事件/依赖三类触发调度与语义化 IPC，实现 Agent 的**稳定、安全、持续**运行。我们以 arXiv cs.CR 论文跟踪为演示应用，并与无状态直连基线做 5 项指标对照：在任务成功率与工具成功率均为 100% 的前提下，以平均 **2.67 步、74.67 tokens/任务** 的可控开销，换取了 **100% 断点续跑恢复正确率**（Mock 20/20、真实 arXiv 5/5，产物与不中断运行字节级一致）以及完整的参数校验、权限审计与多 Agent 协作能力；基线不具备任何恢复能力（N/A）。系统在真实 OpenAI-compatible 端点与真实 arXiv 数据上完成联调并留有证据，全部 124 项测试在 Windows + Linux × Python 3.11/3.12 的 CI 上通过。

**关键词**：AgentOS；状态机；增量快照；断点续跑；三态权限；工具调用中间件；三层记忆

---

## 目录

| 章 | 标题 | 负责人 |
|---|---|---|
| 1 | 概述 | 林 |
| 2 | 系统架构与模块映射 | 戴 |
| 3.1 / 3.2 | 执行循环 / 状态存储与断点续跑 | 林 |
| 3.3 / 3.4 | 权限三态 / 工具调用中间件 | 戴 |
| 3.5 | 记忆机制 | 陈 |
| 3.6 / 3.7 | 任务调度 / 协作通信 | 郭 |
| 4 | 实验方法与数据分析 | 陈 |
| 5 / 6 | 演示说明 / 局限与改进 | 郭 |
| 7 | 结论 | 林 |

---

"""

FOOTER = """
---

## 附录 A 图表索引与复现命令

| 图 | 内容 | 文件 | 数据来源 |
|---|---|---|---|
| FIG-1 | 任务成功率对比 | `figures/fig1-success.png` | `experiments/results.csv` |
| FIG-2 | 工具调用成功率对比 | `figures/fig2-tool.png` | `experiments/results.csv` |
| FIG-3 | 平均步数与 Token 开销 | `figures/fig3-steps-token.png` | `experiments/results.csv` |
| FIG-4 | 断点续跑恢复正确率 | `figures/fig4-recovery.png` | `experiments/results.csv` |
| FIG-5 | 分层架构 | `figures/fig5-arch.png` | `scripts/render_schematics.py` |
| FIG-6 | 四步执行循环 | `figures/fig6-loop.png` | `scripts/render_schematics.py` |
| FIG-7 | 权限三态决策流程 | `figures/fig7-permission.png` | `scripts/render_schematics.py` |

```powershell
# 测试基线（124 passed）
python -m pytest -q

# 离线演示（无网络 / 无 Key，逐次一致）
python -m cli run-demo

# 对照实验 + 重画全部数据图（Mock 20 / arXiv 5）
python -m experiments.run --samples 20 --source mock
python -m experiments.run --samples 5  --source arxiv
python -m experiments.plot

# 真机证据（可选，联网且产生少量费用）
python -m cli llm-check --tools
```

真实联调证据与复现步骤见 `docs/evidence/README.md`；演示操作卡见 `docs/demo/cards/`；一页纸脚本见 `docs/demo/one-page-script.md`。

---

## 附录 B 分工

| 成员 | 承担内容 | 主要产物 |
|---|---|---|
| **林天问** | 执行管理（Runtime）、模型接入、Git 收口、真机联调、统稿 | `agentos/runtime.py`、`docs/evidence/`、报告 §1/§3.1-3.2/§7、PPT-4/12 |
| **郭启涵** | 任务调度、协作通信（IPC）、录屏成片、PPT 串联、演示脚本 | `agentos/scheduler.py`、`agentos/ipc.py`、`docs/demo/`、PPT-1/2/7/8/14/15 |
| **戴安信** | 工具调用中间件、权限三态、Web UI、示意图 | `agentos/tool_runtime.py`、`agentos/permission.py`、`panel/`、PPT-3/9/10/11 |
| **陈陆源** | 状态存储、记忆机制、实验数据与图表 | `agentos/store.py`、`agentos/memory*.py`、`experiments/`、PPT-5/6/13 |
"""

# 分章稿按顺序合入；每项 (文件名, 去掉的标题前缀标记)
SOURCE_FILES = [
    "lin-report-1-3.1-3.2-7.md",
    "web-permission-report-2-3.3-3.4.md",
    "chen-report-3.5-4.md",
    "guo-report-3.6-3.7-5-6.md",
]

# 分章稿的标题约定：`## 2 ...` 为章、`## 3.1 ...` 为节、`### x.y.z` 为小节。
# 合入正式报告时：章保持 `## x`，节下沉为 `### x.y`，小节下沉为 `#### x.y.z`。
_SECTION = re.compile(r"^## \d+\.\d+")
_SUBSECTION = re.compile(r"^#{2,6}\s\d+\.\d+\.\d+")

# 写作备忘类标题不进入正式报告
SKIP_HEADINGS = ("与其它章节的衔接",)


def _demote_headings(text: str) -> str:
    """Normalize numbered headings and omit writing notes, without changing code."""
    lines = text.splitlines()
    result = []
    fence_char = None
    fence_length = 0
    skipping_level = None

    for line in lines:
        fence = re.match(r"^\s*(`{3,}|~{3,})", line)
        if fence_char is not None:
            result.append(line)
            if fence and fence.group(1)[0] == fence_char and len(fence.group(1)) >= fence_length:
                fence_char = None
                fence_length = 0
            continue
        if fence:
            result.append(line)
            fence_char = fence.group(1)[0]
            fence_length = len(fence.group(1))
            continue

        heading = re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", line)
        if heading:
            source_level = len(heading.group(1))
            title = heading.group(2)
            if skipping_level is not None:
                if source_level <= skipping_level:
                    skipping_level = None
                else:
                    continue
            if any(note in title for note in SKIP_HEADINGS):
                skipping_level = source_level
                continue

            numbered = re.match(r"^(\d+(?:\.\d+)*)(?:[.、]|\s)", title)
            if numbered:
                depth = numbered.group(1).count(".") + 1
                target_level = min(depth + 1, 6)
                line = f"{'#' * target_level} {title}"

        if skipping_level is None:
            result.append(line)

    return "\n".join(result)


def _strip_preamble(text: str) -> str:
    """去掉分章稿开头的 `# 标题` 与 `> 说明` 块（报告已有统一头部）。"""
    lines = text.splitlines()
    i = 0
    while i < len(lines) and (lines[i].startswith("# ") or lines[i].strip() == ""):
        i += 1
    while i < len(lines) and (lines[i].startswith(">") or lines[i].strip() == ""):
        i += 1
    return "\n".join(lines[i:])


def _fix_image_paths(text: str) -> str:
    return text.replace("](../figures/", "](figures/")


def build() -> str:
    parts = [HEADER]
    for name in SOURCE_FILES:
        path = REPORT_DIR / name
        if not path.exists():
            raise FileNotFoundError(path)
        body = path.read_text(encoding="utf-8")
        body = _strip_preamble(body)
        body = _demote_headings(body)
        body = _fix_image_paths(body).strip()
        parts.append(body)
        parts.append("\n---\n")
    parts.append(FOOTER)
    return "\n".join(parts).replace("\n---\n\n---\n", "\n---\n")


def main() -> int:
    text = build()
    target = DOCS / "10-最终报告.md"
    target.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {target.relative_to(ROOT)} ({len(text)} chars)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
