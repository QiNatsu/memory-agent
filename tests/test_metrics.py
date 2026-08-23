"""指标语义测试：空数据不得显示满分，缺对照组不得显示 0。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import evaluate as ev  # noqa: E402


def _rec(**kw) -> dict:
    base = {
        "round": "R", "intent": "logistics", "draft": "亲，您的订单将在48小时内发出。",
        "memories_injected": 0, "applied": 0, "missed": 0, "taboo_hit": [],
        "token": 200, "token_source": "estimate", "llm_calls": 1, "verifier": "rule",
        "latency_ms": 10, "memory_ids": [], "learned_ids": [], "needed_edit": False,
        "memory_count": 0,
    }
    base.update(kw)
    return base


def _five(**kw) -> list[dict]:
    return [_rec(**kw) for _ in range(5)]


def test_no_learned_memory_yields_none_not_full_score():
    """核心：什么都没学到 ≠ 学到且全部复用。"""
    m = ev.compute_metrics(_five(learned_ids=[]), None)
    assert m["memory_utilization"] is None
    assert m["learned_total"] == 0


def test_utilization_computed_when_memory_learned():
    recs = _five()
    recs[1]["learned_ids"] = [1, 2]
    recs[2]["memory_ids"] = [1]  # 只有 1 被复用
    m = ev.compute_metrics(recs, None)
    assert m["memory_utilization"] == 0.5
    assert m["learned_total"] == 2


def test_no_verify_signal_yields_none_accuracy():
    m = ev.compute_metrics(_five(applied=0, missed=0), None)
    assert m["memory_accuracy"] is None


def test_accuracy_computed_from_applied_and_missed():
    recs = _five(applied=3, missed=1)
    assert ev.compute_metrics(recs, None)["memory_accuracy"] == 0.75


def test_missing_baseline_marks_cost_metrics_unavailable():
    """旧实现拿自身当基线，额外 token 恒为 0，会被误读成"零开销"。"""
    m = ev.compute_metrics(_five(), None)
    assert m["extra_token_per_ticket"] is None
    assert m["latency_delta_ms"] is None


def test_baseline_present_computes_real_delta():
    a = _five(token=300, latency_ms=50)
    b = _five(token=200, latency_ms=30)
    m = ev.compute_metrics(a, b)
    assert m["extra_token_per_ticket"] == 100.0
    assert m["latency_delta_ms"] == 20.0


def test_token_source_reflects_real_usage():
    assert ev.compute_metrics(_five(token_source="api"), None)["token_source"] == "api"
    assert ev.compute_metrics(_five(token_source="estimate"), None)["token_source"] == "estimate"
    mixed = _five()
    mixed[0]["token_source"] = "api"
    assert ev.compute_metrics(mixed, None)["token_source"] == "mixed"


def test_policy_consistency_none_when_no_policy_round(monkeypatch):
    monkeypatch.setattr(ev, "ROUNDS", [{"name": f"R{i}", "msg": "x"} for i in range(5)])
    assert ev.compute_metrics(_five(), None)["policy_consistency"] is None


def test_policy_consistency_detects_missing_quote():
    recs = _five(draft="您的订单正在处理中。")  # 不含任何时效口径
    m = ev.compute_metrics(recs, None)
    assert m["policy_consistency"] == 0.0
