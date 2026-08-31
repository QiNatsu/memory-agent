"""遗忘策略测试：陈旧记忆降级、废弃与安全项保护。"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import Settings  # noqa: E402
from app.embeddings import Embedder  # noqa: E402
from app.llm import LLMClient  # noqa: E402
from app.memory import MemoryStore  # noqa: E402

AGENT = "agent_forget"


@pytest.fixture()
def store(tmp_path):
    s = Settings.load()
    s.offline = True
    s.api_key = ""
    s.db_path = tmp_path / "forget.db"
    st = MemoryStore(s, Embedder(s), LLMClient(s))
    yield st
    st.close()


def _cand(content: str, **kw) -> dict:
    base = {"type": "preference", "scope": "cs_style", "content": content, "confidence": 0.8}
    base.update(kw)
    return base


def _ago(days: int) -> str:
    return (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")


def _row(store, mid: int) -> dict:
    return dict(store._execute("SELECT * FROM memories WHERE id=?", (mid,)).fetchone())


def test_old_zero_hit_memory_moves_to_pending(store):
    mid = store.add_candidates([_cand("称呼用'亲'，语气亲切")], AGENT)["inserted"][0]
    store._execute(
        "UPDATE memories SET created_at=?, status_changed_at=? WHERE id=?",
        (_ago(31), _ago(31), mid),
    )
    store._commit()

    result = store.run_forgetting_policy(days_unused=30)

    assert result["pending"] == 1
    assert _row(store, mid)["status"] == "pending"
    assert store.retrieve("你好", AGENT) == []


def test_pending_memory_is_deprecated_after_grace_period(store):
    mid = store.add_candidates([_cand("结尾加一句感谢")], AGENT)["inserted"][0]
    store._execute(
        "UPDATE memories SET status='pending', created_at=?, status_changed_at=? WHERE id=?",
        (_ago(40), _ago(8), mid),
    )
    store._commit()

    result = store.run_forgetting_policy(pending_grace_days=7)

    assert result["deprecated"] == 1
    assert _row(store, mid)["status"] == "deprecated"


def test_taboo_memory_is_never_auto_forgotten(store):
    mid = store.add_candidates(
        [_cand("禁用'请耐心等待'等敷衍话术", type="taboo", scope="cs_policy", confidence=0.5)],
        AGENT,
    )["inserted"][0]
    store._execute(
        "UPDATE memories SET created_at=?, status_changed_at=? WHERE id=?",
        (_ago(365), _ago(365), mid),
    )
    store._commit()

    result = store.run_forgetting_policy(days_unused=30)

    assert result["skipped_taboo"] == 1
    assert _row(store, mid)["status"] == "active"


def test_old_hit_memory_decays_once_instead_of_pending(store):
    mid = store.add_candidates([_cand("投诉类先道歉再给方案", confidence=0.9)], AGENT)["inserted"][0]
    store._execute(
        "UPDATE memories SET hit_count=2, created_at=?, last_used_at=?, status_changed_at=? WHERE id=?",
        (_ago(60), _ago(60), _ago(60), mid),
    )
    store._commit()

    first = store.run_forgetting_policy(days_unused=30)
    second = store.run_forgetting_policy(days_unused=30)
    row = _row(store, mid)

    assert first["decayed"] == 1
    assert second["decayed"] == 0
    assert row["status"] == "active"
    assert row["confidence"] == pytest.approx(0.85)


def test_empty_last_used_falls_back_to_created_at(store):
    mid = store.add_candidates([_cand("优惠活动以店铺公告为准")], AGENT)["inserted"][0]
    store._execute(
        "UPDATE memories SET created_at=?, last_used_at='', status_changed_at=? WHERE id=?",
        (_ago(31), _ago(31), mid),
    )
    store._commit()

    store.run_forgetting_policy(days_unused=30)

    assert _row(store, mid)["status"] == "pending"


def test_lifecycle_stats_and_status_list_include_pending(store):
    active = store.add_candidates([_cand("结尾加一句感谢")], AGENT)["inserted"][0]
    pending = store.add_candidates([_cand("称呼用亲")], AGENT)["inserted"][0]
    store._execute(
        "UPDATE memories SET status='pending', status_changed_at=? WHERE id=?",
        (_ago(1), pending),
    )
    store._commit()

    stats = store.lifecycle_stats(AGENT)
    pending_rows = store.list_by_status(AGENT, "pending")

    assert stats["active"] == 1
    assert stats["pending"] == 1
    assert stats["total"] == 2
    assert [r["id"] for r in pending_rows] == [pending]
    assert active not in [r["id"] for r in pending_rows]


def test_restore_pending_memory_returns_it_to_retrieval(store):
    mid = store.add_candidates([_cand("结尾加一句感谢")], AGENT)["inserted"][0]
    store._execute(
        "UPDATE memories SET status='pending', status_changed_at=? WHERE id=?",
        (_ago(1), mid),
    )
    store._commit()

    result = store.restore_memory(mid, actor_id="admin_01", note="仍然有效")

    assert result["restored"] is True
    assert result["previous_status"] == "pending"
    assert _row(store, mid)["status"] == "active"
    assert store.retrieve("感谢", AGENT, top_k=1)[0]["id"] == mid
    assert store.list_memory_versions(mid)[0]["snapshot_reason"] == "before_restore"


def test_manual_deprecate_pending_memory_keeps_snapshot(store):
    mid = store.add_candidates([_cand("过期活动：满99减10")], AGENT)["inserted"][0]
    store._execute(
        "UPDATE memories SET status='pending', status_changed_at=? WHERE id=?",
        (_ago(1), mid),
    )
    store._commit()

    result = store.deprecate_memory(mid, actor_id="admin_01", note="活动已结束")

    assert result["deprecated"] is True
    assert result["previous_status"] == "pending"
    assert _row(store, mid)["status"] == "deprecated"
    assert store.retrieve("优惠", AGENT, top_k=1) == []
    assert store.list_memory_versions(mid)[0]["snapshot_reason"] == "before_manual_deprecate"


def test_confidence_decay_keeps_version_snapshot(store):
    mid = store.add_candidates([_cand("投诉类先道歉再给方案", confidence=0.9)], AGENT)["inserted"][0]
    store._execute(
        "UPDATE memories SET hit_count=2, created_at=?, last_used_at=?, status_changed_at=? WHERE id=?",
        (_ago(60), _ago(60), _ago(60), mid),
    )
    store._commit()

    result = store.run_forgetting_policy(days_unused=30)
    history = store.list_memory_versions(mid)

    assert result["decayed"] == 1
    assert history[0]["snapshot_reason"] == "before_forgetting_decay"
    assert history[0]["confidence"] == pytest.approx(0.9)
