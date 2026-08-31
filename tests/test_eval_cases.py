"""评测案例集：默认评测应覆盖多轮和多意图客服场景。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import evaluate as ev  # noqa: E402
from eval_cases import DEFAULT_CASE_SET, flatten_cases, get_case_set  # noqa: E402


def test_default_case_set_is_realistic_and_multi_intent():
    cases = get_case_set(DEFAULT_CASE_SET)
    rounds = flatten_cases(cases)
    scenarios = {r.get("scenario") for r in rounds}

    assert DEFAULT_CASE_SET == "realistic"
    assert len(cases) >= 6
    assert any(r.get("is_multi_turn") for r in rounds)
    assert {"logistics", "refund", "complaint", "product", "price"} <= scenarios


def test_run_eval_supports_multi_turn_sessions(tmp_path):
    settings = ev.Settings.load()
    settings.offline = True
    settings.api_key = ""
    settings.db_path = tmp_path / "multi-eval.db"
    agent = ev.build_agent(settings)
    cases = [
        {
            "name": "多轮补订单号",
            "scenario": "logistics",
            "turns": [
                {"msg": "我的快递到哪了？"},
                {"msg": "ORD-20260801", "order": "ORD-20260801", "expect_policy": True},
            ],
        }
    ]

    try:
        records = ev.run_eval(agent, with_edit=False, cases=cases)
    finally:
        agent.memory.close()

    assert len(records) == 2
    assert records[0]["is_multi_turn"] is True
    assert records[0]["session_id"] == records[1]["session_id"]
    assert records[1]["round"] == "多轮补订单号 T2"


def test_metrics_report_case_and_intent_coverage(monkeypatch):
    rounds = [
        {"name": "A", "msg": "x", "case": "A", "expect_policy": True},
        {"name": "B", "msg": "x", "case": "B"},
        {"name": "C", "msg": "x", "case": "C", "is_multi_turn": True},
    ]
    monkeypatch.setattr(ev, "ROUNDS", rounds)
    records = [
        {
            "round": "A",
            "case": "A",
            "intent": "logistics",
            "draft": "亲，订单将在48小时内发出。",
            "memories_injected": 1,
            "applied": 1,
            "missed": 0,
            "taboo_hit": [],
            "token": 100,
            "token_source": "estimate",
            "llm_calls": 1,
            "verifier": "rule",
            "latency_ms": 10,
            "memory_ids": [1],
            "learned_ids": [1],
            "needed_edit": False,
            "memory_count": 1,
            "is_multi_turn": False,
        },
        {
            "round": "B",
            "case": "B",
            "intent": "refund",
            "draft": "支持七天无理由退货。",
            "memories_injected": 0,
            "applied": 0,
            "missed": 0,
            "taboo_hit": [],
            "token": 100,
            "token_source": "estimate",
            "llm_calls": 1,
            "verifier": "rule",
            "latency_ms": 10,
            "memory_ids": [],
            "learned_ids": [],
            "needed_edit": False,
            "memory_count": 1,
            "is_multi_turn": False,
        },
        {
            "round": "C",
            "case": "C",
            "intent": "complaint",
            "draft": "会优先跟进处理。",
            "memories_injected": 0,
            "applied": 0,
            "missed": 0,
            "taboo_hit": [],
            "token": 100,
            "token_source": "estimate",
            "llm_calls": 1,
            "verifier": "rule",
            "latency_ms": 10,
            "memory_ids": [],
            "learned_ids": [],
            "needed_edit": False,
            "memory_count": 1,
            "is_multi_turn": True,
        },
    ]

    metrics = ev.compute_metrics(records, None)

    assert metrics["case_count"] == 3
    assert metrics["turn_count"] == 3
    assert metrics["intent_coverage"] == ["complaint", "logistics", "refund"]
    assert metrics["multi_turn_case_count"] == 1
