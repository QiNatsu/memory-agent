"""候选记忆审核：客服提交候选，管理员审核后才进入正式记忆库。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import build_agent  # noqa: E402
from app.config import Settings  # noqa: E402
from app.embeddings import Embedder  # noqa: E402
from app.llm import LLMClient  # noqa: E402
from app.memory import MemoryStore  # noqa: E402

AGENT = "agent_01"
MSG = "我的快递什么时候到？订单号 ORD-20260801"
DRAFT = "订单状态：已发货。目前物流运输中，请您留意物流更新。请耐心等待。"
FINAL = "亲，不好意思让您久等了～您的订单将在48小时内发出，请留意物流更新哦。"


@pytest.fixture()
def store(tmp_path):
    settings = Settings.load()
    settings.offline = True
    settings.api_key = ""
    settings.db_path = tmp_path / "review.db"
    st = MemoryStore(settings, Embedder(settings), LLMClient(settings))
    yield st
    st.close()


@pytest.fixture()
def agent(tmp_path):
    settings = Settings.load()
    settings.offline = True
    settings.api_key = ""
    settings.db_path = tmp_path / "agent-review.db"
    a = build_agent(settings)
    yield a
    a.memory.close()


def _candidate(content: str = "称呼用'亲'，语气亲切") -> dict:
    return {
        "type": "preference",
        "scope": "cs_style",
        "content": content,
        "confidence": 0.8,
        "example": "修正前：您好；修正后：亲",
    }


def test_submit_candidate_does_not_enter_active_memory(store):
    result = store.submit_candidates_for_review([_candidate()], AGENT, source_ticket="t1")

    assert result["pending"]
    assert store.list_active(AGENT) == []
    pending = store.list_candidates("pending")
    assert len(pending) == 1
    assert pending[0]["source_ticket"] == "t1"


def test_approve_candidate_writes_active_memory(store):
    cid = store.submit_candidates_for_review([_candidate()], AGENT)["pending"][0]
    result = store.approve_candidate(cid, reviewer_id="admin_01", note="ok")

    assert result["approved"] is True
    active = store.list_active(AGENT)
    assert len(active) == 1
    assert active[0]["content"] == "称呼用'亲'，语气亲切"
    approved = store.list_candidates("approved")
    assert approved[0]["reviewer_id"] == "admin_01"
    assert approved[0]["memory_ids"]


def test_reject_candidate_does_not_write_memory(store):
    cid = store.submit_candidates_for_review([_candidate("结尾加一句感谢")], AGENT)["pending"][0]
    result = store.reject_candidate(cid, reviewer_id="admin_01", note="太宽泛")

    assert result["rejected"] is True
    assert store.list_active(AGENT) == []
    assert store.list_candidates("pending") == []
    rejected = store.list_candidates("rejected")
    assert rejected[0]["review_note"] == "太宽泛"


def test_approved_candidate_cannot_be_processed_twice(store):
    cid = store.submit_candidates_for_review([_candidate()], AGENT)["pending"][0]
    assert store.approve_candidate(cid)["approved"]

    again = store.approve_candidate(cid)
    rejected = store.reject_candidate(cid)

    assert again["approved"] is False
    assert again["reason"] == "not_pending"
    assert rejected["rejected"] is False
    assert rejected["reason"] == "not_pending"
    assert len(store.list_active(AGENT)) == 1


def test_agent_feedback_can_require_review(agent):
    fb = agent.on_feedback(MSG, DRAFT, FINAL, agent_id=AGENT, source_ticket="workbench", require_review=True)

    assert fb["written"]["pending"]
    assert fb["written"]["inserted"] == []
    assert agent.memory.list_active(AGENT) == []
    assert agent.memory.list_candidates("pending")


def test_agent_feedback_default_keeps_demo_direct_write(agent):
    fb = agent.on_feedback(MSG, DRAFT, FINAL, agent_id=AGENT, source_ticket="demo")

    assert fb["written"]["inserted"]
    assert agent.memory.list_active(AGENT)
    assert agent.memory.list_candidates("pending") == []
