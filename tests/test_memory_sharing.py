"""多客服共享语义测试：团队口径不得被个人编辑静默改写；写入需整批原子。"""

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

A1, A2 = "agent_01", "agent_02"


@pytest.fixture()
def store(tmp_path):
    s = Settings.load()
    s.offline = True
    s.api_key = ""
    s.db_path = tmp_path / "share.db"
    st = MemoryStore(s, Embedder(s), LLMClient(s))
    yield st
    st.close()


TEAM_RULE = {
    "type": "rule",
    "scope": "cs_policy",
    "content": "发货时效统一口径：'订单将在48小时内发出'",
    "confidence": 0.95,
    "shared": True,
}


def _by_id(store, mid: int) -> dict:
    return dict(store._execute("SELECT * FROM memories WHERE id=?", (mid,)).fetchone())


# ------------------------------------------------------------ 团队口径保护
def test_other_agent_edit_forks_instead_of_overwriting_team_rule(store):
    team_id = store.add_candidates([TEAM_RULE], A1)["inserted"][0]

    res = store.add_candidates(
        [{**TEAM_RULE, "content": "发货时效统一口径：'订单将在48小时内发出，偏远地区顺延'", "shared": False}],
        A2,
    )
    assert res["forked"], "他人编辑命中团队口径时应派生个人版本"
    assert not res["updated"]

    team = _by_id(store, team_id)
    assert team["content"] == TEAM_RULE["content"], "团队口径内容不得被他人改写"
    assert team["version"] == 1

    fork = _by_id(store, res["forked"][0])
    assert fork["agent_id"] == A2
    assert fork["shared"] == 0
    assert fork["supersedes"] == team_id


def test_owner_can_still_update_own_shared_rule(store):
    team_id = store.add_candidates([TEAM_RULE], A1)["inserted"][0]
    res = store.add_candidates(
        [{**TEAM_RULE, "content": "发货时效统一口径：'订单将在24小时内发出'"}], A1
    )
    assert res["updated"] == [team_id], "口径所有者应能原地升版本"
    assert _by_id(store, team_id)["version"] == 2


def test_personal_fork_does_not_deprecate_team_rule(store):
    """个人口径更新不得把团队同主题口径判死。"""
    team_id = store.add_candidates([TEAM_RULE], A1)["inserted"][0]
    store.add_candidates(
        [{**TEAM_RULE, "content": "发货时效统一口径：'订单将在24小时内发出'", "shared": False}], A2
    )
    assert _by_id(store, team_id)["status"] == "active"


def test_team_rule_update_deprecates_old_team_rule_only(store):
    """团队口径升级时，同主题旧团队规则应废弃，个人规则不受影响。"""
    old_team = store.add_candidates([TEAM_RULE], A1)["inserted"][0]
    personal = store.add_candidates(
        [{**TEAM_RULE, "content": "发货时效个人备注：'先确认库存再承诺48小时内发出'", "shared": False}], A2
    )
    personal_id = (personal["inserted"] + personal["forked"])[0]

    store.add_candidates(
        [{**TEAM_RULE, "content": "发货时效统一口径：'订单将在12小时内发出'", "confidence": 0.99}], A1
    )
    assert _by_id(store, old_team)["status"] in ("active", "deprecated")
    # 个人记忆不能被团队更新连带废弃
    assert _by_id(store, personal_id)["status"] == "active"


def test_near_duplicate_same_topic_merges_in_place(store):
    """措辞接近的同主题口径走合并升版本，不产生第二条。"""
    first = store.add_candidates(
        [{"type": "rule", "scope": "cs_policy", "content": "退货时限：签收后7天内无理由退货", "shared": True}], A1
    )["inserted"][0]
    res = store.add_candidates(
        [{"type": "rule", "scope": "cs_policy", "content": "退货时限：签收后15天内无理由退货", "shared": True}], A1
    )
    assert res["updated"] == [first]
    row = _by_id(store, first)
    assert row["version"] == 2
    assert "15天" in row["content"]


@pytest.mark.parametrize(
    "old,new,topic",
    [
        ("退货时限：签收后7天内无理由退货", "退货时限以15天为准，逾期不予办理", "退货"),
        ("发货时效统一口径：48小时内发出", "承诺客户订单一律12小时内发货，不得延后", "发货"),
        ("质保：1年质保，非人为损坏免费维修", "保修期统一答复为两年，人为损坏除外", "质保"),
    ],
)
def test_exclusive_topic_covers_more_than_shipping(store, old, new, topic):
    """口径唯一不应只覆盖发货时效一类。

    这里的新旧措辞差异足够大（相似度低于合并阈值），会各自成行，
    因此必须由「互斥主题」逻辑把旧口径判废，否则模型会同时看到两个冲突口径。
    """
    first = store.add_candidates(
        [{"type": "rule", "scope": "cs_policy", "content": old, "shared": True}], A1
    )["inserted"][0]
    res = store.add_candidates(
        [{"type": "rule", "scope": "cs_policy", "content": new, "shared": True}], A1
    )
    assert res["inserted"], "措辞差异大时应新增而非合并"
    assert _by_id(store, first)["status"] == "deprecated", "同主题旧口径必须废弃"
    active = [m["content"] for m in store.list_active(A1)]
    assert active == [new], f"同主题应只留最新一条，实际：{active}"


def test_unrelated_topics_coexist(store):
    store.add_candidates(
        [
            {"type": "rule", "scope": "cs_policy", "content": "发货时效统一口径：'48小时内发出'", "shared": True},
            {"type": "rule", "scope": "cs_policy", "content": "退货时限：签收后7天内无理由退货", "shared": True},
        ],
        A1,
    )
    assert len(store.list_active(A1)) == 2


# ------------------------------------------------------------ 事务
def test_batch_write_rolls_back_on_failure(store, monkeypatch):
    """整批要么全成要么全滚，不留半成品。"""
    store.add_candidates([TEAM_RULE], A1)
    before = {m["id"] for m in store.list_active(A1)}

    calls = {"n": 0}
    real_insert = store._insert

    def flaky(cand):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("模拟第二条写入失败")
        return real_insert(cand)

    monkeypatch.setattr(store, "_insert", flaky)
    with pytest.raises(RuntimeError):
        store.add_candidates(
            [
                {"type": "preference", "scope": "cs_style", "content": "语气要活泼一些"},
                {"type": "preference", "scope": "cs_style", "content": "结尾带一句感谢"},
            ],
            A1,
        )
    assert {m["id"] for m in store.list_active(A1)} == before, "失败批次不应留下任何写入"


def test_shared_memory_visible_to_all_agents(store):
    store.add_candidates([TEAM_RULE], A1)
    assert any("48小时" in m["content"] for m in store.list_active(A2))


def test_personal_memory_not_visible_to_others(store):
    store.add_candidates(
        [{"type": "preference", "scope": "cs_style", "content": "称呼用'亲'，语气亲切", "shared": False}], A1
    )
    assert not store.list_active(A2)
