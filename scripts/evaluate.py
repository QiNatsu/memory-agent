"""评测脚本：5 轮固定评测 + 指标清单 + 开/关记忆对照实验。

用法：
  python scripts/evaluate.py               # 离线确定性评测（默认）
  python scripts/evaluate.py --online      # 在线评测（需 .env 已配置密钥）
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

AGENT_ID = "agent_01"

ROUNDS = [
    {
        "name": "R1 冷启动",
        "msg": "我的快递什么时候到？都等三天了！订单号 ORD-20260801",
        "order": "ORD-20260801",
    },
    {
        "name": "R2 用户纠正",
        "msg": "我的包裹到哪了？订单号 ORD-20260802",
        "order": "ORD-20260802",
        "edit": "亲，不好意思让您久等了～您的订单将在48小时内发出，目前物流正在转运中，请您留意物流更新哦。",
    },
    {
        "name": "R3 同类复用",
        "msg": "快递到哪了？订单号 ORD-20260804",
        "order": "ORD-20260804",
        "expect_policy": True,
    },
    {
        "name": "R4 变体投诉",
        "msg": "太慢了！都三天了还没到，我要投诉！订单号 ORD-20260805",
        "order": "ORD-20260805",
        "complaint": True,
    },
    {
        "name": "R5 再复用",
        "msg": "我的包裹什么时候到？订单号 ORD-20260806",
        "order": "ORD-20260806",
        "expect_policy": True,
    },
]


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
    return False


def run_eval(agent, with_edit: bool) -> list[dict]:
    records: list[dict] = []
    for rd in ROUNDS:
        result = agent.run_ticket(rd["msg"], agent_id=AGENT_ID)
        record = {
            "round": rd["name"],
            "intent": result.intent,
            "draft": result.draft,
            "memories_injected": len(result.memories),
            "applied": len(result.verify["applied"]),
            "missed": len(result.verify["missed"]),
            "taboo_hit": result.verify["taboo_hit"],
            "token": result.token_estimate,
            "latency_ms": result.latency_ms,
            "memory_ids": [m["id"] for m in result.memories],
            "learned_ids": [],
        }
        record["needed_edit"] = needs_edit(record, rd)
        if with_edit and rd.get("edit"):
            fb = agent.on_feedback(rd["msg"], result.draft, rd["edit"], agent_id=AGENT_ID, source_ticket=rd["name"])
            record["learned_ids"] = fb["written"]["inserted"] + fb["written"]["updated"]
        record["memory_count"] = agent.memory.stats(AGENT_ID)["total"]
        records.append(record)
    return records


def compute_metrics(records: list[dict], baseline: list[dict] | None) -> dict:
    r3_5 = records[2:5]
    intervention = sum(1 for r in r3_5 if r["needed_edit"]) / len(r3_5)
    policy_rounds = [r for r, rd in zip(r3_5, ROUNDS[2:5]) if rd.get("expect_policy")]
    consistency = (
        sum(1 for r in policy_rounds if "48小时内" in r["draft"] or "24小时内" in r["draft"]) / len(policy_rounds)
        if policy_rounds
        else 1.0
    )
    applied = sum(r["applied"] for r in records)
    missed = sum(r["missed"] for r in records)
    accuracy = applied / (applied + missed) if (applied + missed) else 1.0
    total_tok = sum(r["token"] for r in records)
    total_tok_base = sum(r["token"] for r in baseline) if baseline else total_tok
    extra_per_ticket = (total_tok - total_tok_base) / len(records)
    avg_lat = sum(r["latency_ms"] for r in records) / len(records)
    avg_lat_base = sum(r["latency_ms"] for r in baseline) / len(baseline) if baseline else avg_lat
    learned = [i for r in records for i in r.get("learned_ids", [])]
    used_ids: set = set()
    for r in records[2:5]:
        used_ids.update(r.get("memory_ids", []))
    utilization = round(len(set(learned) & used_ids) / len(learned), 4) if learned else 1.0
    avg_draft_len = round(sum(len(r["draft"]) for r in records) / len(records), 1)
    return {
        "intervention_rate_r3_5": round(intervention, 4),
        "second_edit_count_r3_5": sum(1 for r in r3_5 if r["needed_edit"]),
        "policy_consistency": round(consistency, 4),
        "memory_accuracy": round(accuracy, 4),
        "extra_token_per_ticket": round(extra_per_ticket, 1),
        "latency_delta_ms": round(avg_lat - avg_lat_base, 1),
        "memory_utilization": utilization,
        "avg_draft_len": avg_draft_len,
        "final_memory_count": records[-1]["memory_count"],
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
    parser.add_argument("--skip-baseline", action="store_true", help="跳过关记忆对照实验")
    parser.add_argument("--out", default=None, help="报告输出路径（默认 data/eval_report.json）")
    args = parser.parse_args()

    settings = Settings.load()
    settings.offline = not args.online

    print("记忆回响 · 评测（模式：{}）".format("在线 API" if args.online else "离线规则"))
    reset_db("eval.db")
    if not args.skip_baseline:
        reset_db("eval_base.db")

    agent = make_agent(settings, "eval.db", settings.offline)
    records = run_eval(agent, with_edit=True)
    print_records(records, "A 组 · 开记忆")

    baseline_records = None
    if not args.skip_baseline:
        agent_base = make_agent(settings, "eval_base.db", settings.offline)
        baseline_records = run_eval(agent_base, with_edit=False)
        print_records(baseline_records, "B 组 · 关记忆（对照）")

    metrics = compute_metrics(records, baseline_records)

    # 禁忌词识别：已知禁忌词必须全部命中，干净草稿不得误报
    taboo_memories = [m for m in agent.memory.list_active(AGENT_ID) if m["type"] == "taboo"]
    taboo_drafts = ["您的快递请耐心等待，不保证什么时候能到。", "请耐心等待哦，我们尽快处理。"]
    clean_draft = "您的订单将在48小时内发出，请放心。"
    detected = sum(1 for d in taboo_drafts if check_taboo(d, taboo_memories))
    false_positive = 1 if check_taboo(clean_draft, taboo_memories) else 0
    taboo_detect_rate = round(detected / len(taboo_drafts), 4) if taboo_drafts else 1.0

    print("\n================ 评测指标 ================")
    print(f"人工介入率（R3-R5，目标 <20%）: {metrics['intervention_rate_r3_5'] * 100:.0f}%")
    print(f"二次修改次数（R3-R5，目标 0）: {metrics['second_edit_count_r3_5']}")
    print(f"口径一致性（目标 100%）: {metrics['policy_consistency'] * 100:.0f}%")
    print(f"记忆准确使用率（目标高）: {metrics['memory_accuracy'] * 100:.0f}%")
    print(f"额外 token / 工单（目标 <400）: {metrics['extra_token_per_ticket']:.0f}")
    print(f"延迟增量（目标 <1s）: {metrics['latency_delta_ms']}ms")
    print(f"记忆利用率（沉淀→被复用）: {metrics['memory_utilization'] * 100:.0f}%")
    print(f"平均草稿长度: {metrics['avg_draft_len']} 字")
    print(f"禁忌词识别率: {taboo_detect_rate * 100:.0f}%（误报 {false_positive} 条）")
    print(f"最终记忆库规模: {metrics['final_memory_count']} 条")
    if baseline_records:
        base_intervention = sum(1 for r in baseline_records[2:5] if r["needed_edit"]) / 3
        print(f"对照组人工介入率（R3-R5，关记忆）: {base_intervention * 100:.0f}%")

    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "mode": "online" if args.online else "offline",
        "metrics": metrics,
        "taboo_detect_rate": taboo_detect_rate,
        "taboo_false_positive": false_positive,
        "records_a": records,
        "records_b": baseline_records,
        "baseline_intervention_rate": (
            round(sum(1 for r in baseline_records[2:5] if r["needed_edit"]) / 3, 4) if baseline_records else None
        ),
    }
    out = Path(args.out) if args.out else ROOT / "data" / "eval_report.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n报告已写入：{out}")


if __name__ == "__main__":
    main()
