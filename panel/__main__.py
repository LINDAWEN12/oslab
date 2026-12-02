"""Standalone panel command: ``python -m panel``."""

from __future__ import annotations

import asyncio

from agentos.config import load_settings
from agentos.events import EventBus
from agentos.store import StateStore
from panel.console import ConsolePanel


async def _main() -> None:
    settings = load_settings()
    store = StateStore(settings.storage.db_path, wal=settings.storage.wal, events=EventBus())
    try:
        print(await ConsolePanel(store).render())
    finally:
        store.close()


if __name__ == "__main__":
    asyncio.run(_main())
