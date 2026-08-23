"""闭环回归：教学 → 沉淀 → 复用 → 评分 → 影响后续检索。

这些用例覆盖 demo/teach_cases 只打印不断言的行为，
并把「在线模式下强化链路不能恒空」钉死。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import build_agent  # noqa: E402
from app.config import Settings  # noqa: E402

AGENT = "agent_01"
MSG1 = "我的快递什么时候到？都等三天了！订单号 ORD-20260801"
MSG2 = "我的包裹到哪了？订单号 ORD-20260802"
TEACH = "亲，不好意思让您久等了～您的订单将在48小时内发出，目前物流正在转运中，请您留意物流更新哦。"


@pytest.fixture()
def agent(tmp_path):
    s = Settings.load()
    s.offline = True
    s.api_key = ""
    s.db_path = tmp_path / "loop.db"
    a = build_agent(s)
    yield a
    a.memory.close()


def test_cold_start_has_no_memory(agent):
    r = agent.run_ticket(MSG1, agent_id=AGENT)
    assert r.memories == []
    assert r.draft


def test_teach_then_reuse(agent):
    """核心卖点：改一次，下次自动沿用。"""
    r1 = agent.run_ticket(MSG1, agent_id=AGENT)
    fb = agent.on_feedback(MSG1, r1.draft, TEACH, agent_id=AGENT, source_ticket="t1")
    assert fb["written"]["inserted"], "教学后必须沉淀记忆"

    r2 = agent.run_ticket(MSG2, agent_id=AGENT)
    assert r2.memories, "第二轮必须检索到记忆"
    assert "亲" in r2.draft
    assert "48小时内" in r2.draft
    assert "请耐心等待" not in r2.draft, "禁忌词必须被拦下"


def test_verify_report_exposes_ids(agent):
    """强化链路依赖 id：不能只有 content 字符串。"""
    r1 = agent.run_ticket(MSG1, agent_id=AGENT)
    agent.on_feedback(MSG1, r1.draft, TEACH, agent_id=AGENT)
    r2 = agent.run_ticket(MSG2, agent_id=AGENT)

    assert "applied_ids" in r2.verify
    assert r2.applied_ids, "应用的记忆必须能回填 id，否则采纳无法强化"
    known = {m["id"] for m in r2.memories}
    assert set(r2.applied_ids) <= known


def test_adopt_reinforces_applied_memories(agent):
    r1 = agent.run_ticket(MSG1, agent_id=AGENT)
    agent.on_feedback(MSG1, r1.draft, TEACH, agent_id=AGENT)
    r2 = agent.run_ticket(MSG2, agent_id=AGENT)
    target = r2.applied_ids[0]

    before = {m["id"]: m for m in agent.memory.list_active(AGENT)}[target]
    agent.adopt(r2, agent_id=AGENT)
    after = {m["id"]: m for m in agent.memory.list_active(AGENT)}[target]

    assert after["hit_count"] == before["hit_count"] + 1
    assert after["confidence"] >= before["confidence"]


def test_low_rating_eventually_drops_memory_from_injection(agent):
    """差评必须真正改变行为，而不只是改数据库数字。"""
    r1 = agent.run_ticket(MSG1, agent_id=AGENT)
    agent.on_feedback(MSG1, r1.draft, TEACH, agent_id=AGENT)
    r2 = agent.run_ticket(MSG2, agent_id=AGENT)
    applied = r2.applied_ids
    assert applied

    for _ in range(12):
        agent.on_rating(1, agent_id=AGENT, applied_ids=applied, learned_ids=[], intent=r2.intent)

    r3 = agent.run_ticket(MSG2, agent_id=AGENT)
    still = {m["id"] for m in r3.memories if m["type"] != "taboo"}
    assert not (set(applied) & still), "持续差评的记忆应退出注入"


def test_high_rating_keeps_memory(agent):
    r1 = agent.run_ticket(MSG1, agent_id=AGENT)
    agent.on_feedback(MSG1, r1.draft, TEACH, agent_id=AGENT)
    r2 = agent.run_ticket(MSG2, agent_id=AGENT)
    applied = r2.applied_ids

    for _ in range(3):
        agent.on_rating(5, agent_id=AGENT, applied_ids=applied, learned_ids=[], intent=r2.intent)

    r3 = agent.run_ticket(MSG2, agent_id=AGENT)
    assert set(applied) & {m["id"] for m in r3.memories}


def test_policy_update_supersedes_old_quote(agent):
    """口径进化：48 小时升级为 24 小时后，旧口径不得再出现。"""
    r1 = agent.run_ticket(MSG1, agent_id=AGENT)
    agent.on_feedback(MSG1, r1.draft, TEACH, agent_id=AGENT)

    agent.memory.add_candidates(
        [{"type": "rule", "scope": "cs_policy", "content": "发货时效统一口径：'订单将在24小时内发出'",
          "confidence": 0.98, "shared": True}],
        AGENT,
    )
    r = agent.run_ticket("啥时候发货？订单号 ORD-20260803", agent_id=AGENT)
    assert "24小时内" in r.draft
    assert "48小时内" not in r.draft

    shipping = [
        m for m in agent.memory.list_active(AGENT)
        if m["type"] == "rule" and "小时内" in m["content"]
    ]
    assert len(shipping) == 1, f"发货时效口径必须唯一，实际 {shipping}"


def test_feedback_is_logged_with_rating(agent):
    r1 = agent.run_ticket(MSG1, agent_id=AGENT)
    agent.on_feedback(MSG1, r1.draft, TEACH, agent_id=AGENT)
    r2 = agent.run_ticket(MSG2, agent_id=AGENT)
    agent.on_rating(4, agent_id=AGENT, applied_ids=r2.applied_ids, learned_ids=[],
                    intent=r2.intent, customer_msg=MSG2, draft=r2.draft, final_reply=r2.draft)

    stats = agent.memory.feedback_stats(AGENT)
    assert stats["total"] == 1
    assert stats["avg_rating"] == 4.0


def test_no_edit_extracts_nothing(agent):
    """未修改草稿不应凭空沉淀记忆。"""
    r1 = agent.run_ticket(MSG1, agent_id=AGENT)
    fb = agent.on_feedback(MSG1, r1.draft, r1.draft, agent_id=AGENT)
    assert not fb["written"]["inserted"]


def test_token_and_latency_recorded(agent):
    r = agent.run_ticket(MSG1, agent_id=AGENT)
    assert r.token_estimate > 0
    assert r.latency_ms >= 0
    assert r.token_source == "estimate"  # 离线无网关 usage
