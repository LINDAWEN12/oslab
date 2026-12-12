"""标准输出编码兜底：Windows 控制台（cp1252 / cp936）打印中文不再抛异常。

Windows CI runner 默认使用 cp1252，``print("简报输出: ...")`` 会触发
``UnicodeEncodeError``。CLI / 面板 / 实验入口统一调用本函数，把 stdout/stderr
切到 UTF-8（无法重配时退化为 ``errors="replace"``）。
"""

from __future__ import annotations

import sys

__all__ = ["configure_stdio"]


def configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:  # 被重定向到非文本流时跳过
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):  # pragma: no cover - 极端环境
            try:
                reconfigure(errors="replace")
            except (ValueError, OSError):
                pass
