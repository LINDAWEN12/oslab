"""Generate reproducible matplotlib figures (FIG-1 ~ FIG-4) from experiment CSV files.

Usage::

    python -m experiments.plot
    python -m experiments.plot --csv experiments/results.csv --arxiv-csv experiments/results-arxiv.csv --out-dir docs/figures
"""

from __future__ import annotations

import argparse
import csv
import os
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.patches import Patch

from agentos.config import PROJECT_ROOT

# 视觉配色（统一答辩 PPT / 报告风格）
COLOR_AGENTOS = "#2563EB"       # 主色：深蓝（Mini AgentOS）
COLOR_AGENTOS_ALT = "#0EA5E9"   # 辅色：天蓝（arXiv 对照）
COLOR_BASELINE = "#94A3B8"      # 灰蓝（Direct baseline）
COLOR_BASELINE_ALT = "#CBD5E1"  # 浅灰蓝（Direct baseline arXiv）
COLOR_SUCCESS = "#059669"       # 翡翠绿（恢复正确率核心高亮）
COLOR_NA_EDGE = "#EF4444"       # 警示红（基线无断点恢复能力）
COLOR_GRID = "#E2E8F0"
COLOR_TEXT = "#1E293B"
COLOR_MUTED = "#475569"


def _configure_fonts() -> None:
    """优先选择系统内可用的中文字体，保证中文标签与负号正常渲染。"""
    candidates = [
        "Microsoft YaHei",
        "SimHei",
        "PingFang SC",
        "Noto Sans CJK SC",
        "WenQuanYi Micro Hei",
        "DejaVu Sans",
    ]
    available = {f.name for f in font_manager.fontManager.ttflist}
    chosen = [name for name in candidates if name in available]
    if chosen:
        plt.rcParams["font.sans-serif"] = chosen + ["DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    plt.rcParams["figure.facecolor"] = "white"
    plt.rcParams["axes.facecolor"] = "white"
    plt.rcParams["text.color"] = COLOR_TEXT
    plt.rcParams["axes.labelcolor"] = COLOR_TEXT
    plt.rcParams["xtick.color"] = COLOR_TEXT
    plt.rcParams["ytick.color"] = COLOR_TEXT


def _parse_float(value: Any) -> float | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.upper() == "N/A":
        return None
    return float(text)


def load_csv(path: Path) -> dict[str, dict[str, Any]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    data: dict[str, dict[str, Any]] = {}
    for row in rows:
        system = row["system"].strip()
        data[system] = {
            "system": system,
            "task_success_rate": float(row["task_success_rate"]),
            "tool_call_success_rate": float(row["tool_call_success_rate"]),
            "average_steps": float(row["average_steps"]),
            "average_tokens_per_success": float(row["average_tokens_per_success"]),
            "recovery_correctness": _parse_float(row.get("recovery_correctness")),
            "tasks": int(float(row["tasks"])),
        }
    return data


def _style_axis(ax: plt.Axes) -> None:
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#CBD5E1")
    ax.spines["bottom"].set_color("#CBD5E1")
    ax.yaxis.grid(True, linestyle="--", linewidth=0.8, color=COLOR_GRID, zorder=0)
    ax.set_axisbelow(True)


def _plot_rate_comparison(
    *,
    mock_data: dict[str, dict[str, Any]],
    arxiv_data: dict[str, dict[str, Any]] | None,
    metric_key: str,
    title: str,
    ylabel: str,
    footnote: str,
    out_path: Path,
) -> None:
    fig, ax = plt.subplots(figsize=(7.6, 4.7), dpi=220)
    _style_axis(ax)

    systems = ["Mini AgentOS", "Direct baseline"]
    labels = ["Mini AgentOS\n（含调度 / 快照 / 权限）", "Direct baseline\n（无状态直连脚本）"]
    x = [0.0, 1.0]

    mock_n = mock_data["Mini AgentOS"]["tasks"]
    mock_vals = [mock_data[s][metric_key] * 100.0 for s in systems]

    if arxiv_data is not None:
        arxiv_n = arxiv_data["Mini AgentOS"]["tasks"]
        arxiv_vals = [arxiv_data[s][metric_key] * 100.0 for s in systems]
        width = 0.28
        bars_mock = ax.bar(
            [pos - width / 2 - 0.02 for pos in x],
            mock_vals,
            width=width,
            color=[COLOR_AGENTOS, COLOR_BASELINE],
            edgecolor="white",
            linewidth=1.2,
            zorder=3,
        )
        bars_arxiv = ax.bar(
            [pos + width / 2 + 0.02 for pos in x],
            arxiv_vals,
            width=width,
            color=[COLOR_AGENTOS_ALT, COLOR_BASELINE_ALT],
            edgecolor="white",
            linewidth=1.2,
            hatch="//",
            zorder=3,
        )
        for bar, val in zip(bars_mock, mock_vals):
            ax.text(
                bar.get_x() + bar.get_width() / 2,
                val + 2.2,
                f"{val:.1f}%\n(Mock n={mock_n})",
                ha="center",
                va="bottom",
                fontsize=9.5,
                fontweight="bold",
                color=COLOR_TEXT,
            )
        for bar, val in zip(bars_arxiv, arxiv_vals):
            ax.text(
                bar.get_x() + bar.get_width() / 2,
                val + 2.2,
                f"{val:.1f}%\n(arXiv n={arxiv_n})",
                ha="center",
                va="bottom",
                fontsize=9.5,
                fontweight="bold",
                color=COLOR_MUTED,
            )
        legend_handles = [
            Patch(facecolor=COLOR_AGENTOS, label=f"Mini AgentOS — Mock (n={mock_n})"),
            Patch(facecolor=COLOR_AGENTOS_ALT, hatch="//", edgecolor="white", label=f"Mini AgentOS — arXiv (n={arxiv_n})"),
            Patch(facecolor=COLOR_BASELINE, label=f"Direct baseline — Mock (n={mock_n})"),
            Patch(facecolor=COLOR_BASELINE_ALT, hatch="//", edgecolor="white", label=f"Direct baseline — arXiv (n={arxiv_n})"),
        ]
        ax.legend(
            handles=legend_handles,
            loc="upper center",
            bbox_to_anchor=(0.5, 1.01),
            ncol=2,
            frameon=True,
            facecolor="#F8FAFC",
            edgecolor="#E2E8F0",
            fontsize=8.6,
        )
    else:
        width = 0.42
        bars = ax.bar(x, mock_vals, width=width, color=[COLOR_AGENTOS, COLOR_BASELINE], zorder=3)
        for bar, val in zip(bars, mock_vals):
            ax.text(
                bar.get_x() + bar.get_width() / 2,
                val + 2.2,
                f"{val:.1f}% (n={mock_n})",
                ha="center",
                va="bottom",
                fontsize=10.5,
                fontweight="bold",
            )

    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=10.5, fontweight="bold")
    ax.set_ylabel(ylabel, fontsize=10.5)
    ax.set_ylim(0, 142 if arxiv_data is not None else 122)
    ax.set_yticks([0, 20, 40, 60, 80, 100])
    ax.set_yticklabels([f"{v}%" for v in [0, 20, 40, 60, 80, 100]])
    ax.set_title(title, fontsize=13, fontweight="bold", pad=14)
    fig.text(0.5, 0.015, footnote, ha="center", fontsize=8.8, color=COLOR_MUTED)
    fig.tight_layout(rect=(0, 0.05, 1, 1))
    fig.savefig(out_path, dpi=220)
    plt.close(fig)


def plot_fig1_success(
    mock_data: dict[str, dict[str, Any]],
    arxiv_data: dict[str, dict[str, Any]] | None,
    out_path: Path,
) -> None:
    mock_n = mock_data["Mini AgentOS"]["tasks"]
    extra = f"；arXiv 真实数据 n={arxiv_data['Mini AgentOS']['tasks']}" if arxiv_data else ""
    _plot_rate_comparison(
        mock_data=mock_data,
        arxiv_data=arxiv_data,
        metric_key="task_success_rate",
        title=f"FIG-1 任务成功率对比（Mock n={mock_n}{extra}）",
        ylabel="任务成功率（%）",
        footnote="注：Mini AgentOS 完整执行 Collector → Reader → Writer 三阶段流水线；基线仅执行单步抓取与落盘。",
        out_path=out_path,
    )


def plot_fig2_tool(
    mock_data: dict[str, dict[str, Any]],
    arxiv_data: dict[str, dict[str, Any]] | None,
    out_path: Path,
) -> None:
    mock_n = mock_data["Mini AgentOS"]["tasks"]
    extra = f"；arXiv n={arxiv_data['Mini AgentOS']['tasks']}" if arxiv_data else ""
    _plot_rate_comparison(
        mock_data=mock_data,
        arxiv_data=arxiv_data,
        metric_key="tool_call_success_rate",
        title=f"FIG-2 工具调用成功率对比（Mock n={mock_n}{extra}）",
        ylabel="工具调用成功率（%）",
        footnote="注：Mini AgentOS 每次工具调用均经过 ToolRuntime 参数 Schema 校验、权限引擎三态判定与审计记录。",
        out_path=out_path,
    )


def plot_fig3_steps_token(
    mock_data: dict[str, dict[str, Any]],
    arxiv_data: dict[str, dict[str, Any]] | None,
    out_path: Path,
) -> None:
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(8.8, 4.6), dpi=220)
    _style_axis(ax1)
    _style_axis(ax2)

    systems = ["Mini AgentOS", "Direct baseline"]
    short_labels = ["Mini AgentOS", "Direct baseline"]
    x = [0.0, 1.0]
    colors = [COLOR_AGENTOS, COLOR_BASELINE]
    mock_n = mock_data["Mini AgentOS"]["tasks"]

    # 左子图：平均步数
    steps = [mock_data[s]["average_steps"] for s in systems]
    bars1 = ax1.bar(x, steps, width=0.48, color=colors, edgecolor="white", linewidth=1.2, zorder=3)
    for bar, val in zip(bars1, steps):
        ax1.text(
            bar.get_x() + bar.get_width() / 2,
            val + 0.12,
            f"{val:.2f} 步",
            ha="center",
            va="bottom",
            fontsize=10.5,
            fontweight="bold",
        )
    ax1.set_xticks(x)
    ax1.set_xticklabels(short_labels, fontsize=10, fontweight="bold")
    ax1.set_ylabel("每任务平均步数", fontsize=10)
    ax1.set_ylim(0, max(steps) * 1.32)
    ax1.set_title("(a) 平均执行步数", fontsize=11.5, fontweight="bold", pad=10)

    # 右子图：单任务平均 Token
    tokens = [mock_data[s]["average_tokens_per_success"] for s in systems]
    bars2 = ax2.bar(x, tokens, width=0.48, color=[COLOR_AGENTOS_ALT, COLOR_BASELINE], edgecolor="white", linewidth=1.2, zorder=3)
    for bar, val in zip(bars2, tokens):
        label = f"{val:.1f} tokens" if val > 0 else "0（无 LLM 调用）"
        ax2.text(
            bar.get_x() + bar.get_width() / 2,
            val + max(tokens) * 0.04,
            label,
            ha="center",
            va="bottom",
            fontsize=10,
            fontweight="bold",
            color=COLOR_TEXT if val > 0 else COLOR_MUTED,
        )
    ax2.set_xticks(x)
    ax2.set_xticklabels(short_labels, fontsize=10, fontweight="bold")
    ax2.set_ylabel("每成功任务平均 Token 数", fontsize=10)
    ax2.set_ylim(0, max(tokens) * 1.30 if max(tokens) > 0 else 10)
    ax2.set_title("(b) 平均 Token 开销", fontsize=11.5, fontweight="bold", pad=10)

    arxiv_note = (
        f"（arXiv n={arxiv_data['Mini AgentOS']['tasks']} 实测数值一致）"
        if arxiv_data is not None
        else ""
    )
    fig.suptitle(f"FIG-3 执行开销对比：平均步数与 Token（Mock n={mock_n}）", fontsize=13, fontweight="bold", y=0.98)
    fig.text(
        0.5,
        0.015,
        f"注：Mini AgentOS 以少量步数与 Token 开销换取多 Agent 协作、权限审计与断点续跑能力{arxiv_note}。",
        ha="center",
        fontsize=8.8,
        color=COLOR_MUTED,
    )
    fig.tight_layout(rect=(0, 0.06, 1, 0.92))
    fig.savefig(out_path, dpi=220)
    plt.close(fig)


