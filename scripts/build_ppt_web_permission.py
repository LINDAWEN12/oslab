"""生成交互 / 安全模块负责的 4 页 PPT（PPT-3 / 9 / 10 / 11）。

依赖 ``python-pptx``（仅构建用）：

    python -m pip install python-pptx
    python scripts/build_ppt_web_permission.py

输出：``docs/ppt/MiniAgentOS-web-permission-PPT3-9-10-11.pptx``
"""

from __future__ import annotations

from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "docs" / "ppt" / "assets"
OUT = ROOT / "docs" / "ppt" / "MiniAgentOS-web-permission-PPT3-9-10-11.pptx"

# ---------------------------------------------------------------- palette
INK = RGBColor(0x1E, 0x29, 0x3B)
MUTED = RGBColor(0x64, 0x74, 0x8B)
BLUE = RGBColor(0x25, 0x63, 0xEB)
GREEN = RGBColor(0x05, 0x96, 0x69)
AMBER = RGBColor(0xD9, 0x77, 0x06)
RED = RGBColor(0xDC, 0x26, 0x26)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
LINE = RGBColor(0xE2, 0xE8, 0xF0)
TINT_BLUE = RGBColor(0xEF, 0xF6, 0xFF)
TINT_GREEN = RGBColor(0xEC, 0xFD, 0xF5)
TINT_AMBER = RGBColor(0xFF, 0xFB, 0xEB)
TINT_RED = RGBColor(0xFE, 0xF2, 0xF2)
TINT_GRAY = RGBColor(0xF8, 0xFA, 0xFC)
DARK = RGBColor(0x0F, 0x11, 0x15)

BODY = "Microsoft YaHei"
MONO = "Consolas"


def add_paras(slide, x, y, w, h, paras, *, anchor=MSO_ANCHOR.TOP):
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = anchor
    for idx, para in enumerate(paras):
        p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        p.alignment = para.get("align", PP_ALIGN.LEFT)
        if "space_before" in para:
            p.space_before = Pt(para["space_before"])
        if "space_after" in para:
            p.space_after = Pt(para["space_after"])
        p.line_spacing = para.get("line_spacing", 1.0)
        runs = para.get("runs") or [(para.get("text", ""), {})]
        for text, style in runs:
            r = p.add_run()
            r.text = text
            r.font.name = style.get("font", BODY)
            r.font.size = Pt(style.get("size", para.get("size", 12)))
            r.font.bold = style.get("bold", para.get("bold", False))
            r.font.color.rgb = style.get("color", para.get("color", INK))
    return box


def card(slide, x, y, w, h, fill, *, line=None, radius=0.07):
    shp = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    if fill is None:
        shp.fill.background()
    else:
        shp.fill.solid()
        shp.fill.fore_color.rgb = fill
    if line is None:
        shp.line.fill.background()
    else:
        shp.line.color.rgb = line
        shp.line.width = Pt(1)
    shp.shadow.inherit = False
    try:
        shp.adjustments[0] = radius
    except (IndexError, ValueError):
        pass
    shp.text_frame.text = ""
    return shp


def picture(slide, path: Path, x, y, w):
    from PIL import Image

    with Image.open(path) as im:
        ratio = im.size[0] / im.size[1]
    h = w / ratio
    card(slide, x - 0.02, y - 0.02, w + 0.04, h + 0.04, WHITE, line=LINE, radius=0.03)
    slide.shapes.add_picture(str(path), Inches(x), Inches(y), Inches(w), Inches(h))
    return h


def header(slide, kicker: str, title: str, subtitle: str):
    add_paras(slide, 0.55, 0.26, 8.0, 0.3, [
        {"text": kicker, "size": 10, "bold": True, "color": BLUE},
    ])
    add_paras(slide, 0.55, 0.52, 12.2, 0.62, [
        {"text": title, "size": 30, "bold": True, "color": INK},
    ])
    add_paras(slide, 0.57, 1.12, 12.2, 0.35, [
        {"text": subtitle, "size": 13, "color": MUTED},
    ])


