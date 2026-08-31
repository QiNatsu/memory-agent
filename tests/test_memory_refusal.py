"""记忆拒用反馈：标记“不该用”后记录原因并降低同意图召回优先级。"""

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

A1, A2 = "agent_01", "agent_02"


@pytest.fixture()
def store(tmp_path):
    settings = Settings.load()
    settings.offline = True
    settings.api_key = ""
    settings.db_path = tmp_path / "refusal.db"
    st = MemoryStore(settings, Embedder(settings), LLMClient(settings))
    yield st
    st.close()


@pytest.fixture()
def agent(tmp_path):
    settings = Settings.load()
    settings.offline = True
    settings.api_key = ""
    settings.db_path = tmp_path / "agent-refusal.db"
    a = build_agent(settings)
    yield a
    a.memory.close()


def _cand(content: str, **kw) -> dict:
    base = {"type": "rule", "scope": "cs_policy", "content": content, "confidence": 0.95}
    base.update(kw)
    return base


def _by_id(store, mid: int) -> dict:
    return dict(store._execute("SELECT * FROM memories WHERE id=?", (mid,)).fetchone())


def test_reject_memory_use_logs_reason_and_lowers_owned_confidence(store):
    mid = store.add_candidates([_cand("发货时效统一口径：'48小时内发出'")], A1)["inserted"][0]

    result = store.reject_memory_use(mid, A1, intent="logistics", customer_msg="快递到哪了", reason="不适合催单")

    assert result["rejected"] is True
    assert result["refusal_count"] == 1
    assert result["confidence_delta"] < 0
    assert _by_id(store, mid)["confidence"] < 0.95
    stats = store.refusal_stats(A1)
    assert stats["total"] == 1
    assert stats["by_intent"] == {"logistics": 1}


def test_refusal_penalizes_same_intent_retrieval_score(store):
    mid = store.add_candidates([_cand("发货时效统一口径：'48小时内发出'")], A1)["inserted"][0]
    before = store.retrieve("我的快递什么时候到", A1, intent="logistics", top_k=1)[0]

    for _ in range(3):
        store.reject_memory_use(mid, A1, intent="logistics", customer_msg="我的快递什么时候到", reason="承诺太绝对")

    after = store.retrieve("我的快递什么时候到", A1, intent="logistics", top_k=1)[0]
    assert after["id"] == mid
    assert after["_refusal_count"] == 3
    assert after["_score"] < before["_score"] - 0.2


def test_refusal_penalty_is_intent_specific(store):
    mid = store.add_candidates([_cand("发货时效统一口径：'48小时内发出'")], A1)["inserted"][0]
    store.reject_memory_use(mid, A1, intent="refund", customer_msg="我要退货", reason="不是退款口径")

    logistics = store.retrieve("我的快递什么时候到", A1, intent="logistics", top_k=1)[0]
    refund = store.retrieve("我要退货", A1, intent="refund", top_k=1)[0]

    assert logistics["_refusal_count"] == 0
    assert refund["_refusal_count"] == 1


def test_one_agent_refusal_does_not_globally_lower_other_owned_shared_memory(store):
    mid = store.add_candidates([_cand("退货时限：签收后7天内无理由退货", shared=True)], A1)["inserted"][0]

    result = store.reject_memory_use(mid, A2, intent="refund", customer_msg="我要退货", reason="不适合这个客户")

    assert result["rejected"] is True
    assert result["confidence_delta"] == 0.0
    assert _by_id(store, mid)["confidence"] == 0.95
    assert store.retrieve("我要退货", A2, intent="refund", top_k=1)[0]["_refusal_count"] == 1
    assert store.retrieve("我要退货", A1, intent="refund", top_k=1)[0]["_refusal_count"] == 0


def test_agent_exposes_reject_memory_use(agent):
    mid = agent.memory.add_candidates([_cand("投诉类流程：先道歉再给方案")], A1)["inserted"][0]
    result = agent.reject_memory_use(mid, agent_id=A1, intent="complaint", customer_msg="我要投诉", reason="过度套模板")

    assert result["rejected"] is True
    assert agent.memory.refusal_count(mid, A1, intent="complaint") == 1
