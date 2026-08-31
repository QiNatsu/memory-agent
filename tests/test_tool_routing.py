"""工具上下文路由：按意图注入订单、政策、顾客历史。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import build_agent  # noqa: E402
from app.config import Settings  # noqa: E402
from app.tools import ToolRegistry, classify_intent, policy_types_for_intent  # noqa: E402


@pytest.fixture()
def agent(tmp_path):
    settings = Settings.load()
    settings.offline = True
    settings.api_key = ""
    settings.db_path = tmp_path / "agent.db"
    settings.data_dir = tmp_path / "data"
    a = build_agent(settings)
    yield a
    a.memory.close()


@pytest.fixture()
def tools(tmp_path):
    return ToolRegistry(tmp_path / "data")


def test_policy_route_is_intent_sensitive():
    assert classify_intent("我要退货，订单号 ORD-20260803") == "refund"
    assert classify_intent("P001 还有什么颜色？价格多少？") == "product"
    assert policy_types_for_intent("logistics") == ("shipping",)
    assert policy_types_for_intent("refund") == ("refund", "exchange")
    assert policy_types_for_intent("complaint") == ("after_sales", "refund", "exchange")
    assert policy_types_for_intent("price") == ()


def test_logistics_context_uses_shipping_only(tools):
    ctx = tools.fetch_context("我的快递到哪了？订单号 ORD-20260801", intent="logistics")

    assert ctx["order"]["order_id"] == "ORD-20260801"
    assert ctx["logistics"]
    assert ctx["product"]["product_id"] == "P001"
    assert ctx["policy"] == {"shipping": "默认48小时内发出，偏远地区顺延"}
    assert "check_policy:shipping" in ctx["tool_calls"]
    assert "check_policy:refund" not in ctx["tool_calls"]
    assert ctx["customer"] is None


def test_refund_context_uses_refund_policy_and_customer_history(tools):
    ctx = tools.fetch_context("这个杯子可以退货吗？订单号 ORD-20260803", intent="refund")

    assert ctx["order"]["order_id"] == "ORD-20260803"
    assert ctx["product"]["product_id"] == "P003"
    assert set(ctx["policy"]) == {"refund", "exchange"}
    assert ctx["customer"]["customer_id"] == "C003"
    assert ctx["customer"]["history"]
    assert ctx["logistics"] is None


def test_complaint_context_uses_after_sales_and_customer_history(tools):
    ctx = tools.fetch_context("太慢了我要投诉！订单号 ORD-20260801", intent="complaint")

    assert ctx["order"]["order_id"] == "ORD-20260801"
    assert set(ctx["policy"]) == {"after_sales", "refund", "exchange"}
    assert ctx["customer"]["customer_id"] == "C001"
    assert ctx["logistics"]


def test_refund_prompt_includes_relevant_context_without_shipping(agent):
    ctx = agent.tools.fetch_context("这个杯子可以退货吗？订单号 ORD-20260803", intent="refund")
    prompt = agent._build_prompt("这个杯子可以退货吗？订单号 ORD-20260803", ctx, [], "agent_t")

    assert "退款政策：签收后7天内支持七天无理由退货" in prompt
    assert "换货政策：商品质量问题支持15天内换货" in prompt
    assert "历史咨询：2026-08-17" in prompt
    assert "发货政策：" not in prompt


def test_offline_refund_reply_uses_refund_policy(agent):
    result = agent.run_ticket("这个杯子可以退货吗？订单号 ORD-20260803", agent_id="agent_t")

    assert result.intent == "refund"
    assert "7天" in result.draft
    assert "订单页提交申请" in result.draft


def test_offline_complaint_reply_uses_after_sales_policy(agent):
    result = agent.run_ticket("质量太差了我要投诉！订单号 ORD-20260801", agent_id="agent_t")

    assert result.intent == "complaint"
    assert "售后口径" in result.draft
    assert "1年质保" in result.draft


def test_offline_product_reply_keeps_product_context_when_price_is_mentioned(agent):
    result = agent.run_ticket("P001 还有什么颜色？价格多少？", agent_id="agent_t")

    assert result.intent == "product"
    assert "白色" in result.draft
    assert "蓝色" in result.draft
    assert "199" in result.draft


def test_offline_reply_reads_status_from_current_context_not_history(agent):
    history = [
        {
            "role": "assistant",
            "content": "订单状态：已发货。目前物流运输中。目前物流运输中。目前物流运输中，请您留意物流更新。",
        }
    ]

    result = agent.run_ticket(
        "现在到哪了？",
        agent_id="agent_t",
        order_id="ORD-20260801",
        conversation_history=history,
    )

    assert result.draft.count("目前物流运输中") == 1
