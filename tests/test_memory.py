"""记忆层测试：置信度参与检索、版本升级同步向量、scope 意图打分。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import Settings  # noqa: E402
from app.embeddings import Embedder  # noqa: E402
from app.llm import LLMClient  # noqa: E402
from app.memory import MemoryStore, normalize_candidate  # noqa: E402

AGENT = "agent_t"


@pytest.fixture()
def store(tmp_path):
    s = Settings.load()
    s.offline = True
    s.api_key = ""
    s.db_path = tmp_path / "t.db"
    st = MemoryStore(s, Embedder(s), LLMClient(s))
    yield st
    st.close()


def _cand(content: str, **kw) -> dict:
    base = {"type": "preference", "scope": "cs_style", "content": content, "confidence": 0.8}
    base.update(kw)
    return base


# ---------------------------------------------------------------- 置信度参与检索
def test_low_confidence_memory_is_filtered_out(store):
    store.add_candidates([_cand("称呼用'亲'，语气亲切")], AGENT)
    mid = store.list_active(AGENT)[0]["id"]
    assert store.retrieve("快递到哪了", AGENT, intent="logistics")

    # 降到下限以下：不再注入
    store.adjust_confidence([mid], -1.0)
    assert store.retrieve("快递到哪了", AGENT, intent="logistics") == []


def test_confidence_affects_ranking(store):
    store.add_candidates(
        [
            _cand("发货后会同步物流信息", scope="cs_policy", type="rule", confidence=0.6),
            _cand("发货后请留意物流更新", scope="cs_policy", type="rule", confidence=1.0),
        ],
        AGENT,
    )
    got = store.retrieve("发货物流", AGENT, intent="logistics")
    # 两条内容高度相似，置信度必须成为区分项
    assert got[0]["confidence"] > got[-1]["confidence"]


def test_taboo_bypasses_confidence_floor(store):
    """安全项即使置信度很低也必须注入。"""
    store.add_candidates([_cand("禁用'请耐心等待'", type="taboo", scope="cs_policy", confidence=0.5)], AGENT)
    mid = store.list_active(AGENT)[0]["id"]
    store.adjust_confidence([mid], -1.0)
    got = store.retrieve("快递到哪了", AGENT, intent="logistics")
    assert [m["type"] for m in got] == ["taboo"]


# ---------------------------------------------------------------- 版本升级同步向量
def test_version_bump_refreshes_embedding(store):
    store.add_candidates([_cand("发货时效统一口径：'48小时内发出'", type="rule", scope="cs_policy")], AGENT)
    row = store._active_rows(AGENT)[0]
    old_vec = row["embedding"].copy()

    store.add_candidates([_cand("发货时效统一口径：'48小时内发出，偏远地区顺延'", type="rule", scope="cs_policy")], AGENT)
    rows = store._active_rows(AGENT)
    assert len(rows) == 1, "高相似内容应合并而非新增"
    assert rows[0]["version"] == 2
    assert not (rows[0]["embedding"] == old_vec).all(), "content 变了向量必须重算"


def test_retrieve_marks_last_used(store):
    store.add_candidates([_cand("称呼用'亲'")], AGENT)
    assert store.list_active(AGENT)
    assert store._active_rows(AGENT)[0]["last_used_at"] == ""
    store.retrieve("你好", AGENT, intent="general")
    assert store._active_rows(AGENT)[0]["last_used_at"]


def test_mark_used_does_not_inflate_hit_count(store):
    """last_used_at 与 hit_count 语义分离：检索不等于被采纳。"""
    store.add_candidates([_cand("称呼用'亲'")], AGENT)
    mid = store.list_active(AGENT)[0]["id"]
    store.retrieve("你好", AGENT, intent="general")
    assert store.list_active(AGENT)[0]["hit_count"] == 0
    store.reinforce([mid])
    assert store.list_active(AGENT)[0]["hit_count"] == 1


# ---------------------------------------------------------------- scope 打分
def test_scope_match_is_intent_sensitive(store):
    """旧实现对 cs_policy 恒返 1.0，该项没有区分度。"""
    shipping = "发货时效统一口径：'48小时内发出'"
    assert store._scope_match("cs_policy", "logistics", shipping) == 1.0
    assert store._scope_match("cs_policy", "price", shipping) < 0.5
    # 风格记忆对所有意图适用
    assert store._scope_match("cs_style", "price", "称呼用'亲'") == 1.0


def test_product_scope_uses_product_id_not_intent_label():
    s = Settings.load()
    s.offline = True
    s.api_key = ""
    st = MemoryStore(s, Embedder(s), LLMClient(s))
    try:
        # 旧实现传入意图标签（"product"）去比对商品 id，永远不等
        assert st._scope_match("product:P001", "product", "", "P001") == 1.0
        assert st._scope_match("product:P001", "product", "", "P002") == 0.3
    finally:
        st.close()


def test_off_intent_policy_ranks_below_on_intent(store):
    store.add_candidates(
        [
            _cand("发货时效统一口径：'48小时内发出'", type="rule", scope="cs_policy"),
            _cand("优惠活动一律以店铺公告为准", type="rule", scope="cs_policy"),
        ],
        AGENT,
    )
    got = store.retrieve("我的快递什么时候发货", AGENT, intent="logistics")
    assert "发货时效" in got[0]["content"]


# ---------------------------------------------------------------- 合并阈值
SHOULD_MERGE = [
    ("发货时效统一口径：'48小时内发出'", "发货时效统一口径：'48小时内发出，偏远地区顺延'"),
    ("发货时效统一口径：'48小时内发出'", "发货时效统一口径：'24小时内发出'"),
    ("称呼用'亲'，语气亲切", "称呼用'亲'，语气要亲切一些"),
    ("先道歉安抚情绪，再解释信息", "先道歉安抚情绪（如不好意思让您久等了），再解释信息"),
    ("禁用'请耐心等待'等敷衍话术", "禁用'请耐心等待'这类敷衍说法"),
]

SHOULD_NOT_MERGE = [
    ("发货时效统一口径：'48小时内发出'", "退货政策：签收后7天内无理由退货"),
    ("称呼用'亲'，语气亲切", "投诉类流程：先道歉→查单→给方案→补偿"),
    ("先道歉安抚情绪，再解释信息", "发货时效统一口径：'48小时内发出'"),
    ("退货政策：签收后7天内无理由退货", "商品质量问题支持15天内换货"),
    ("优惠活动一律以店铺公告为准", "发货时效统一口径：'48小时内发出'"),
]


def test_local_merge_threshold_separates_duplicates_from_distinct(store):
    """阈值必须落在两个分布的空档里。

    旧代码写死 0.85，高于本地向量空间「应合并」区间的上界（约 0.82），
    导致离线模式下几乎所有内容更新都新增重复记忆而非升版本。
    """
    from app.embeddings import LOCAL_MERGE_THRESHOLD
    from app.textutil import cosine

    e = store.embedder
    assert e.using_local
    dup = [cosine(e.embed_one(a), e.embed_one(b)) for a, b in SHOULD_MERGE]
    distinct = [cosine(e.embed_one(a), e.embed_one(b)) for a, b in SHOULD_NOT_MERGE]
    assert max(distinct) < LOCAL_MERGE_THRESHOLD <= min(dup), (
        f"阈值 {LOCAL_MERGE_THRESHOLD} 未落在空档 ({max(distinct):.3f}, {min(dup):.3f}]"
    )


def test_threshold_follows_vector_space():
    from app.embeddings import API_MERGE_THRESHOLD, LOCAL_MERGE_THRESHOLD

    s = Settings.load()
    s.offline = True
    s.api_key = ""
    assert Embedder(s).merge_threshold == LOCAL_MERGE_THRESHOLD

    s2 = Settings.load()
    s2.offline = False
    s2.api_key = "sk-test"
    online = Embedder(s2)
    assert online.merge_threshold == API_MERGE_THRESHOLD
    # API 失败回退本地向量后，阈值必须跟着切回本地值
    online._api_failed = True
    assert online.merge_threshold == LOCAL_MERGE_THRESHOLD


def test_near_duplicate_updates_instead_of_duplicating(store):
    for content in (
        "先道歉安抚情绪，再解释信息",
        "先道歉安抚情绪（如不好意思让您久等了），再解释信息",
    ):
        store.add_candidates([_cand(content)], AGENT)
    rows = store.list_active(AGENT)
    assert len(rows) == 1, f"近义改写应合并升版本，实际留下 {len(rows)} 条"
    assert rows[0]["version"] == 2


def test_distinct_memories_are_kept_separate(store):
    store.add_candidates(
        [
            _cand("发货时效统一口径：'48小时内发出'", type="rule", scope="cs_policy"),
            _cand("退货政策：签收后7天内无理由退货", type="rule", scope="cs_policy"),
        ],
        AGENT,
    )
    assert len(store.list_active(AGENT)) == 2


# ---------------------------------------------------------------- 规范化
def test_normalize_candidate_infers_type_and_scope():
    c = normalize_candidate({"content": "禁用'请耐心等待'这类说法", "shared": True})
    assert c["type"] == "taboo"
    assert c["scope"] == "cs_policy"