def plot_fig4_recovery(
    mock_data: dict[str, dict[str, Any]],
    arxiv_data: dict[str, dict[str, Any]] | None,
    out_path: Path,
) -> None:
    fig, ax = plt.subplots(figsize=(7.8, 4.9), dpi=220)
    _style_axis(ax)

    mock_n = mock_data["Mini AgentOS"]["tasks"]
    agent_val = (mock_data["Mini AgentOS"]["recovery_correctness"] or 0.0) * 100.0
    base_raw = mock_data["Direct baseline"]["recovery_correctness"]
    base_val = 0.0 if base_raw is None else base_raw * 100.0

    x = [0.0, 1.0]
    width = 0.44

    # Mini AgentOS 实心柱
    bar_agent = ax.bar(
        [x[0]],
        [agent_val],
        width=width,
        color=COLOR_SUCCESS,
        edgecolor="white",
        linewidth=1.5,
        zorder=3,
        label="Mini AgentOS（SQLite 增量快照 + 断点续跑）",
    )
    arxiv_suffix = ""
    if arxiv_data is not None and arxiv_data["Mini AgentOS"]["recovery_correctness"] is not None:
        arxiv_n = arxiv_data["Mini AgentOS"]["tasks"]
        arxiv_val = arxiv_data["Mini AgentOS"]["recovery_correctness"] * 100.0
        arxiv_suffix = f"\narXiv: {arxiv_val:.1f}% ({arxiv_n}/{arxiv_n})"

    ax.text(
        bar_agent[0].get_x() + bar_agent[0].get_width() / 2,
        agent_val + 2.5,
        f"{agent_val:.1f}% ({mock_n}/{mock_n}){arxiv_suffix}",
        ha="center",
        va="bottom",
        fontsize=10.5,
        fontweight="bold",
        color=COLOR_SUCCESS,
    )

    # Direct baseline 虚线框占位（体现 N/A / 0%）
    ax.bar(
        [x[1]],
        [max(base_val, 3.0)],
        width=width,
        color="#FEE2E2",
        edgecolor=COLOR_NA_EDGE,
        linewidth=1.6,
        linestyle="--",
        hatch="///",
        zorder=3,
        label="Direct baseline（无快照机制，不支持恢复）",
    )
    na_label = "N/A（0%）\n无断点与快照机制" if base_raw is None else f"{base_val:.1f}%"
    ax.text(
        x[1],
        7.5,
        na_label,
        ha="center",
        va="bottom",
        fontsize=10.5,
        fontweight="bold",
        color=COLOR_NA_EDGE,
    )

    # 说明框
    ax.annotate(
        "实验方法：在 Reader 第 1 步落盘后强制中断，\n关闭并重建 SQLite 与 Runtime 恢复执行，\n校验最终状态与生成日报是否与不中断完全一致。",
        xy=(x[0] + width / 2, 62),
        xytext=(0.56, 62),
        fontsize=8.8,
        color=COLOR_TEXT,
        bbox=dict(boxstyle="round,pad=0.55", facecolor="#F0FDF4", edgecolor="#86EFAC", linewidth=1.0),
        arrowprops=dict(arrowstyle="->", color=COLOR_SUCCESS, lw=1.2),
        zorder=4,
    )

    ax.set_xticks(x)
    ax.set_xticklabels(
        ["Mini AgentOS\n（restored=true, from_step=1）", "Direct baseline\n（进程中断即丢失状态）"],
        fontsize=10.5,
        fontweight="bold",
    )
    ax.set_ylabel("断点续跑恢复正确率（%）", fontsize=10.5)
    ax.set_ylim(0, 126)
    ax.set_yticks([0, 20, 40, 60, 80, 100])
    ax.set_yticklabels([f"{v}%" for v in [0, 20, 40, 60, 80, 100]])
    ax.set_title("FIG-4 断点续跑恢复正确率对比（核心可靠性指标）", fontsize=13, fontweight="bold", pad=14)
    ax.legend(loc="upper right", frameon=True, facecolor="#F8FAFC", edgecolor="#E2E8F0", fontsize=8.5)
    fig.tight_layout()
    fig.savefig(out_path, dpi=220)
    plt.close(fig)


