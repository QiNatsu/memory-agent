"""记忆版本历史与回滚：更新/废弃前留快照，回滚生成新版本。"""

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
    settings.db_path = tmp_path / "versions.db"
    st = MemoryStore(settings, Embedder(settings), LLMClient(settings))
    yield st
    st.close()


def _cand(content: str, **kw) -> dict:
    base = {
        "type": "rule",
        "scope": "cs_policy",
        "content": content,
        "confidence": 0.9,
        "shared": True,
        "example": "旧示例",
    }
    base.update(kw)
    return base


def _row(store, mid: int) -> dict:
    return dict(store._execute("SELECT * FROM memories WHERE id=?", (mid,)).fetchone())


def test_update_saves_previous_version_snapshot(store):
    first = "发货时效统一口径：'订单将在48小时内发出'"
    second = "发货时效统一口径：'订单将在24小时内发出'"
    mid = store.add_candidates([_cand(first)], AGENT)["inserted"][0]
    store.add_candidates([_cand(second, example="新示例")], AGENT)

    row = _row(store, mid)
    history = store.list_memory_versions(mid)

    assert row["version"] == 2
    assert row["content"] == second
    assert len(history) == 1
    assert history[0]["version"] == 1
    assert history[0]["content"] == first
    assert history[0]["snapshot_reason"] == "before_update"


def test_rollback_restores_old_content_as_new_version(store):
    first = "发货时效统一口径：'订单将在48小时内发出'"
    second = "发货时效统一口径：'订单将在24小时内发出'"
    mid = store.add_candidates([_cand(first)], AGENT)["inserted"][0]
    store.add_candidates([_cand(second)], AGENT)
    history_id = store.list_memory_versions(mid)[0]["id"]

    result = store.rollback_memory(mid, history_id, actor_id="admin_01", note="恢复旧口径")
    row = _row(store, mid)
    history = store.list_memory_versions(mid)

    assert result["rolled_back"] is True
    assert result["restored_from_version"] == 1
    assert result["new_version"] == 3
    assert row["version"] == 3
    assert row["content"] == first
    assert "rollback:1" in row["source_ticket"]
    assert any(h["snapshot_reason"] == "before_rollback" and h["version"] == 2 for h in history)


def test_rollback_refreshes_embedding(store):
    first = "发货时效统一口径：'订单将在48小时内发出'"
    second = "发货时效统一口径：'订单将在24小时内发出'"
    mid = store.add_candidates([_cand(first)], AGENT)["inserted"][0]
    original_vec = _row(store, mid)["embedding"]
    store.add_candidates([_cand(second)], AGENT)
    history_id = store.list_memory_versions(mid)[0]["id"]

    store.rollback_memory(mid, history_id)

    assert _row(store, mid)["embedding"] == original_vec


def test_delete_saves_snapshot_before_deprecating(store):
    mid = store.add_candidates([_cand("退货时限：签收后7天内无理由退货")], AGENT)["inserted"][0]

    store.delete(mid)

    row = _row(store, mid)
    history = store.list_memory_versions(mid)
    assert row["status"] == "deprecated"
    assert history[0]["snapshot_reason"] == "before_delete"
    assert history[0]["status"] == "active"


def test_exclusive_topic_deprecation_saves_snapshot(store):
    old = store.add_candidates([_cand("退货时限：签收后7天内无理由退货")], AGENT)["inserted"][0]
    store.add_candidates([_cand("退货时限以15天为准，逾期不予办理")], AGENT)

    assert _row(store, old)["status"] == "deprecated"
    history = store.list_memory_versions(old)
    assert history[0]["snapshot_reason"] == "before_exclusive_deprecate"


def test_rollback_missing_history_returns_reason(store):
    mid = store.add_candidates([_cand("发货时效统一口径：'订单将在48小时内发出'")], AGENT)["inserted"][0]

    result = store.rollback_memory(mid, 999)

    assert result == {"rolled_back": False, "reason": "version_not_found"}
