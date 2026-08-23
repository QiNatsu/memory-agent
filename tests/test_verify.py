"""校验层测试：重点覆盖离线演示走不到的 LLM 校验分支与禁忌词兜底。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.verify import check_applied, check_taboo  # noqa: E402
from app.textutil import taboo_phrases  # noqa: E402


class FakeLLM:
    """最小 LLM 替身：offline=False 以走在线校验分支，chat_json 返回预设值。"""

    class _S:
        extract_model = "fake-model"

    def __init__(self, payload=None, raise_exc=None):
        self.offline = False
        self.settings = self._S()
        self._payload = payload
        self._raise = raise_exc
        self.calls = 0

    def chat_json(self, *args, **kwargs):
        self.calls += 1
        if self._raise is not None:
            raise self._raise
        return self._payload


MEMS = [
    {"id": 11, "type": "preference", "scope": "cs_style", "content": "称呼用'亲'，语气亲切"},
    {"id": 22, "type": "rule", "scope": "cs_policy", "content": "发货时效统一口径：'订单将在48小时内发出'"},
    {"id": 33, "type": "taboo", "scope": "cs_policy", "content": "禁用'请耐心等待'等敷衍话术"},
]


def test_llm_verify_returns_ids_not_strings():
    """核心回归：在线校验必须回传可用于强化的 id。"""
    llm = FakeLLM({"applied": [11, 22], "missed": [], "taboo_hit": []})
    rep = check_applied(MEMS, "亲，订单将在48小时内发出。", use_llm=True, llm=llm)
    assert rep["verifier"] == "llm"
    assert rep["applied_ids"] == [11, 22]
    # content 仍随行以便 UI 展示
    assert [m["content"] for m in rep["applied"]] == [MEMS[0]["content"], MEMS[1]["content"]]


def test_llm_verify_tolerates_string_ids_and_objects():
    """模型常把 id 写成字符串，或给 missed 套 {id, reason}。"""
    llm = FakeLLM({"applied": ["11"], "missed": [{"id": "22", "reason": "没提时效"}], "taboo_hit": []})
    rep = check_applied(MEMS, "亲，您好。", use_llm=True, llm=llm)
    assert rep["applied_ids"] == [11]
    assert rep["missed_ids"] == [22]
    assert rep["missed"][0]["reason"] == "没提时效"


def test_llm_verify_drops_hallucinated_and_duplicate_ids():
    llm = FakeLLM({"applied": [11, 11, 999, None, "abc"], "missed": [], "taboo_hit": []})
    rep = check_applied(MEMS, "亲，您好。", use_llm=True, llm=llm)
    assert rep["applied_ids"] == [11]


def test_llm_verify_falls_back_to_rules_on_error():
    llm = FakeLLM(raise_exc=RuntimeError("网关 502"))
    rep = check_applied(MEMS, "亲，订单将在48小时内发出。", use_llm=True, llm=llm, intent="logistics")
    assert rep["verifier"] == "rule"
    assert 11 in rep["applied_ids"]


def test_llm_verify_falls_back_when_payload_not_dict():
    llm = FakeLLM(["not", "a", "dict"])
    rep = check_applied(MEMS, "亲，您好。", use_llm=True, llm=llm)
    assert rep["verifier"] == "rule"


def test_taboo_recheck_overrides_model_blind_spot():
    """模型漏报禁忌词时，确定性规则必须仍然拦下。"""
    llm = FakeLLM({"applied": [], "missed": [], "taboo_hit": []})
    rep = check_applied(MEMS, "请耐心等待哦。", use_llm=True, llm=llm)
    assert rep["taboo_hit"] == ["请耐心等待"]


def test_rule_verify_skips_inapplicable_memory():
    rep = check_applied(MEMS, "非常抱歉，我们会为您补偿。", intent="complaint")
    assert 22 in rep["skipped_ids"]  # 发货时效规则与投诉意图无关
    assert 22 not in rep["missed_ids"]


@pytest.mark.parametrize(
    "content,expected",
    [
        ("禁用'请耐心等待'等敷衍话术", ["请耐心等待"]),          # 带引号：走引号提取
        ("禁用请耐心等待等敷衍话术", ["请耐心等待"]),            # 无引号：走兜底
        ("避免使用亲爱的这类称呼", ["亲爱的"]),
        ("请注意保持礼貌", []),                                # 无禁用句式：提不出
    ],
)
def test_taboo_extraction_with_and_without_quotes(content, expected):
    mem = [{"id": 1, "type": "taboo", "content": content}]
    draft = "".join(expected) + "，我们会处理。" if expected else "我们会处理。"
    assert check_taboo(draft, mem) == expected


def test_taboo_phrases_ignores_overlong_segments():
    assert taboo_phrases("禁用" + "很长" * 20) == []
