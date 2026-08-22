"""Agent 主循环：理解咨询 → 工具上下文 → 记忆检索 → 拟稿 → 校验。"""

from __future__ import annotations

import time
from dataclasses import dataclass

from .config import Settings
from .embeddings import Embedder
from .llm import LLMClient, LLMError
from .memory import MemoryStore
from .tools import ToolRegistry, classify_intent
from .verify import check_applied, check_taboo

SYSTEM_BASE = """你是电商客服助手，根据工具查询结果与客服偏好，生成可直接采纳的回复草稿。
要求：礼貌、清晰、口语化、不编造信息；信息不足时明确说明需要补充什么。"""


@dataclass
class TicketResult:
    draft: str
    intent: str
    context: dict
    memories: list
    verify: dict
    token_estimate: int = 0
    latency_ms: int = 0


class CustomerServiceAgent:
    def __init__(self, settings: Settings, llm: LLMClient, embedder: Embedder, tools: ToolRegistry, memory: MemoryStore):
        self.settings = settings
        self.llm = llm
        self.embedder = embedder
        self.tools = tools
        self.memory = memory

    def run_ticket(self, customer_msg: str, agent_id: str = "agent_01", order_id: str | None = None) -> TicketResult:
        start = time.time()
        intent = classify_intent(customer_msg)
        ctx = self.tools.fetch_context(customer_msg, order_id, intent)
        memories = self.memory.retrieve(customer_msg, agent_id, intent=intent)
        prompt = self._build_prompt(customer_msg, ctx, memories, agent_id)
        try:
            draft = self.llm.chat([{"role": "system", "content": prompt}])
        except LLMError as exc:
            draft = f"（草稿生成失败：{exc}，请重试）"
        taboo_hits = check_taboo(draft, memories)
        if taboo_hits:
            retry = prompt + "\n\n注意：上版草稿包含禁忌词：" + "、".join(taboo_hits) + "。请重写并规避。"
            try:
                draft = self.llm.chat([{"role": "system", "content": retry}])
            except LLMError as exc:
                draft = f"（草稿生成失败：{exc}，请重试）"
        report = check_applied(memories, draft, use_llm=True, llm=self.llm, intent=intent)
        latency_ms = int((time.time() - start) * 1000)
        token_estimate = (len(prompt) + len(draft)) // 2
        return TicketResult(draft, intent, ctx, memories, report, token_estimate, latency_ms)

    def on_feedback(self, customer_msg: str, draft: str, final_reply: str, agent_id: str = "agent_01", source_ticket: str = "") -> dict:
        """客服编辑草稿后调用：提炼候选 → 存储，返回写入结果与候选。"""
        candidates = self.memory.extract_feedback(customer_msg, draft, final_reply, agent_id)
        for c in candidates:
            c["source_ticket"] = source_ticket
        result = self.memory.add_candidates(candidates, agent_id)
        return {"candidates": candidates, "written": result}

    def adopt(self, result: TicketResult, agent_id: str = "agent_01") -> None:
        """一键采纳：正例信号，强化被应用的记忆。"""
        ids = []
        for m in result.memories:
            if m.get("content") in result.verify.get("applied", []):
                ids.append(m["id"])
        self.memory.reinforce(ids)

    def _build_prompt(self, customer_msg: str, ctx: dict, memories: list, agent_id: str) -> str:
        parts = [SYSTEM_BASE]
        mem_block = self.memory.build_memory_block(memories)
        if mem_block:
            parts.append(mem_block)
        ctx_lines: list[str] = []
        order = ctx.get("order")
        if order:
            ctx_lines.append(f"- 订单：{order['order_id']}，状态：{order['status']}，金额：{order['amount']}元")
        logistics = ctx.get("logistics")
        if logistics:
            nodes = "；".join(f"{n.get('node')}（{n.get('time')}）" for n in logistics)
            ctx_lines.append(f"- 物流轨迹：{nodes}")
        product = ctx.get("product")
        if product:
            colors = "、".join(product.get("colors", []))
            ctx_lines.append(f"- 商品：{product['name']}，颜色：{colors}，价格：{product['price']}元，库存：{product.get('stock')}")
        policy = ctx.get("policy") or {}
        if policy.get("shipping"):
            ctx_lines.append(f"- 发货政策：{policy['shipping']}")
        parts.append("【本次工单上下文】（临时，仅本次使用）\n" + ("\n".join(ctx_lines) if ctx_lines else "（无额外上下文）"))
        parts.append(f"顾客消息：{customer_msg}\n请生成回复草稿。")
        return "\n\n".join(parts)