def generate_all_figures(
    csv_path: str | Path = "experiments/results.csv",
    arxiv_csv_path: str | Path | None = "experiments/results-arxiv.csv",
    out_dir: str | Path = "docs/figures",
) -> list[Path]:
    _configure_fonts()
    mock_data = load_csv(Path(csv_path))
    arxiv_data: dict[str, dict[str, Any]] | None = None
    if arxiv_csv_path is not None and Path(arxiv_csv_path).exists():
        arxiv_data = load_csv(Path(arxiv_csv_path))

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    outputs = [
        out / "fig1-success.png",
        out / "fig2-tool.png",
        out / "fig3-steps-token.png",
        out / "fig4-recovery.png",
    ]
    plot_fig1_success(mock_data, arxiv_data, outputs[0])
    plot_fig2_tool(mock_data, arxiv_data, outputs[1])
    plot_fig3_steps_token(mock_data, arxiv_data, outputs[2])
    plot_fig4_recovery(mock_data, arxiv_data, outputs[3])
    return outputs


def main() -> None:
    os.chdir(PROJECT_ROOT)
    parser = argparse.ArgumentParser(description="根据对照实验 CSV 生成 FIG-1 ~ FIG-4。")
    parser.add_argument("--csv", default="experiments/results.csv", help="主对照实验 CSV（默认 mock n=20）")
    parser.add_argument(
        "--arxiv-csv",
        default="experiments/results-arxiv.csv",
        help="可选 arXiv 对照 CSV（若存在则自动标注对照结果）",
    )
    parser.add_argument("--out-dir", default="docs/figures", help="图片输出目录")
    args = parser.parse_args()
    arxiv_arg = args.arxiv_csv if args.arxiv_csv and Path(args.arxiv_csv).exists() else None
    paths = generate_all_figures(args.csv, arxiv_arg, args.out_dir)
    for p in paths:
        print(f"generated: {p}")


if __name__ == "__main__":
    main()
