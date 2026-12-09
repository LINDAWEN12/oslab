"""配置加载：``config.yaml`` + 环境变量（环境变量优先）。"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

__all__ = ["Settings", "load_settings", "DEFAULT_CONFIG", "PROJECT_ROOT", "cfg"]

#: 仓库根目录：``config.yaml`` 中的相对路径（db、workspace、report）都以它为基准
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = PROJECT_ROOT / "config.yaml"

_ENV_PAT = re.compile(r"^\$\{([A-Z0-9_]+)\}$")


def _resolve(value: Any) -> Any:
    """展开 ``${ENV_VAR}`` 占位。"""
    if isinstance(value, str):
        m = _ENV_PAT.match(value.strip())
        if m:
            return os.environ.get(m.group(1), "")
        return value
    if isinstance(value, dict):
        return {k: _resolve(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_resolve(v) for v in value]
    return value


def _load_env_file(path: Path) -> None:
    """极简 ``.env`` 解析（不覆盖已存在的环境变量）。"""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key, val = key.strip(), val.strip().strip('"').strip("'")
        os.environ.setdefault(key, val)


@dataclass
class ModelSettings:
    base_url: str = ""
    api_key: str = ""
    model_name: str = "deepseek-chat"
    temperature: float = 0.2
    max_tokens: int | None = 4096


@dataclass
class RuntimeSettings:
    max_steps: int = 20
    timeout_sec: float = 300.0
    retry: int = 2
    backoff_base: float = 1.0


@dataclass
class SchedulerSettings:
    max_concurrency: int = 4
    cron: str = "0 8 * * *"


@dataclass
class SecuritySettings:
    workspace_allowlist: list[str] = field(default_factory=lambda: ["./workspace"])
    domain_allowlist: list[str] = field(default_factory=lambda: ["export.arxiv.org", "arxiv.org"])
    confirm_actions: list[str] = field(default_factory=lambda: ["send_email"])
    deny_actions: list[str] = field(default_factory=lambda: ["delete_data", "rm", "drop"])


@dataclass
class MemorySettings:
    #: 长期记忆后端：memory / fulltext（默认全文）/ vector（真 embedding）/ fts（SQLite FTS5）
    persistent_backend: str = "fulltext"
    #: fts 后端的独立库文件；relative 路径以 PROJECT_ROOT 为基准；留空则用内存库
    persistent_backend_path: str | None = None
    working_window: int = 8
    retrieve_top_k: int = 5
    context_token_budget: int = 6000


@dataclass
class StorageSettings:
    db_path: str = "./data/agentos.db"
    wal: bool = True


@dataclass
class AppSettings:
    arxiv_query: str = "cat:cs.CR"
    report_dir: str = "./workspace/reports"


@dataclass
class Settings:
    model: ModelSettings = field(default_factory=ModelSettings)
    runtime: RuntimeSettings = field(default_factory=RuntimeSettings)
    scheduler: SchedulerSettings = field(default_factory=SchedulerSettings)
    security: SecuritySettings = field(default_factory=SecuritySettings)
    memory: MemorySettings = field(default_factory=MemorySettings)
    storage: StorageSettings = field(default_factory=StorageSettings)
    app: AppSettings = field(default_factory=AppSettings)


def load_settings(path: str | Path | None = None, env_file: str | Path | None = None) -> Settings:
    """读取配置；``.env`` 先加载，环境变量优先级高于 yaml。"""
    if env_file is None:
        env_file = DEFAULT_CONFIG.parent / ".env"
    _load_env_file(Path(env_file))

    p = Path(path) if path else DEFAULT_CONFIG
    raw: dict[str, Any] = {}
    if p.exists():
        raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    raw = _resolve(raw)

    model = ModelSettings(**{**raw.get("model", {})})
    # 环境变量覆盖
    model.base_url = os.environ.get("LLM_BASE_URL", model.base_url)
    model.api_key = os.environ.get("LLM_API_KEY", model.api_key)
    model.model_name = os.environ.get("LLM_MODEL_NAME", model.model_name)

    storage = StorageSettings(**raw.get("storage", {}))
    storage.db_path = os.environ.get("AGENTOS_DB_PATH", storage.db_path)
    wal_override = os.environ.get("AGENTOS_STORAGE_WAL")
    if wal_override is not None:
        storage.wal = wal_override.strip().lower() in {"1", "true", "yes", "on"}

    memory = MemorySettings(**raw.get("memory", {}))
    if memory.persistent_backend_path:
        backend_path = Path(memory.persistent_backend_path).expanduser()
        if not backend_path.is_absolute():
            backend_path = PROJECT_ROOT / backend_path
        memory.persistent_backend_path = str(backend_path)

    return Settings(
        model=model,
        runtime=RuntimeSettings(**raw.get("runtime", {})),
        scheduler=SchedulerSettings(**raw.get("scheduler", {})),
        security=SecuritySettings(**raw.get("security", {})),
        memory=memory,
        storage=storage,
        app=AppSettings(**raw.get("app", {})),
    )


def cfg() -> Settings:
    """便捷入口：每次按当前环境重新加载。"""
    return load_settings()
