"""记忆回响：电商客服 Agent（轻量反馈记忆系统）。"""

from .config import Settings
from .llm import LLMClient
from .embeddings import Embedder
from .tools import ToolRegistry
from .memory import MemoryStore
from .agent import CustomerServiceAgent

__version__ = "0.1.0"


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
    return CustomerServiceAgent(settings, llm, embedder, tools, memory)
