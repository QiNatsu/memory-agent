"""教学场景测试集：模拟"用户教学 → 下次是否生效"，输出完整数据。

运行：python scripts/teach_cases.py
输出：终端明细 + 项目根目录 测试报告.md
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import build_agent  # noqa: E402
from app.config import Settings  # noqa: E402

AGENT = "agent_01"


def fresh_agent(name: str):
    s = Settings.load()
    s.offline = True
    s.db_path = ROOT / "data" / name
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(s.db_path) + suffix)
        if p.exists():
            p.unlink()
    return build_agent(s)


CASES = [
    {
        "title": "急件催发货 → 回复模板学习",
        "msg1": "不好意思，我急需这批货物，请问可以尽快发货并选择更快的快递方式吗 订单号 ORD-20260801",
        "teach": "这边将尽量为您安排早日发货，更换快递方式需要承担额外邮递费用，请问您需要吗",
        "msg2": "很急！这批货能今天发吗？能不能发顺丰 订单号 ORD-20260802",
        "checks": ["早日发货", "额外邮递费用", "请问您需要吗"],
        "absent": [],
    },
    {
        "title": "货不对板投诉 → 询问具体问题",
        "msg1": "为什么我收到的货和你们宣传的不一样？你们这是欺诈消费 订单号 ORD-20260803",
        "teach": "亲，非常抱歉给您带来不好的体验～请问具体是哪个方面与描述不符呢？方便的话请描述一下，我们好为您核实处理。",
        "msg2": "货不对板！收到的和图片完全不一样，我要投诉 订单号 ORD-20260805",
        "checks": ["哪个方面", "描述一下"],
        "absent": [],
    },
    {
        "title": "物流催单 → 称呼/道歉/48小时口径/禁忌词",
        "msg1": "我的快递什么时候到？都等三天了！订单号 ORD-20260801",
        "teach": "亲，不好意思让您久等了～您的订单将在48小时内发出，目前物流正在转运中，请您留意物流更新哦。",
        "msg2": "我的包裹到哪了？订单号 ORD-20260802",
        "checks": ["亲", "48小时内"],
        "absent": ["请耐心等待"],
    },
    {
        "title": "口径更新 → 48小时升级为24小时",
        "msg1": "我的快递什么时候到？都等三天了！订单号 ORD-20260801",
        "teach": "亲，不好意思让您久等了～您的订单将在48小时内发出，目前物流正在转运中，请您留意物流更新哦。",
        "msg2": "我的包裹到哪了？订单号 ORD-20260802",
        "checks": ["48小时内"],
        "absent": [],
        "update_policy": True,
        "msg3": "啥时候发货？订单号 ORD-20260803",
        "check3": ["24小时内"],
    },
    {
        "title": "退货咨询 → 回复模板学习",
        "msg1": "这个杯子可以退货吗？订单号 ORD-20260803",
        "teach": "亲，您的订单符合退货政策，可在订单页申请，我们会在1-3个工作日内为您处理，请保持商品完好哦。",
        "msg2": "耳机不合适可以退货吗？订单号 ORD-20260805",
        "checks": ["退货政策", "1-3个工作日"],
        "absent": [],
    },
    {
        "title": "价格优惠咨询 → 回复模板学习",
        "msg1": "能便宜点吗？订单号 ORD-20260804",
        "teach": "亲，目前暂无额外优惠哦，您可以关注店铺活动，老客户我们也会安排专属优惠，稍后发您～",
        "msg2": "这个价格能再优惠吗 订单号 ORD-20260806",
        "checks": ["专属优惠"],
        "absent": [],
    },
]


def run_case(idx: int, case: dict) -> dict:
    agent = fresh_agent(f"_case{idx}.db")
    r1 = agent.run_ticket(case["msg1"], agent_id=AGENT)
    fb = agent.on_feedback(case["msg1"], r1.draft, case["teach"], agent_id=AGENT, source_ticket=f"case{idx}")
    r2 = agent.run_ticket(case["msg2"], agent_id=AGENT)
    record = {
        "idx": idx,
        "title": case["title"],
        "intent1": r1.intent,
        "draft1": r1.draft,
        "teach": case["teach"],
        "candidates": [c["content"] for c in fb["candidates"]],
        "msg2": case["msg2"],
        "draft2": r2.draft,
        "checks": {c: (c in r2.draft) for c in case["checks"]},
        "absent": {c: (c not in r2.draft) for c in case["absent"]},
        "latency_ms": r2.latency_ms,
        "token": r2.token_estimate,
        "memory_count": agent.memory.stats(AGENT)["total"],
    }
    if case.get("update_policy"):
        agent.memory.add_candidates(
            [{"type": "rule", "scope": "cs_policy", "content": "发货时效统一口径：'订单将在24小时内发出'", "confidence": 0.98, "shared": True}],
            AGENT,
        )
        r3 = agent.run_ticket(case["msg3"], agent_id=AGENT)
        record["msg3"] = case["msg3"]
        record["draft3"] = r3.draft
        record["check3"] = {c: (c in r3.draft) for c in case["check3"]}
        rules = [m for m in agent.memory.list_active(AGENT) if m["type"] == "rule" and m["scope"] == "cs_policy"]
        record["active_shipping_rules"] = len(rules)
    return record


def fmt(records: list[dict]) -> str:
    lines = ["# 教学场景测试报告", ""]
    lines.append(f"> 生成时间：{Path('data').exists() and __import__('datetime').datetime.now().isoformat(timespec='seconds')}")
    lines.append("")
    for rec in records:
        lines.append("=" * 60)
        lines.append(f"## 用例 {rec['idx']}：{rec['title']}")
        lines.append(f"- 意图识别：{rec['intent1']}")
        lines.append(f"- 顾客消息：{rec['msg1'] if False else rec.get('msg1', '')}")
        lines.append(f"- 第一次草稿：{rec['draft1']}")
        lines.append(f"- 用户教学：{rec['teach']}")
        lines.append(f"- 提炼出的记忆：{len(rec['candidates'])} 条")
        for c in rec["candidates"]:
            lines.append(f"  · {c}")
        lines.append(f"- 第二次消息：{rec['msg2']}")
        lines.append(f"- 第二次草稿：{rec['draft2']}")
        ok = [f"✓ {k}" for k, v in rec["checks"].items() if v]
        no = [f"✗ {k}" for k, v in rec["checks"].items() if not v]
        abs_ok = [f"✓ 不含「{k}」" for k, v in rec["absent"].items() if v]
        abs_no = [f"✗ 仍含「{k}」" for k, v in rec["absent"].items() if not v]
        lines.append("- 教学生效检查：")
        for item in ok + no + abs_ok + abs_no:
            lines.append(f"  {item}")
        if rec.get("draft3"):
            lines.append(f"- 口径更新后消息：{rec['msg3']}")
            lines.append(f"- 口径更新后草稿：{rec['draft3']}")
            lines.append(f"- 更新后检查：{('、'.join(k for k, v in rec['check3'].items() if v)) or '未通过'}")
            lines.append(f"- 活跃发货时效规则数：{rec['active_shipping_rules']}（应为 1，旧口径已废弃）")
        lines.append(f"- 耗时 {rec['latency_ms']}ms / 约 {rec['token']} token / 记忆 {rec['memory_count']} 条")
        lines.append("")
    lines.append("=" * 60)
    lines.append("## 汇总")
    lines.append("| 用例 | 场景 | 教学生效 | 记忆数 | 检查通过 |")
    lines.append("|---|---|---|---|---|")
    for rec in records:
        total = len(rec["checks"]) + len(rec["absent"])
        passed = sum(1 for v in rec["checks"].values() if v) + sum(1 for v in rec["absent"].values() if v)
        extra = ""
        if rec.get("check3"):
            total += 1
            passed += 1 if all(rec["check3"].values()) else 0
        ok_flag = "是" if passed == total else "否"
        lines.append(f"| {rec['idx']} | {rec['title']} | {ok_flag} | {rec['memory_count']} | {passed}/{total} |")
    report_path = ROOT / "data" / "eval_report.json"
    if report_path.exists():
        rep = json.loads(report_path.read_text(encoding="utf-8"))
        m = rep.get("metrics", {})

        def pct(value) -> str:
            return "不适用" if value is None else f"{value * 100:.0f}%"

        def num(value, unit: str = "") -> str:
            return "不适用" if value is None else f"{value:.0f}{unit}"

        lines.append("")
        lines.append("## 整体评测指标（evaluate.py）")
        lines.append(f"- 评测口径：{rep.get('basis_note', '未标注')}")
        lines.append(f"- R3-R5 人工介入率：{pct(m.get('intervention_rate_r3_5'))}")
        lines.append(f"- 口径一致性：{pct(m.get('policy_consistency'))}")
        lines.append(f"- 记忆准确使用率：{pct(m.get('memory_accuracy'))}")
        lines.append(f"- 记忆利用率：{pct(m.get('memory_utilization'))}（沉淀 {m.get('learned_total', 0)} 条）")
        lines.append(f"- 禁忌词识别率：{pct(rep.get('taboo_detect_rate'))}（误报 {rep.get('taboo_false_positive', 0)}）")
        lines.append(f"- 额外 token/工单：{num(m.get('extra_token_per_ticket'))}")
        lines.append(f"- 延迟增量：{num(m.get('latency_delta_ms'), 'ms')}")
    return "\n".join(lines)


def main() -> None:
    records = []
    for idx, case in enumerate(CASES, start=1):
        rec = run_case(idx, case)
        rec["msg1"] = case["msg1"]
        records.append(rec)
        print(f"用例 {idx} {case['title']} 完成")
    text = fmt(records)
    out = ROOT / "测试报告.md"
    out.write_text(text, encoding="utf-8")
    print(text)
    print(f"\n报告已保存：{out}")


if __name__ == "__main__":
    main()
