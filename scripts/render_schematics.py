"""生成答辩/报告用示意图：FIG-5 架构、FIG-6 四步循环、FIG-7 权限三态。

依赖 ``matplotlib``（仅作图用，不属于运行期依赖）：

    python -m pip install matplotlib
    python scripts/render_schematics.py
    python scripts/render_schematics.py --only fig5 --out-dir docs/figures

输出默认写入 ``docs/figures/``，与 ``experiments/plot.py`` 的数据图统一配色。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# 与 experiments/plot.py 保持一致的视觉语言
COLOR_BLUE = "#2563EB"
COLOR_SKY = "#0EA5E9"
COLOR_GREEN = "#059669"
COLOR_AMBER = "#D97706"
COLOR_RED = "#DC2626"
COLOR_SLATE = "#475569"
COLOR_TEXT = "#1E293B"
COLOR_MUTED = "#64748B"
COLOR_LINE = "#CBD5E1"
BG_BLUE = "#EFF6FF"
BG_GREEN = "#ECFDF5"
BG_AMBER = "#FFFBEB"
BG_RED = "#FEF2F2"
BG_GRAY = "#F8FAFC"
BG_KERNEL = "#F1F5F9"


def _configure() -> None:
    candidates = ["Microsoft YaHei", "SimHei", "PingFang SC", "Noto Sans CJK SC", "DejaVu Sans"]
    available = {f.name for f in font_manager.fontManager.ttflist}
    chosen = [name for name in candidates if name in available]
    if chosen:
        plt.rcParams["font.sans-serif"] = chosen + ["DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    plt.rcParams["figure.facecolor"] = "white"
    plt.rcParams["savefig.facecolor"] = "white"


def _canvas(width: float, height: float, title: str):
    fig = plt.figure(figsize=(width, height))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.axis("off")
    ax.text(3, 97.2, title, fontsize=16.2, fontweight="bold", color=COLOR_TEXT, va="top")
    return fig, ax


def _box(
    ax,
    x: float,
    y: float,
    w: float,
    h: float,
    title: str,
    sub: str = "",
    *,
    face: str = BG_GRAY,
    edge: str = COLOR_LINE,
    title_color: str = COLOR_TEXT,
    title_size: float = 10.5,
    sub_size: float = 8.5,
    radius: float = 1.2,
    lw: float = 1.1,
    dashed: bool = False,
) -> None:
    patch = FancyBboxPatch(
        (x, y), w, h,
        boxstyle=f"round,pad=0.25,rounding_size={radius}",
        linewidth=lw, edgecolor=edge, facecolor=face,
        linestyle="--" if dashed else "-",
        zorder=2,
    )
    ax.add_patch(patch)
    cx = x + w / 2
    if sub:
        ax.text(cx, y + h * 0.66, title, ha="center", va="center",
                fontsize=title_size, fontweight="bold", color=title_color, zorder=3)
        ax.text(cx, y + h * 0.28, sub, ha="center", va="center",
                fontsize=sub_size, color=COLOR_MUTED, zorder=3, linespacing=1.35)
    else:
        ax.text(cx, y + h / 2, title, ha="center", va="center",
                fontsize=title_size, fontweight="bold", color=title_color, zorder=3)


def _arrow(ax, start, end, *, color=COLOR_SLATE, label="", rad=0.0, dashed=False, lw=1.4, label_offset=(0, 0)):
    style = "-|>" if not dashed else "-|>"
    arr = FancyArrowPatch(
        start, end, arrowstyle=style, mutation_scale=12,
        linewidth=lw, color=color, linestyle="--" if dashed else "-",
        connectionstyle=f"arc3,rad={rad}", shrinkA=4, shrinkB=4, zorder=4,
    )
    ax.add_patch(arr)
    if label:
        mx = (start[0] + end[0]) / 2 + label_offset[0]
        my = (start[1] + end[1]) / 2 + label_offset[1]
        ax.text(mx, my, label, ha="center", va="center", fontsize=8,
                color=COLOR_MUTED, zorder=5,
                bbox=dict(boxstyle="round,pad=0.2", fc="white", ec="none", alpha=0.9))


# ----------------------------------------------------------------------
# FIG-5 系统分层架构
# ----------------------------------------------------------------------
def draw_fig5(out: Path, dpi: int) -> None:
    fig, ax = _canvas(14, 8.4, "FIG-5  Mini AgentOS 分层架构：交互 / 应用 / 内核 / 基础")

    # 交互层
    ax.text(3, 87.7, "交互层", fontsize=9.5, color=COLOR_SLATE, fontweight="bold", va="center")
    _box(ax, 10, 84, 20, 7.5, "CLI", "submit / status / confirm / resume")
    _box(ax, 31.5, 84, 20, 7.5, "Web UI（FastAPI）", "四视图 + approve / reject", face=BG_BLUE, edge=COLOR_BLUE)
    _box(ax, 53, 84, 20, 7.5, "只读面板", "事件流 / 快照列表")
    _box(ax, 74.5, 84, 22, 7.5, "守护进程", "Timer cron 持续调度")

    # 应用层
    ax.text(3, 76.5, "应用层", fontsize=9.5, color=COLOR_SLATE, fontweight="bold", va="center")
    _box(ax, 10, 72.5, 17, 8, "Collector", "抓取 cs.CR 论文")
    _box(ax, 31.5, 72.5, 17, 8, "Reader", "筛选 / 摘要")
    _box(ax, 53, 72.5, 17, 8, "Writer", "生成每日简报")
    _box(ax, 74.5, 72.5, 22, 8, "SharedState", "papers / draft（语义对象）", face=BG_GRAY)
    _arrow(ax, (27.4, 76.5), (31.2, 76.5), label="papers")
    _arrow(ax, (48.9, 76.5), (52.6, 76.5), label="draft")
    _arrow(ax, (70.4, 76.5), (74.2, 76.5))

    # 内核层
    kernel = FancyBboxPatch(
        (6, 23), 90, 45, boxstyle="round,pad=0.4,rounding_size=1.6",
        linewidth=1.3, edgecolor=COLOR_BLUE, facecolor=BG_KERNEL, zorder=1,
    )
    ax.add_patch(kernel)
    ax.text(8, 66.6, "内核层 · AgentOS Kernel（9 大模块）", fontsize=11.5, fontweight="bold",
            color=COLOR_BLUE, va="center")

    # 第 1 行：执行 / 调度 / IPC
    _box(ax, 9, 55.5, 25.5, 8.5, "Agent Runtime", "执行循环 · 四种终止 · resume",
         face="white", edge=COLOR_BLUE, title_color=COLOR_BLUE)
    _box(ax, 37, 55.5, 25.5, 8.5, "Scheduler", "Timer / Event / Dependency")
    _box(ax, 65, 55.5, 28, 8.5, "IPC", "MessageBus · SharedState")
    # 第 2 行：能力 / 工具 / 权限
    _box(ax, 9, 43.5, 25.5, 8.5, "Capability Registry", "Tool 协议 · openai_schemas")
    _box(ax, 37, 43.5, 25.5, 8.5, "Tool Runtime", "校验 → 权限 → 调用 → 标准化",
         face=BG_GREEN, edge=COLOR_GREEN, title_color=COLOR_GREEN)
    _box(ax, 65, 43.5, 28, 8.5, "Permission Engine", "ALLOW / CONFIRM / DENY + 审计",
         face=BG_AMBER, edge=COLOR_AMBER, title_color=COLOR_AMBER)
    # 第 3 行：状态 / 记忆 / 模型
    _box(ax, 9, 31.5, 25.5, 8.5, "StateStore", "SQLite · 增量快照 · 断点恢复")
    _box(ax, 37, 31.5, 25.5, 8.5, "Memory", "Working / Session / Persistent")
    _box(ax, 65, 31.5, 28, 8.5, "ModelConfig", "OpenAI-compatible LLMClient")
    # 横切事件总线
    _box(ax, 9, 25.4, 84, 3.4, "EventBus  ·  事件信封 / 有界队列 / JSONL + SQLite 持久化（横切：面板与审计的数据源）",
         face="white", edge=COLOR_SKY, title_color=COLOR_SKY, title_size=9)

    # 基础层
    ax.text(3, 12.7, "基础层", fontsize=9.5, color=COLOR_SLATE, fontweight="bold", va="center")
    _box(ax, 10, 9, 26, 7.5, "SQLite（WAL）", "tasks / states / snapshots / audit / events")
    _box(ax, 38, 9, 24, 7.5, "文件系统", "workspace/reports/*.md")
    _box(ax, 64, 9, 28, 7.5, "外部服务", "LLM API · arXiv（可离线 mock 降级）")

    # 层间箭头
    _arrow(ax, (50, 83.8), (50, 80.7), label="Task / 查询", label_offset=(10, 0))
    _arrow(ax, (50, 72.3), (50, 68.4), label="Runtime 执行", label_offset=(11, 0))
    _arrow(ax, (50, 22.8), (50, 16.9), label="持久化 / 调用", label_offset=(12, 0))
    ax.text(97, 2.5, "OS 概念映射：Runtime≈进程执行 · Scheduler≈CPU 调度 · Memory≈内存管理 · "
                     "ToolRuntime≈系统调用 · Permission≈访问控制 · IPC≈进程间通信",
            ha="right", va="bottom", fontsize=7.8, color=COLOR_MUTED)

    fig.savefig(out, dpi=dpi, bbox_inches="tight", pad_inches=0.15)
    plt.close(fig)


# ----------------------------------------------------------------------
# FIG-6 四步执行循环 / 状态转移
# ----------------------------------------------------------------------
def draw_fig6(out: Path, dpi: int) -> None:
    fig, ax = _canvas(11.5, 7.4, "FIG-6  Agent Runtime 四步执行循环与状态转移")

    _box(ax, 33, 70, 30, 12, "① Build Context", "Working + Session + Persistent → prompt",
         face=BG_BLUE, edge=COLOR_BLUE, title_color=COLOR_BLUE)
    _box(ax, 70, 48, 26, 12, "② LLM Decide", "stop / tool_calls / error",
         face=BG_BLUE, edge=COLOR_BLUE, title_color=COLOR_BLUE)
    _box(ax, 33, 24, 30, 12, "③ Tool Execute", "校验 → 权限 → 调用 → 标准化",
         face=BG_GREEN, edge=COLOR_GREEN, title_color=COLOR_GREEN)
    _box(ax, 3, 48, 26, 12, "④ Update State", "messages / observation / status",
         face=BG_BLUE, edge=COLOR_BLUE, title_color=COLOR_BLUE)

    _arrow(ax, (63.5, 76), (69.6, 60.5), label="prompt + tools", rad=-0.12, label_offset=(6, 2))
    _arrow(ax, (83, 47.6), (63.5, 36.2), label="ToolCall[]", rad=-0.12, label_offset=(8, 2))
    _arrow(ax, (32.6, 30), (16.5, 47.6), label="Observation", rad=-0.12, label_offset=(-8, 0))
    _arrow(ax, (16.5, 60.5), (32.6, 76), label="S_t → S_{t+1}", rad=-0.12, label_offset=(-7, 2))

    ax.text(50, 51.5, "单步状态转移\nS$_{t+1}$ = f$_\\theta$(S$_t$, o$_t$)",
            ha="center", va="center", fontsize=13, color=COLOR_TEXT, linespacing=1.6)
    ax.text(50, 45.5, "每完成一步：save(state) + checkpoint(step)\n→ snapshot.saved 事件",
            ha="center", va="center", fontsize=8.6, color=COLOR_MUTED, linespacing=1.4)

    # 右下：落盘与恢复
    _box(ax, 74, 9, 23, 12, "SQLite 增量快照", "基线全量 + 每步 diff\nsnapshots(task_id, step)",
         face=BG_GRAY, edge=COLOR_SLATE)
    _arrow(ax, (61.5, 28.5), (76.5, 21.4), label="checkpoint", label_offset=(1, 2.4))
    # 恢复路径沿画布右侧留白绕行，避免穿过 LLM Decide 框
    ax.plot([99, 99], [20.5, 78], color=COLOR_AMBER, linestyle="--", linewidth=1.2, zorder=3)
    _arrow(ax, (99, 78), (63.6, 78), color=COLOR_AMBER, dashed=True, lw=1.2)
    ax.text(97.2, 69.5, "重启恢复\nrestored=true\nfrom_step=k → k+1", fontsize=7.8,
            color=COLOR_AMBER, ha="right", va="center", linespacing=1.4)

    # 左下：终止条件
    _box(ax, 3, 6, 29, 15, "终止条件（任一命中即返回）",
         "Goal Done  → DONE\nMax Steps  → FAILED(max_steps)\nTimeout    → TIMEOUT\nError      → FAILED",
         face="white", edge=COLOR_RED, title_color=COLOR_RED, title_size=9.5, sub_size=8.4)
    _arrow(ax, (36, 24), (31.6, 21), dashed=True, color=COLOR_RED, lw=1.1)

    # 下方：CONFIRM 挂起
    _box(ax, 38, 5, 32, 12, "CONFIRM 挂起（危险工具）",
         "pending_confirm + WAITING_CONFIRM\n人工 approve → resume 仅执行一次；reject → FAILED",
         face=BG_AMBER, edge=COLOR_AMBER, title_color=COLOR_AMBER, title_size=9.5, sub_size=8.2)
    _arrow(ax, (48, 23.7), (48, 17.2), dashed=True, color=COLOR_AMBER, lw=1.1)
    _arrow(ax, (70, 11), (74.2, 14.5), dashed=True, color=COLOR_AMBER, lw=1.0)

    fig.savefig(out, dpi=dpi, bbox_inches="tight", pad_inches=0.15)
    plt.close(fig)


# ----------------------------------------------------------------------
# FIG-7 权限三态决策流程
# ----------------------------------------------------------------------
def draw_fig7(out: Path, dpi: int) -> None:
    fig, ax = _canvas(12.6, 8.2, "FIG-7  行为级权限三态：ALLOW / CONFIRM / DENY + 审计")

    _box(ax, 33, 85, 34, 8, "ToolCall", "name + arguments（未校验原始 JSON）",
         face="white", edge=COLOR_TEXT, title_color=COLOR_TEXT)
    _box(ax, 33, 72, 34, 8, "① 参数校验", "args_model.model_validate_json",
         face=BG_GRAY, edge=COLOR_SLATE)
    _arrow(ax, (50, 84.6), (50, 80.2))

    # 校验失败旁路
    _box(ax, 76, 72, 21, 8, "invalid_args / unknown_tool", "返回 error，不产生任何副作用",
         face=BG_RED, edge=COLOR_RED, title_color=COLOR_RED, title_size=9)
    _arrow(ax, (67.4, 76), (75.6, 76), color=COLOR_RED, label="失败", label_offset=(0, 1.6))

    _box(ax, 33, 58, 34, 8, "② PermissionEngine.check", "策略 + 工具声明 → 三态决策",
         face=BG_AMBER, edge=COLOR_AMBER, title_color=COLOR_AMBER)
    _arrow(ax, (50, 71.6), (50, 66.4))

    # 策略输入
    _box(ax, 3, 52, 25, 17, "策略快照 PolicyContext",
         "deny_actions\nconfirm_actions\nworkspace_allowlist\ndomain_allowlist\ntool.permission",
         face="white", edge=COLOR_AMBER, title_size=9, sub_size=8)
    _arrow(ax, (28.4, 60.5), (32.6, 61.5), color=COLOR_AMBER, lw=1.1)

    # 三态分支
    _box(ax, 3, 34, 27, 10, "ALLOW", "白名单内 / 只读 / 低风险",
         face=BG_GREEN, edge=COLOR_GREEN, title_color=COLOR_GREEN)
    _box(ax, 36.5, 34, 27, 10, "CONFIRM", "send_email 等敏感动作",
         face=BG_AMBER, edge=COLOR_AMBER, title_color=COLOR_AMBER)
    _box(ax, 70, 34, 27, 10, "DENY", "delete_data / 越权路径 / 非白名单域名",
         face=BG_RED, edge=COLOR_RED, title_color=COLOR_RED, title_size=10)

    _arrow(ax, (45, 57.6), (20, 44.4), color=COLOR_GREEN, rad=0.1, label="allow")
    _arrow(ax, (50, 57.6), (50, 44.4), color=COLOR_AMBER, label="confirm")
    _arrow(ax, (55, 57.6), (80, 44.4), color=COLOR_RED, rad=-0.1, label="deny")

    # ALLOW：执行
    _box(ax, 3, 19, 27, 9, "③ 执行工具", "await tool(**args) → ToolResult",
         face="white", edge=COLOR_GREEN)
    _arrow(ax, (16.5, 33.6), (16.5, 28.4), color=COLOR_GREEN)
    _box(ax, 3, 7, 27, 8, "tool_result", "标准化 payload 回填 Observation",
         face=BG_GREEN, edge=COLOR_GREEN)
    _arrow(ax, (16.5, 18.6), (16.5, 15.4), color=COLOR_GREEN)

    # CONFIRM：挂起 + 人工
    _box(ax, 36.5, 19, 27, 9, "挂起", "pending_confirm + WAITING_CONFIRM",
         face="white", edge=COLOR_AMBER)
    _arrow(ax, (50, 33.6), (50, 28.4), color=COLOR_AMBER)
    _box(ax, 36.5, 7, 27, 8, "人工确认 approve / reject", "approve：resume 仅执行一次；reject：FAILED",
         face=BG_AMBER, edge=COLOR_AMBER, title_size=9, sub_size=8)
    _arrow(ax, (50, 18.6), (50, 15.4), color=COLOR_AMBER)

    # DENY：终止
    _box(ax, 70, 19, 27, 9, "拒绝并终止该 call", "Observation(kind=denied)",
         face=BG_RED, edge=COLOR_RED, title_color=COLOR_RED, title_size=9)
    _arrow(ax, (83.5, 33.6), (83.5, 28.4), color=COLOR_RED)
    _box(ax, 70, 7, 27, 8, "无副作用", "后续 call 不再执行（pending 短路）",
         face=BG_RED, edge=COLOR_RED, title_color=COLOR_RED, title_size=9)
    _arrow(ax, (83.5, 18.6), (83.5, 15.4), color=COLOR_RED)

    # 审计
    audit = FancyBboxPatch((3, 1.2), 94, 3.6, boxstyle="round,pad=0.25,rounding_size=0.9",
                           linewidth=1.1, edgecolor=COLOR_SKY, facecolor="white", zorder=2)
    ax.add_patch(audit)
    ax.text(50, 3.0, "每次判定写入 audit_log（tool / args / decision / reason）+ 发布 permission.decision 事件",
            ha="center", va="center", fontsize=8.8, color=COLOR_SKY, zorder=3)

    ax.text(97, 64, "判定顺序\n1 deny_actions\n2 confirm_actions\n3 实际落盘路径\n4 域名白名单\n5 工具声明",
            ha="right", va="top", fontsize=7.8, color=COLOR_MUTED, linespacing=1.45)

    fig.savefig(out, dpi=dpi, bbox_inches="tight", pad_inches=0.15)
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description="生成 FIG-5/6/7 示意图")
    parser.add_argument("--out-dir", default="docs/figures")
    parser.add_argument("--dpi", type=int, default=200)
    parser.add_argument("--only", choices=["fig5", "fig6", "fig7"], help="只生成某一张")
    args = parser.parse_args()

    _configure()
    out_dir = Path(args.out_dir)
    if not out_dir.is_absolute():
        out_dir = ROOT / out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    jobs = {
        "fig5": ("fig5-arch.png", draw_fig5),
        "fig6": ("fig6-loop.png", draw_fig6),
        "fig7": ("fig7-permission.png", draw_fig7),
    }
    for key, (name, fn) in jobs.items():
        if args.only and args.only != key:
            continue
        path = out_dir / name
        fn(path, args.dpi)
        print(f"[OK] {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
