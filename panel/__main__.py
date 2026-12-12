"""Standalone panel command: ``python -m panel``."""

from __future__ import annotations

import asyncio
import os

from agentos.config import PROJECT_ROOT, load_settings
from agentos.console import configure_stdio
from agentos.events import EventBus
from agentos.store import StateStore
from panel.console import ConsolePanel


async def _main() -> None:
    configure_stdio()
    # 与 CLI 一致：相对路径以仓库根为基准
    os.chdir(PROJECT_ROOT)
    settings = load_settings()
    store = StateStore(settings.storage.db_path, wal=settings.storage.wal, events=EventBus())
    try:
        print(await ConsolePanel(store).render())
    finally:
        store.close()


if __name__ == "__main__":
    asyncio.run(_main())
