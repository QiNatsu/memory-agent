"""配置加载：从项目根目录 .env 读取设置（不打印密钥）。"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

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
            top_k=int(os.getenv("MEMORY_TOP_K", "4")),
            memory_token_budget=int(os.getenv("MEMORY_TOKEN_BUDGET", "400")),
            offline=_as_bool(os.getenv("OFFLINE", ""), default=False),
        )