def footer(slide, label: str, source: str = ""):
    add_paras(slide, 0.55, 7.16, 6.0, 0.22, [
        {"text": label, "size": 9, "color": MUTED},
    ])
    if source:
        add_paras(slide, 7.2, 7.16, 5.6, 0.22, [
            {"text": source, "size": 8, "color": MUTED, "align": PP_ALIGN.RIGHT},
        ])


def build() -> None:
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]

    # ------------------------------------------------------------ PPT-3
    s = prs.slides.add_slide(blank)
    header(s, "ARCHITECTURE", "系统架构", "四层分层 · 九大模块 · 一套可替换的内核")
    picture(s, ROOT / "docs/figures/fig5-arch.png", 0.55, 1.62, 8.55)

    layers = [
        ("交互层", "CLI · Web UI · 只读面板 · 守护进程"),
        ("应用层", "Collector → Reader → Writer（SharedState）"),
        ("内核层", "9 大模块 + 横切 EventBus"),
        ("基础层", "SQLite(WAL) · 文件系统 · LLM / arXiv"),
    ]
    y = 1.62
    for name, desc in layers:
        add_paras(s, 9.42, y, 3.4, 0.34, [{"text": name, "size": 12.5, "bold": True, "color": INK}])
        add_paras(s, 9.42, y + 0.32, 3.4, 0.34, [{"text": desc, "size": 9.2, "color": MUTED}])
        y += 1.02

    card(s, 9.42, 5.85, 3.4, 0.92, TINT_BLUE, line=None)
    add_paras(s, 9.62, 5.97, 3.0, 0.3, [{"text": "9 大模块 + EventBus", "size": 12, "bold": True, "color": BLUE}])
    add_paras(s, 9.62, 6.3, 3.0, 0.3, [{"text": "124 项测试 · CI 双平台", "size": 8.8, "color": MUTED}])

    footer(s, "Mini AgentOS · 交互 / 安全模块", "FIG-5")
    s.notes_slide.notes_text_frame.text = (
        "这张图是分层架构：上面是交互层与应用层，中间是九个内核模块，下面落 SQLite 和外部服务。"
        "可以把它和传统 OS 对照：Runtime 对应进程执行，Scheduler 对应 CPU 调度，Memory 对应内存管理，"
        "Tool Runtime 对应系统调用，Permission 对应访问控制。Web 与 CLI 复用同一套 build_system，看到的是同一份状态。"
    )

    # ------------------------------------------------------------ PPT-9
    s = prs.slides.add_slide(blank)
    header(s, "TOOL RUNTIME", "工具调用中间件", "模型输出是不可信输入：校验 → 权限 → 执行 → 标准化")
    picture(s, ROOT / "docs/figures/fig7-permission.png", 0.55, 1.6, 6.35)
    add_paras(s, 0.57, 5.9, 6.3, 0.24, [
        {"text": "FIG-7：四步链路中的“② 权限”展开", "size": 8.5, "color": MUTED},
    ])

    steps = [
        ("01", "参数校验", "model_validate_json 失败 → invalid_args，零副作用", BLUE),
        ("02", "权限检查", "ALLOW / CONFIRM / DENY，策略与工具解耦", AMBER),
        ("03", "调用工具", "await tool(**args)；异常统一转 tool_error", GREEN),
        ("04", "结果标准化", "Observation(tool_result / error / denied / pending)", BLUE),
    ]
    y = 1.55
    for num, title, desc, color in steps:
        add_paras(s, 7.22, y - 0.04, 0.75, 0.5, [
            {"text": num, "size": 20, "bold": True, "color": color},
        ])
        add_paras(s, 7.95, y, 5.0, 0.32, [
            {"text": title, "size": 13.5, "bold": True, "color": INK},
        ])
        add_paras(s, 7.95, y + 0.3, 5.0, 0.38, [
            {"text": desc, "size": 9.3, "color": MUTED},
        ])
        y += 1.05

    card(s, 7.22, 5.95, 5.55, 0.88, TINT_BLUE, line=None)
    add_paras(s, 7.42, 6.06, 5.2, 0.3, [
        {"text": "单一来源 schema：模型看到的定义 == 运行时校验的模型", "size": 9.4, "bold": True, "color": BLUE},
    ])
    add_paras(s, 7.42, 6.38, 5.2, 0.3, [
        {"text": "13 项契约测试：未知工具 / 非法参数 / 多 call 顺序 / pending 短路", "size": 8.3, "color": MUTED},
    ])
    footer(s, "Mini AgentOS · 交互 / 安全模块", "FIG-7")
    s.notes_slide.notes_text_frame.text = (
        "模型说“我要调用 send_email”，这只是一段字符串，不能直接信。中间件先按同一个 schema 校验参数，"
        "再问权限引擎，通过后才真正执行，最后把结果标准化成 Observation。参数错、工具不存在、越权、"
        "需要人工确认，这四种情况都在调用之前被分流。"
    )

    # ------------------------------------------------------------ PPT-10
    s = prs.slides.add_slide(blank)
    header(s, "PERMISSION", "权限三态", "行为级访问控制：Allow / Confirm / Deny + 全量审计")

    add_paras(s, 0.55, 1.45, 5.2, 0.24, [
        {"text": "REC-3  Allow / Deny：白名单内放行，越权写 / 删被拒且零副作用", "size": 8.6, "color": MUTED},
    ])
    picture(s, ASSETS / "rec3.png", 0.55, 1.68, 5.0)
    add_paras(s, 0.55, 4.36, 4.6, 0.24, [
        {"text": "REC-4  Confirm：挂起 → approve 幂等 → 审计留痕", "size": 8.6, "color": MUTED},
    ])
    picture(s, ASSETS / "rec4.png", 0.55, 4.59, 5.0)
    add_paras(s, 0.55, 6.78, 5.3, 0.24, [
        {"text": "REC-5：非法参数在权限之前被拦下（invalid_args / unknown_tool）", "size": 8.2, "color": MUTED},
    ])

    cards = [
        ("ALLOW", "白名单内读写 · 低风险动作", TINT_GREEN, GREEN),
        ("CONFIRM", "敏感动作挂起等待确认", TINT_AMBER, AMBER),
        ("DENY", "越权路径 / 删除 / 非法域名", TINT_RED, RED),
    ]
    x = 6.05
    for name, desc, fill, color in cards:
        card(s, x, 1.55, 2.1, 1.55, fill, line=None)
        add_paras(s, x + 0.2, 1.72, 1.8, 0.34, [
            {"text": name, "size": 14, "bold": True, "color": color},
        ])
        add_paras(s, x + 0.2, 2.1, 1.75, 0.8, [
            {"text": desc, "size": 8.4, "color": MUTED, "line_spacing": 1.25},
        ])
        x += 2.22

    add_paras(s, 6.05, 3.35, 6.6, 0.26, [
        {"text": "判定顺序（优先级从高到低）", "size": 9.5, "bold": True, "color": MUTED},
    ])
    rules = [
        ("①", "deny_actions", "删除 / rm / drop 等一律拒绝"),
        ("②", "confirm_actions", "敏感动作挂起，等待人工决策"),
        ("③", "实际落盘路径", "write_brief 按 report_dir/date.md 校验，防穿越"),
        ("④", "域名白名单", "允许真子域，拒绝 evilarxiv.org 这类伪装"),
        ("⑤", "工具声明", "工具自身 permission 兜底"),
    ]
    y = 3.65
    for num, key, desc in rules:
        add_paras(s, 6.05, y, 0.32, 0.3, [{"text": num, "size": 9.5, "bold": True, "color": BLUE}])
        add_paras(s, 6.4, y, 1.55, 0.3, [{"text": key, "size": 9.5, "bold": True, "color": INK, "font": MONO}])
        add_paras(s, 7.95, y, 4.65, 0.3, [{"text": desc, "size": 8.8, "color": MUTED}])
        y += 0.36

    card(s, 6.05, 5.55, 6.55, 0.92, TINT_BLUE, line=None)
    add_paras(s, 6.25, 5.66, 6.2, 0.3, [
        {"text": "每次判定写入 audit_log + 发布 permission.decision", "size": 9.6, "bold": True, "color": BLUE},
    ])
    add_paras(s, 6.25, 5.98, 6.2, 0.34, [
        {"text": "approve / reject 同样留痕；18 项权限契约 + 4 项 e2e", "size": 8.3, "color": MUTED},
    ])
    footer(s, "Mini AgentOS · 交互 / 安全模块", "REC-3 / REC-4 / REC-5")
    s.notes_slide.notes_text_frame.text = (
        "权限不是文件读写位，而是行为级的三态。判定有优先级：先看明确禁止的，再看需要人工确认的，"
        "然后才看路径和域名白名单。需要确认的动作会挂起落库，进程重启也不丢；批准只执行一次，"
        "拒绝不留副作用；每一次判断都进审计表。"
    )

    # ------------------------------------------------------------ PPT-11
    s = prs.slides.add_slide(blank)
    header(s, "WEB CONSOLE", "Web UI", "四视图只读 + 一个写操作：人工确认")
    picture(s, ROOT / "docs/evidence/web-real-task.png", 0.55, 1.5, 8.25)
    add_paras(s, 0.57, 6.28, 8.2, 0.26, [
        {"text": "真实任务：5 次工具调用 · 6 步 · 6 个快照 · 审计全 allow", "size": 8.8, "color": MUTED},
    ])

    add_paras(s, 9.05, 1.45, 3.7, 0.26, [
        {"text": "四个视图", "size": 9.5, "bold": True, "color": MUTED},
    ])
    views = [
        ("01", "任务队列与调度", "状态徽标 · profile · 依赖 · step"),
        ("02", "执行轨迹", "task / model / tool / 权限决策"),
        ("03", "工具与权限决策", "审计表：时间 · 工具 · 决策 · 参数"),
        ("04", "快照", "已保存 step 与最近快照"),
    ]
    y = 1.75
    for num, title, desc in views:
        add_paras(s, 9.05, y, 0.4, 0.3, [{"text": num, "size": 10.5, "bold": True, "color": BLUE}])
        add_paras(s, 9.45, y - 0.01, 3.3, 0.3, [{"text": title, "size": 11, "bold": True, "color": INK}])
        add_paras(s, 9.45, y + 0.26, 3.3, 0.3, [{"text": desc, "size": 8.3, "color": MUTED}])
        y += 0.78

    card(s, 9.05, 4.98, 3.75, 0.72, DARK, line=None)
    add_paras(s, 9.22, 5.12, 3.45, 0.3, [
        {"text": "python -m cli web --port 8000", "size": 9.6, "color": WHITE, "font": MONO},
    ])
    add_paras(s, 9.05, 5.86, 3.75, 0.55, [
        {"text": "waiting_confirm → Approve / Reject", "size": 9.3, "bold": True, "color": INK},
        {"text": "→ runtime.resume（与 CLI 等价 · 幂等）", "size": 8.8, "color": MUTED, "space_before": 2},
    ])
    add_paras(s, 9.05, 6.62, 3.75, 0.4, [
        {"text": "默认只监听 127.0.0.1 · 前端零构建 · 2 秒轮询", "size": 8.2, "color": MUTED},
    ])
    footer(s, "Mini AgentOS · 交互 / 安全模块", "REC-6")
    s.notes_slide.notes_text_frame.text = (
        "内核把每一步写成事件和审计，Web 控制台只是数据的另一种呈现。左边选任务，右边看轨迹、"
        "权限决策和快照；遇到 waiting_confirm 直接点 Approve，走的是和命令行完全相同的 resume 接口。"
        "它默认只监听本机，前端没有构建链，一条命令就能起来。"
    )

    OUT.parent.mkdir(parents=True, exist_ok=True)
    prs.save(OUT)
    print(f"[OK] {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    build()
