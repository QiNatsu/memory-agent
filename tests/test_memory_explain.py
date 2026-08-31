"""记忆召回解释：每条被检索记忆都要说明为什么被选中。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import Settings  # noqa: E402
from app.embeddings import Embedder  # noqa: E402
from app.llm import LLMClient  # noqa: E402
from app.memory import MemoryStore  # noqa: E402

AGENT = "agent_01"


@pytest.fixture()
def store(tmp_path):
    settings = Settings.load()
    settings.offline = True
    settings.api_key = ""
    settings.db_path = tmp_path / "explain.db"
    st = MemoryStore(settings, Embedder(settings), LLMClient(settings))
    yield st
    st.close()


def _cand(content: str, **kw) -> dict:
    base = {
        "type": "rule",
        "scope": "cs_policy",
        "content": content,
        "confidence": 0.95,
        "shared": True,
        "example": "",
    }
    base.update(kw)
    return base


def test_retrieve_returns_reason_and_score_parts(store):
    mid = store.add_candidates([_cand("物流催单统一口径：订单将在48小时内发出")], AGENT)["inserted"][0]

    result = store.retrieve("我的快递什么时候到", AGENT, intent="logistics", top_k=1)[0]

    assert result["id"] == mid
    assert "意图/范围匹配" in result["_reason"]
    assert "高置信度" in result["_reason"]
    assert "团队共享" in result["_reason"]
    assert set(result["_score_parts"]) == {
        "semantic",
        "scope",
        "keyword",
        "confidence",
        "usage",
        "refusal_penalty",
    }
    assert result["_score_parts"]["scope"] > 0
    assert result["_score_parts"]["confidence"] > 0


def test_refusal_reason_explains_penalty(store):
    mid = store.add_candidates([_cand("退货统一口径：签收后7天内可申请退货")], AGENT)["inserted"][0]

    store.reject_memory_use(mid, AGENT, intent="refund", customer_msg="我要退货", reason="不适合")
    result = store.retrieve("我要退货", AGENT, intent="refund", top_k=1)[0]

    assert result["_refusal_count"] == 1
    assert "已拒用 1 次" in result["_reason"]
    assert result["_score_parts"]["refusal_penalty"] > 0


def test_taboo_reason_marks_forced_injection(store):
    store.add_candidates([
        _cand("不要承诺一定当天送达", type="taboo", confidence=0.9)
    ], AGENT)

    result = store.retrieve("今天一定能到吗", AGENT, intent="logistics", top_k=1)[0]

    assert result["type"] == "taboo"
    assert "安全禁忌词强制注入" in result["_reason"]
