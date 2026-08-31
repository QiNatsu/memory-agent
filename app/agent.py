"""Agent 主循环：理解咨询 → 工具上下文 → 记忆检索 → 拟稿 → 校验。"""

from __future__ import annotations

import time
from dataclasses import dataclass

from .config import Settings
from .embeddings import Embedder
from .llm import LLMClient, LLMError
from .memory import MemoryStore
from .session import SessionStore
from .tools import ToolRegistry, classify_intent
from .verify import check_applied, check_taboo

SYSTEM_BASE = """你是电商客服助手，为客服生成可直接采纳的回复草稿。
要求：
1. 简洁：通常 3-4 句以内，不啰嗦、不说空话；
2. 结构：称呼 → 道歉/安抚（如需）→ 关键信息 → 下一步行动或结束语；
3. 信息以【本次工单上下文】为准，不编造；信息不足时明确说明需要补充什么；
4. 遵循提示词中注入的个人风格与团队口径，冲突时团队口径优先；禁忌词区块中的说法绝不可出现；
5. 不要向顾客提及"记忆""偏好""系统"等内部概念。"""

POLICY_LABELS = {
    "shipping": "发货政策",
    "refund": "退款政策",
    "exchange": "换货政策",
    "after_sales": "售后政策",
}


@dataclass
class TicketResult:
    draft: str
    intent: str
    context: dict
    memories: list
    verify: dict
    token_estimate: int = 0
    latency_ms: int = 0
    token_source: str = "estimate"  # "api" = 网关真实 usage，"estimate" = 字符数估算
    llm_calls: int = 0              # 本次工单实际发出的模型请求数（拟稿+校验+重写）
    session_id: str = ""
    messages: list | None = None

    @property
    def applied_ids(self) -> list[int]:
        return list(self.verify.get("applied_ids") or [])


