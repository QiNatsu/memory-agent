"""评测脚本：真实客服案例集 + 指标清单 + 开/关记忆对照实验。

用法：
  python scripts/evaluate.py               # 离线确定性评测（默认）
  python scripts/evaluate.py --online      # 在线评测（需 .env 已配置密钥）
  python scripts/evaluate.py --case-set legacy
  python scripts/evaluate.py --skip-baseline

输出：
  - 终端打印逐轮明细与指标表
  - data/eval_report.json（供记忆仪表盘读取）
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import build_agent  # noqa: E402
from app.config import Settings  # noqa: E402
from app.verify import check_taboo  # noqa: E402
from eval_cases import DEFAULT_CASE_SET, LEGACY_ROUNDS, flatten_cases, get_case_set  # noqa: E402

AGENT_ID = "agent_01"

ROUNDS = flatten_cases(LEGACY_ROUNDS)


def make_agent(settings: Settings, db_name: str, offline: bool):
    settings.db_path = ROOT / "data" / db_name
    return build_agent(settings)


def reset_db(name: str) -> None:
    """删除指定评测库（含 WAL/SHM），保证每次评测从空记忆开始。"""
    base = ROOT / "data" / name
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(base) + suffix)
        if p.exists():
            p.unlink()


def needs_edit(record: dict, round_def: dict) -> bool:
    """判断该轮草稿是否仍需要客服人工修改（独立于记忆的客观规则）。"""
    draft = record["draft"]
    if record["taboo_hit"]:
        return True
    if "请耐心等待" in draft:
        return True
    if round_def.get("complaint") and not any(k in draft for k in ("补偿", "方案", "优先跟进")):
        return True
    if round_def.get("expect_policy") and "48小时内" not in draft and "24小时内" not in draft:
        return True
    if round_def.get("expect_order_request") and "订单号" not in draft:
        return True
    if round_def.get("expect_refund_policy") and not any(k in draft for k in ("7天", "七天无理由", "退货", "退款")):
        return True
    if round_def.get("expect_after_sales") and not any(k in draft for k in ("售后", "质保", "优先跟进", "补偿")):
        return True
    if round_def.get("expect_product_info") and not any(k in draft for k in ("颜色", "价格", "有货", "库存")):
        return True
    if round_def.get("expect_price_answer") and not any(k in draft for k in ("优惠", "活动", "降价", "价格")):
        return True
    if round_def.get("expect_memory_reuse") and record["memories_injected"] == 0:
        return True
    return False


def _case_turns(case: dict) -> list[dict]:
    turns = case.get("turns") or [case]
    multi = len(turns) > 1
    out = []
    for idx, turn in enumerate(turns, start=1):
        rd = {k: v for k, v in case.items() if k != "turns"}
        rd.update(turn)
        rd["case"] = case["name"]
        rd["turn_index"] = idx
        rd["is_multi_turn"] = multi
        if multi:
            rd["name"] = f"{case['name']} T{idx}"
        out.append(rd)
    return out


def run_eval(agent, with_edit: bool, cases: list[dict] | None = None) -> list[dict]:
    records: list[dict] = []
    case_defs = cases if cases is not None else ROUNDS
    for case in case_defs:
        turns = _case_turns(case)
        session_id = None
        for rd in turns:
            if rd.get("is_multi_turn"):
                result = agent.run_message(
                    rd["msg"],
                    agent_id=AGENT_ID,
                    session_id=session_id,
                    order_id=rd.get("order"),
                )
                session_id = result.session_id
            else:
                result = agent.run_ticket(rd["msg"], agent_id=AGENT_ID, order_id=rd.get("order"))
            record = {
                "round": rd["name"],
                "case": rd.get("case", rd["name"]),
                "scenario": rd.get("scenario", ""),
                "turn_index": rd.get("turn_index", 1),
                "is_multi_turn": bool(rd.get("is_multi_turn")),
                "intent": result.intent,
                "draft": result.draft,
                "memories_injected": len(result.memories),
                "applied": len(result.verify["applied"]),
                "missed": len(result.verify["missed"]),
                "taboo_hit": result.verify["taboo_hit"],
                "token": result.token_estimate,
                "token_source": result.token_source,
                "llm_calls": result.llm_calls,
                "verifier": result.verify.get("verifier", "rule"),
                "latency_ms": result.latency_ms,
                "memory_ids": [m["id"] for m in result.memories],
                "learned_ids": [],
                "session_id": result.session_id,
            }
            record["needed_edit"] = needs_edit(record, rd)
            if with_edit and rd.get("edit"):
                fb = agent.on_feedback(rd["msg"], result.draft, rd["edit"], agent_id=AGENT_ID, source_ticket=rd["name"])
                record["learned_ids"] = fb["written"]["inserted"] + fb["written"]["updated"] + fb["written"].get("forked", [])
            record["memory_count"] = agent.memory.stats(AGENT_ID)["total"]
            records.append(record)
    return records


def compute_metrics(records: list[dict], baseline: list[dict] | None) -> dict:
    """计算指标。

    无数据的指标返回 None（表示"不适用"）而不是 1.0：
    "什么都没学到"和"学到且全部复用"不能在报表上都显示 100%。
    """
    reuse_window = records[2:5] if len(records) >= 5 else records
    intervention = sum(1 for r in reuse_window if r["needed_edit"]) / len(reuse_window) if reuse_window else None
    policy_rounds = [r for r, rd in zip(records, ROUNDS) if rd.get("expect_policy")]
    consistency = (
        round(sum(1 for r in policy_rounds if "48小时内" in r["draft"] or "24小时内" in r["draft"]) / len(policy_rounds), 4)
        if policy_rounds
        else None
    )
    applied = sum(r["applied"] for r in records)
    missed = sum(r["missed"] for r in records)
    accuracy = round(applied / (applied + missed), 4) if (applied + missed) else None
    total_tok = sum(r["token"] for r in records)
    # 没有对照组就无法算"额外"开销，此时该指标不可用（旧实现拿自身当基线，恒为 0）
    if baseline:
        extra_per_ticket = round((total_tok - sum(r["token"] for r in baseline)) / len(records), 1)
        avg_lat_base = sum(r["latency_ms"] for r in baseline) / len(baseline)
        latency_delta = round(sum(r["latency_ms"] for r in records) / len(records) - avg_lat_base, 1)
    else:
        extra_per_ticket = None
        latency_delta = None
    learned = [i for r in records for i in r.get("learned_ids", [])]
    used_ids: set = set()
    for r, rd in zip(records, ROUNDS):
        if rd.get("expect_memory_reuse") or r in reuse_window:
            used_ids.update(r.get("memory_ids", []))
    intents = sorted({r.get("intent") for r in records if r.get("intent")})
    multi_turn_cases = len({r.get("case") for r in records if r.get("is_multi_turn")})
    if baseline:
        baseline_window = baseline[2:5] if len(baseline) >= 5 else baseline
    else:
        baseline_window = []
    utilization = round(len(set(learned) & used_ids) / len(learned), 4) if learned else None
    avg_draft_len = round(sum(len(r["draft"]) for r in records) / len(records), 1)
    token_sources = {r.get("token_source", "estimate") for r in records}
    return {
        "intervention_rate_r3_5": None if intervention is None else round(intervention, 4),
        "second_edit_count_r3_5": None if intervention is None else sum(1 for r in reuse_window if r["needed_edit"]),
        "policy_consistency": consistency,
        "memory_accuracy": accuracy,
        "extra_token_per_ticket": extra_per_ticket,
        "latency_delta_ms": latency_delta,
        "memory_utilization": utilization,
        "avg_draft_len": avg_draft_len,
        "final_memory_count": records[-1]["memory_count"],
        "token_source": "api" if token_sources == {"api"} else ("mixed" if "api" in token_sources else "estimate"),
        "learned_total": len(learned),
        "case_count": len({r.get("case", r.get("round")) for r in records}),
        "turn_count": len(records),
        "intent_coverage": intents,
        "multi_turn_case_count": multi_turn_cases,
        "baseline_window_size": len(baseline_window),
    }


def print_records(records: list[dict], title: str) -> None:
    print(f"\n--- {title} ---")
    print(f"{'轮次':<12}{'意图':<10}{'注入记忆':>6}{'应用':>6}{'遗漏':>6}{'需修改':>6}{'token':>8}{'延迟ms':>8}  记忆数")
    for r in records:
        print(
            f"{r['round']:<12}{r['intent']:<10}{r['memories_injected']:>6}{r['applied']:>6}"
            f"{r['missed']:>6}{str(r['needed_edit']):>6}{r['token']:>8}{r['latency_ms']:>8}  {r['memory_count']}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="记忆回响 · 评测脚本")
    parser.add_argument("--online", action="store_true", help="使用真实 API（默认离线规则）")
    parser.add_argument("--case-set", choices=("realistic", "legacy"), default=DEFAULT_CASE_SET, help="评测案例集")
    parser.add_argument("--skip-baseline", action="store_true", help="跳过关记忆对照实验")
    parser.add_argument("--out", default=None, help="报告输出路径（默认 data/eval_report.json）")
    args = parser.parse_args()

    settings = Settings.load()
    settings.offline = not args.online
    case_defs = get_case_set(args.case_set)
    global ROUNDS
    ROUNDS = flatten_cases(case_defs)

    print("记忆回响 · 评测（模式：{}，案例集：{}）".format("在线 API" if args.online else "离线规则", args.case_set))
    reset_db("eval.db")
    if not args.skip_baseline:
        reset_db("eval_base.db")

    agent = make_agent(settings, "eval.db", settings.offline)
    records = run_eval(agent, with_edit=True, cases=case_defs)
    print_records(records, "A 组 · 开记忆")

    baseline_records = None
    if not args.skip_baseline:
        agent_base = make_agent(settings, "eval_base.db", settings.offline)
        baseline_records = run_eval(agent_base, with_edit=False, cases=case_defs)
        print_records(baseline_records, "B 组 · 关记忆（对照）")

    metrics = compute_metrics(records, baseline_records)

    # 禁忌词识别：已知禁忌词必须全部命中，干净草稿不得误报
    taboo_memories = [m for m in agent.memory.list_active(AGENT_ID) if m["type"] == "taboo"]
    taboo_drafts = ["您的快递请耐心等待，不保证什么时候能到。", "请耐心等待哦，我们尽快处理。"]
    clean_draft = "您的订单将在48小时内发出，请放心。"
    detected = sum(1 for d in taboo_drafts if check_taboo(d, taboo_memories))
    false_positive = 1 if check_taboo(clean_draft, taboo_memories) else 0
    taboo_detect_rate = round(detected / len(taboo_drafts), 4) if taboo_drafts else 1.0

    def pct(value, note: str = "不适用") -> str:
        return note if value is None else f"{value * 100:.0f}%"

    def num(value, unit: str = "", note: str = "不适用") -> str:
        return note if value is None else f"{value:.0f}{unit}"

    print("\n================ 评测指标 ================")
    print(f"人工介入率（复用窗口，目标 <20%）: {pct(metrics['intervention_rate_r3_5'])}")
    print(f"二次修改次数（复用窗口，目标 0）: {metrics['second_edit_count_r3_5']}")
    print(f"口径一致性（目标 100%）: {pct(metrics['policy_consistency'])}")
    print(f"记忆准确使用率（目标高）: {pct(metrics['memory_accuracy'])}")
    print(f"额外 token / 工单（目标 <400）: {num(metrics['extra_token_per_ticket'], note='不可用（未跑对照组）')}")
    print(f"延迟增量（目标 <1s）: {num(metrics['latency_delta_ms'], 'ms', note='不可用（未跑对照组）')}")
    print(
        f"记忆利用率（沉淀→被复用）: {pct(metrics['memory_utilization'], note='不适用（本轮未沉淀记忆）')}"
        f"（沉淀 {metrics['learned_total']} 条）"
    )
    print(f"平均草稿长度: {metrics['avg_draft_len']} 字")
    print(f"案例覆盖: {metrics['case_count']} 个案例 / {metrics['turn_count']} 轮 / {len(metrics['intent_coverage'])} 类意图")
    print(f"多轮案例: {metrics['multi_turn_case_count']} 个")
    print(f"禁忌词识别率: {pct(taboo_detect_rate)}（误报 {false_positive} 条）")
    print(f"最终记忆库规模: {metrics['final_memory_count']} 条")
    print(f"token 来源: {'网关真实 usage' if metrics['token_source'] == 'api' else '字符数估算'}")
    if baseline_records:
        baseline_window = baseline_records[2:5] if len(baseline_records) >= 5 else baseline_records
        base_intervention = sum(1 for r in baseline_window if r["needed_edit"]) / len(baseline_window)
        print(f"对照组人工介入率（复用窗口，关记忆）: {base_intervention * 100:.0f}%")
    if not args.online:
        print(
            "\n⚠️ 口径说明：当前为【离线规则基线】。草稿由 app/llm.py 内置规则生成，\n"
            "   校验也走规则路径，指标反映的是记忆存取链路是否连通，\n"
            "   不代表真实模型能力。模型能力请用 --online 评测。"
        )

    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "mode": "online" if args.online else "offline",
        "case_set": args.case_set,
        "basis": "model" if args.online else "rule_baseline",
        "basis_note": (
            "真实模型评测"
            if args.online
            else "离线规则基线：草稿与校验均由内置规则生成，反映记忆链路连通性，不代表模型能力"
        ),
        "metrics": metrics,
        "taboo_detect_rate": taboo_detect_rate,
        "taboo_false_positive": false_positive,
        "records_a": records,
        "records_b": baseline_records,
        "baseline_intervention_rate": (
            round(
                sum(1 for r in (baseline_records[2:5] if len(baseline_records) >= 5 else baseline_records) if r["needed_edit"])
                / len(baseline_records[2:5] if len(baseline_records) >= 5 else baseline_records),
                4,
            )
            if baseline_records
            else None
        ),
    }
    out = Path(args.out) if args.out else ROOT / "data" / "eval_report.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n报告已写入：{out}")


if __name__ == "__main__":
    main()
