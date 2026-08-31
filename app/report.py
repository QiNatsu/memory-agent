"""学习报告生成：汇总记忆学习情况与顾客反馈。"""

from __future__ import annotations

from datetime import datetime

from .privacy import PRIVACY_LABELS


def build_report(memory, agent_id: str, offline: bool | None = None) -> dict:
    """收集报告数据（不写文件，便于 UI 展示与下载）。"""
    mems = memory.list_active(agent_id)
    fb = memory.feedback_stats(agent_id)
    recent = memory.feedback_recent(agent_id, 20)
    by_type: dict = {}
    by_scope: dict = {}
    total_hits = 0
    conf_sum = 0.0
    privacy_by_type: dict = {}
    privacy_memory_count = 0
    for m in mems:
        by_type[m["type"]] = by_type.get(m["type"], 0) + 1
        by_scope[m["scope"]] = by_scope.get(m["scope"], 0) + 1
        total_hits += int(m.get("hit_count", 0))
        conf_sum += float(m.get("confidence", 0))
        hits = [p.strip() for p in str(m.get("privacy_hits") or "").split(",") if p.strip()]
        if hits:
            privacy_memory_count += 1
            for h in hits:
                privacy_by_type[h] = privacy_by_type.get(h, 0) + 1
    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "agent_id": agent_id,
        "basis": None if offline is None else ("rule_baseline" if offline else "model"),
        "memory_count": len(mems),
        "by_type": by_type,
        "by_scope": by_scope,
        "avg_confidence": round(conf_sum / len(mems), 2) if mems else 0.0,
        "total_hits": total_hits,
        "privacy": {
            "redacted_memory_count": privacy_memory_count,
            "by_type": privacy_by_type,
        },
        "feedback": fb,
        "recent_feedback": recent,
        "memories": mems,
    }


def render_markdown(data: dict) -> str:
    lines = ["# 记忆回响 · 学习情况与顾客反馈报告", ""]
    lines.append(f"> 生成时间：{data['generated_at']} ｜ 客服：{data['agent_id']}")
    if data.get("basis") == "rule_baseline":
        lines.append(">")
        lines.append("> ⚠️ **运行口径：离线规则基线**。草稿由内置规则生成，非真实模型输出；")
        lines.append("> 本报告反映记忆的存取与反馈链路，不代表模型能力。")
    elif data.get("basis") == "model":
        lines.append(">")
        lines.append("> 运行口径：在线真实模型。")
    lines.append("")
    lines.append("## 一、记忆学习情况")
    lines.append(f"- 记忆总数：**{data['memory_count']}** 条")
    lines.append(f"- 类型分布：{data['by_type'] or '（空）'}")
    lines.append(f"- 场景分布：{data['by_scope'] or '（空）'}")
    lines.append(f"- 平均置信度：**{data['avg_confidence']}**")
    lines.append(f"- 累计使用（命中）次数：**{data['total_hits']}**")
    privacy = data.get("privacy") or {}
    privacy_types = {
        PRIVACY_LABELS.get(k, k): v
        for k, v in (privacy.get("by_type") or {}).items()
    }
    lines.append(f"- 已脱敏记忆：**{privacy.get('redacted_memory_count', 0)}** 条；类型分布：{privacy_types or '（无）'}")
    lines.append("")
    if data["memories"]:
        lines.append("### 记忆明细")
        lines.append("| ID | 类型 | 归属 | 内容 | 脱敏 | 置信度 | 版本 | 命中 |")
        lines.append("|---|---|---|---|---|---|---|---|")
        for m in data["memories"]:
            owner = "团队" if m.get("shared") else "个人"
            privacy_hits = [p.strip() for p in str(m.get("privacy_hits") or "").split(",") if p.strip()]
            privacy_text = "、".join(PRIVACY_LABELS.get(p, p) for p in privacy_hits) if privacy_hits else "-"
            lines.append(f"| {m['id']} | {m['type']} | {owner} | {m['content']} | {privacy_text} | {m.get('confidence', 0):.2f} | {m.get('version', 1)} | {m.get('hit_count', 0)} |")
    lines.append("")
    lines.append("## 二、顾客反馈")
    fb = data["feedback"]
    lines.append(f"- 评价总数：**{fb['total']}** 次")
    if fb["total"]:
        lines.append(f"- 平均评分：**{fb['avg_rating']} / 5**")
        lines.append(f"- 评分分布：{dict(sorted(fb['distribution'].items()))}")
        lines.append(f"- 分场景均分：{fb['by_intent']}")
        lines.append("")
        lines.append("### 最近评价记录")
        lines.append("| 时间 | 评分 | 意图 | 顾客消息 | 记忆应用 | 记忆学习 |")
        lines.append("|---|---|---|---|---|---|")
        for r in data["recent_feedback"]:
            msg = (r.get("customer_msg") or "")[:36]
            lines.append(f"| {r.get('created_at', '')} | {r.get('rating', '-')} | {r.get('intent', '-')} | {msg} | {r.get('applied_ids', '') or '-'} | {r.get('learned_ids', '') or '-'} |")
    else:
        lines.append("（暂无顾客评分数据，先在「客服工作台」完成回复并提交评分）")
    lines.append("")
    lines.append("## 三、结论与建议")
    lines.append(f"- 记忆规模 {'适中，可持续复用' if 0 < data['memory_count'] <= 20 else ('为空，建议先完成几轮教学' if data['memory_count'] == 0 else '偏多，可考虑清理低置信度记忆')}；")
    lines.append(f"- 平均置信度 {'较高，记忆可靠' if data['avg_confidence'] >= 0.8 else '中等，建议通过采纳/评分逐步强化' if data['avg_confidence'] >= 0.6 else '偏低，建议重点审核低分记忆'}；")
    if fb["total"]:
        lines.append(f"- 顾客平均评分 {fb['avg_rating']} 分，{'反馈良好' if fb['avg_rating'] >= 4 else '仍有改进空间，可针对低分意图补充教学'}。")
    else:
        lines.append("- 尚无顾客评分数据，提交评分后可在这里看到反馈趋势。")
    return "\n".join(lines)
