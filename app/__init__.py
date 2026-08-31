"""记忆回响：电商客服 Agent（轻量反馈记忆系统）。"""

import logging
import os

from .config import Settings
from .llm import LLMClient
from .embeddings import Embedder
from .tools import ToolRegistry
from .memory import MemoryStore
from .session import SessionStore
from .agent import CustomerServiceAgent

__version__ = "0.1.0"


def setup_logging(level: str | None = None) -> None:
    """配置日志输出。

    在线降级（LLM 校验失败、模型返回空、禁忌词提取不到短语）此前是静默的，
    出问题无从排查。用 LOG_LEVEL 控制，默认 WARNING 不干扰演示输出。
    """
    resolved = (level or os.getenv("LOG_LEVEL") or "WARNING").upper()
    root = logging.getLogger("app")
    if root.handlers:
        root.setLevel(resolved)
        return
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
    root.addHandler(handler)
    root.setLevel(resolved)
    root.propagate = False


setup_logging()


def build_agent(settings: "Settings | None" = None, offline: "bool | None" = None) -> "CustomerServiceAgent":
    """组装完整 Agent；offline=True 时使用内置规则，不发网络请求。"""
    if settings is None:
        settings = Settings.load()
    if offline is not None:
        settings.offline = offline
    llm = LLMClient(settings)
    embedder = Embedder(settings)
    tools = ToolRegistry(settings.data_dir)
    memory = MemoryStore(settings, embedder, llm)
    sessions = SessionStore(memory.conn)
    return CustomerServiceAgent(settings, llm, embedder, tools, memory, sessions)