class CustomerServiceAgent:
    def __init__(
        self,
        settings: Settings,
        llm: LLMClient,
        embedder: Embedder,
        tools: ToolRegistry,
        memory: MemoryStore,
        sessions: SessionStore | None = None,
    ):
        self.settings = settings
        self.llm = llm
        self.embedder = embedder
        self.tools = tools
        self.memory = memory
        self.sessions = sessions

    def run_ticket(
        self,
        customer_msg: str,
        agent_id: str = "agent_01",
        order_id: str | None = None,
        conversation_history: list | None = None,
    ) -> TicketResult:
        start = time.time()
        self.llm.reset_usage()
        intent = classify_intent(customer_msg)
        ctx = self.tools.fetch_context(customer_msg, order_id, intent)
        product_id = ((ctx.get("product") or {}).get("product_id")) or ""
        memories = self.memory.retrieve(customer_msg, agent_id, intent=intent, product_id=product_id)
        prompt = self._build_prompt(customer_msg, ctx, memories, agent_id, conversation_history=conversation_history)
        draft = self._safe_chat(prompt)
        regenerated = False
        taboo_hits = check_taboo(draft, memories)
        if taboo_hits:
            draft = self._safe_chat(prompt, "上版草稿包含禁忌词：" + "、".join(taboo_hits) + "。请重写并规避。")
            regenerated = True
        report = check_applied(memories, draft, use_llm=True, llm=self.llm, intent=intent)
        missed = [m["content"] for m in report.get("missed", [])]
        if missed and not regenerated and memories:
            draft = self._safe_chat(prompt, "上版草稿未体现以下偏好/口径：" + "；".join(missed[:3]) + "。请重写并自然融入。")
            report = check_applied(memories, draft, use_llm=True, llm=self.llm, intent=intent)
        latency_ms = int((time.time() - start) * 1000)
        usage = self.llm.usage_snapshot()
        # 优先用 API 返回的真实 usage；离线或网关不返回时退回字符数估算
        token_estimate = usage["total_tokens"] or (len(prompt) + len(draft)) // 2
        return TicketResult(
            draft, intent, ctx, memories, report, token_estimate, latency_ms,
            token_source="api" if usage["total_tokens"] else "estimate",
            llm_calls=usage["calls"],
        )

    def run_message(
        self,
        customer_msg: str,
        agent_id: str = "agent_01",
        session_id: str | None = None,
        customer_id: str = "",
        order_id: str | None = None,
    ) -> TicketResult:
        """多轮入口：保存顾客消息、复用会话中的订单号，再生成并保存助手草稿。"""
        if self.sessions is None:
            result = self.run_ticket(customer_msg, agent_id=agent_id, order_id=order_id)
            result.messages = [{"role": "user", "content": customer_msg}, {"role": "assistant", "content": result.draft}]
            return result
        sid = self.sessions.ensure_session(agent_id, session_id=session_id, customer_id=customer_id)
        resolved_order_id = self.sessions.resolve_order_id(sid, customer_msg, explicit_order_id=order_id)
        self.sessions.append_message(sid, "user", customer_msg, order_id=resolved_order_id)
        history = self.sessions.list_messages(sid, limit=8)[:-1]
        effective_msg = self._message_for_intent(customer_msg, history)
        result = self.run_ticket(
            effective_msg,
            agent_id=agent_id,
            order_id=resolved_order_id,
            conversation_history=history,
        )
        result.session_id = sid
        self.sessions.append_message(sid, "assistant", result.draft, intent=result.intent, order_id=resolved_order_id)
        result.messages = self.sessions.list_messages(sid)
        return result

    @staticmethod
    def _message_for_intent(customer_msg: str, history: list[dict]) -> str:
        """当前轮只有订单号/补充信息时，用上一条顾客问题帮助判断意图。"""
        if classify_intent(customer_msg) != "general":
            return customer_msg
        previous_user = next((m.get("content", "") for m in reversed(history or []) if m.get("role") == "user"), "")
        if not previous_user or classify_intent(previous_user) == "general":
            return customer_msg
        return f"{previous_user}\n{customer_msg}"

    def on_feedback(
        self,
        customer_msg: str,
        draft: str,
        final_reply: str,
        agent_id: str = "agent_01",
        source_ticket: str = "",
        require_review: bool = False,
    ) -> dict:
        """客服编辑草稿后调用：提炼候选 → 存储 → 处理 supersedes，返回写入结果。"""
        if (draft or "").strip() == (final_reply or "").strip():
            empty = {"inserted": [], "updated": [], "forked": [], "pending": [], "skipped": []}
            return {"candidates": [], "written": empty, "supersedes": []}
        extracted = self.memory.extract_feedback(customer_msg, draft, final_reply, agent_id)
        candidates = extracted["candidates"]
        for c in candidates:
            c["source_ticket"] = source_ticket
        if require_review:
            reviewed = self.memory.submit_candidates_for_review(
                candidates,
                agent_id,
                source_ticket=source_ticket,
                supersedes=extracted["supersedes"],
            )
            written = {"inserted": [], "updated": [], "forked": [], **reviewed}
            return {"candidates": candidates, "written": written, "supersedes": extracted["supersedes"]}
        written = self.memory.add_candidates(candidates, agent_id)
        self.memory.deprecate_ids(extracted["supersedes"])
        return {"candidates": candidates, "written": written, "supersedes": extracted["supersedes"]}

    def on_rating(self, rating: int, agent_id: str = "agent_01", applied_ids: list | None = None,
                  learned_ids: list | None = None, intent: str = "", customer_msg: str = "",
                  draft: str = "", final_reply: str = "", note: str = "") -> dict:
        """顾客评分入口：评分决定记忆的强化程度并记录反馈。"""
        return self.memory.apply_rating(
            rating, agent_id, applied_ids=applied_ids, learned_ids=learned_ids,
            intent=intent, customer_msg=customer_msg, draft=draft, final_reply=final_reply, note=note,
        )

    def reject_memory_use(
        self,
        memory_id: int,
        agent_id: str = "agent_01",
        intent: str = "",
        customer_msg: str = "",
        reason: str = "",
    ) -> dict:
        """客服标记某条记忆本次不该用。"""
        return self.memory.reject_memory_use(
            memory_id,
            agent_id=agent_id,
            intent=intent,
            customer_msg=customer_msg,
            reason=reason,
        )

    def _safe_chat(self, prompt: str, note: str = "") -> str:
        content = prompt + (("\n\n注意：" + note) if note else "")
        try:
            return self.llm.chat([{"role": "system", "content": content}])
        except LLMError as exc:
            return f"（草稿生成失败：{exc}，请重试）"

    def adopt(self, result: TicketResult, agent_id: str = "agent_01") -> None:
        """一键采纳：正例信号，强化被应用的记忆。

        直接用校验层回传的 applied_ids。旧实现拿 content 去 applied 字符串列表里比对，
        在线模型不会逐字复述 content，导致 ids 恒空、强化从不生效。
        """
        self.memory.reinforce(result.applied_ids)

    def _build_prompt(
        self,
        customer_msg: str,
        ctx: dict,
        memories: list,
        agent_id: str,
        conversation_history: list | None = None,
    ) -> str:
        parts = [SYSTEM_BASE]
        mem_block = self.memory.build_memory_block(memories)
        if mem_block:
            parts.append(mem_block)
        if conversation_history:
            lines = []
            for m in conversation_history[-6:]:
                role = "顾客" if m.get("role") == "user" else "客服助手"
                lines.append(f"- {role}：{m.get('content', '')}")
            parts.append("【会话历史】（仅用于理解上下文，不要逐字复述）\n" + "\n".join(lines))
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
            refundable = "支持退货" if product.get("refundable") else "不支持退货"
            ctx_lines.append(
                f"- 商品：{product['name']}，颜色：{colors}，价格：{product['price']}元，"
                f"库存：{product.get('stock')}，{refundable}"
            )
        policy = ctx.get("policy") or {}
        for key, label in POLICY_LABELS.items():
            if policy.get(key):
                ctx_lines.append(f"- {label}：{policy[key]}")
        customer = ctx.get("customer")
        if customer:
            history = customer.get("history") or []
            ctx_lines.append(f"- 顾客：{customer.get('name', customer.get('customer_id', ''))}")
            for h in history[-3:]:
                ctx_lines.append(
                    f"- 历史咨询：{h.get('time', '')} 问「{h.get('question', '')}」，答「{h.get('answer', '')}」"
                )
        parts.append("【本次工单上下文】（临时，仅本次使用）\n" + ("\n".join(ctx_lines) if ctx_lines else "（无额外上下文）"))
        parts.append(f"顾客消息：{customer_msg}\n请生成回复草稿。")
        return "\n\n".join(parts)
