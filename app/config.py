"""配置加载：从项目根目录 .env 读取设置（不打印密钥）。"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def _as_bool(value: str | None, default: bool = False) -> bool:
    if value is None or str(value).strip() == "":
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _first(*names: str) -> str:
    for name in names:
        val = os.getenv(name, "").strip()
        if val:
            return val
    return ""


def _as_int(name: str, default: int, minimum: int = 1) -> int:
    """读取整数配置；.env 写错（空值/非数字/负数）时回退默认值并告警，不让程序崩在启动阶段。"""
    raw = os.getenv(name, "")
    if str(raw).strip() == "":
        return default
    try:
        value = int(str(raw).strip())
    except ValueError:
        log.warning("%s=%r 不是整数，回退默认值 %s", name, raw, default)
        return default
    if value < minimum:
        log.warning("%s=%s 小于下限 %s，回退默认值 %s", name, value, minimum, default)
        return default
    return value


@dataclass
class Settings:
    api_key: str = ""
    api_base_url: str = ""
    main_model: str = "qwen-plus"
    extract_model: str = "qwen-turbo"
    embedding_model: str = "text-embedding-v3-small"
    top_k: int = 4
    memory_token_budget: int = 400
    offline: bool = False
    data_dir: Path = ROOT / "data"
    db_path: Path = ROOT / "data" / "agent.db"

    @classmethod
    def load(cls) -> "Settings":
        return cls(
            api_key=_first("API_KEY", "DASHSCOPE_API_KEY", "OPENAI_API_KEY"),
            api_base_url=_first("API_BASE_URL", "DASHSCOPE_BASE_URL", "OPENAI_BASE_URL"),
            main_model=_first("MAIN_MODEL") or "qwen-plus",
            extract_model=_first("EXTRACT_MODEL") or "qwen-turbo",
            embedding_model=_first("EMBEDDING_MODEL") or "text-embedding-v3-small",
            top_k=_as_int("MEMORY_TOP_K", 4),
            memory_token_budget=_as_int("MEMORY_TOKEN_BUDGET", 400, minimum=50),
            offline=_as_bool(os.getenv("OFFLINE", ""), default=False),
        )
