"""客服工作台 Web 界面（Streamlit）—— 优化版。

运行：streamlit run app/ui.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import streamlit as st  # noqa: E402
import pandas as pd  # noqa: E402

from app import build_agent  # noqa: E402
from app.config import Settings  # noqa: E402
from app.report import build_report, render_markdown  # noqa: E402

st.set_page_config(page_title="记忆回响 · 客服工作台", page_icon="🎧", layout="wide")

CSS = """
<style>
html, body, [class*="css"] { font-family:"Microsoft YaHei","PingFang SC","Segoe UI",sans-serif; }
.stApp { background:#f6f8fb; }
.block-container { padding-top:1.1rem; padding-bottom:2.5rem; max-width:1200px; }
.hero { background:linear-gradient(135deg,#1f6feb 0%,#6f42c1 100%); color:#fff; border-radius:16px; padding:20px 26px; margin-bottom:18px; box-shadow:0 4px 14px rgba(31,111,235,.18); }
.hero h1 { margin:0; font-size:1.45rem; font-weight:700; letter-spacing:.5px; }
.hero p { margin:6px 0 0; opacity:.92; font-size:.9rem; }
.card { background:#fff; border:1px solid #e6eaf2; border-radius:14px; padding:16px 18px; margin-bottom:14px; box-shadow:0 1px 3px rgba(16,24,40,.05); }
.card-title { font-size:.92rem; font-weight:700; color:#334155; margin-bottom:10px; }
.draft-box { background:#f8fafc; border:1px solid #e2e8f0; border-radius:10px; padding:12px 14px; white-space:pre-wrap; line-height:1.75; color:#1e293b; font-size:.95rem; }
.badge { display:inline-block; padding:2px 11px; border-radius:999px; font-size:.76rem; font-weight:700; color:#fff; margin-right:6px; vertical-align:middle; }
.chip { display:inline-block; padding:3px 12px; border-radius:999px; font-size:.8rem; font-weight:600; margin:2px 4px 2px 0; }
.chip-ok { background:#ecfdf5; color:#059669; border:1px solid #a7f3d0; }
.chip-skip { background:#f1f5f9; color:#64748b; border:1px solid #e2e8f0; }
.chip-miss { background:#fef2f2; color:#dc2626; border:1px solid #fecaca; }
.chip-taboo { background:#fff1f2; color:#e11d48; border:1px solid #fecdd3; }
.stat-box { background:#fff; border:1px solid #e6eaf2; border-radius:12px; padding:10px 12px; text-align:center; box-shadow:0 1px 2px rgba(16,24,40,.04); }
.stat-label { color:#64748b; font-size:.74rem; margin-bottom:2px; }
.stat-value { font-size:1.12rem; font-weight:700; color:#0f172a; }
.memory-row { display:flex; align-items:flex-start; gap:8px; padding:8px 0; border-bottom:1px dashed #eef2f7; font-size:.9rem; }
.memory-row:last-child { border-bottom:none; }
.memory-content { color:#1e293b; line-height:1.6; flex:1; }
.memory-meta { color:#94a3b8; font-size:.76rem; white-space:nowrap; }
.sidebar-foot { margin-top:22px; padding-top:12px; border-top:1px solid #e6eaf2; color:#94a3b8; font-size:.75rem; }
.stButton > button { border-radius:10px; font-weight:600; }
.stButton > button[kind="primary"] { background:#1f6feb; }
div[data-testid="stRadio"] > div { gap:.25rem; }
</style>
"""

st.markdown(CSS, unsafe_allow_html=True)

AGENTS = {
    "agent_01": "林小满",
    "agent_02": "陈思",
    "agent_03": "王磊",
    "agent_04": "赵甜甜",
    "agent_05": "周航",
}

SAMPLES = {
    "物流催单": "我的快递什么时候到？都等三天了！订单号 ORD-20260801",
    "退货咨询": "这个杯子可以退货吗？订单号 ORD-20260803",
    "售后投诉": "太慢了！都三天了还没到，我要投诉！订单号 ORD-20260805",
}

INTENT_META = {
    "logistics": ("物流", "#1f6feb"),
    "refund": ("退换货", "#f59e0b"),
    "complaint": ("投诉", "#e11d48"),
    "product": ("产品", "#10b981"),
    "price": ("价格", "#8b5cf6"),
    "general": ("通用", "#64748b"),
}

TYPE_META = {
    "rule": ("口径", "#1f6feb"),
    "preference": ("风格", "#8b5cf6"),
    "taboo": ("禁忌", "#e11d48"),
    "workflow": ("流程", "#f59e0b"),
    "fact": ("事实", "#10b981"),
}


def badge(text: str, color: str) -> str:
    return f'<span class="badge" style="background:{color}">{text}</span>'


def intent_badge(intent: str) -> str:
    label, color = INTENT_META.get(intent, INTENT_META["general"])
    return badge(label, color)


def type_tag(ttype: str) -> str:
    label, color = TYPE_META.get(ttype, (ttype, "#64748b"))
    return badge(label, color)


def card(title: str, body_html: str) -> str:
    return f'<div class="card"><div class="card-title">{title}</div>{body_html}</div>'


@st.cache_resource
def get_agent(offline: bool):
    settings = Settings.load()
    settings.offline = offline
    settings.db_path = ROOT / "data" / "workbench.db"
    return build_agent(settings)


def render_hero() -> None:
    st.markdown(
        """
<div class="hero">
  <h1>🎧 记忆回响 · 客服工作台</h1>
  <p>电商客服反馈记忆 Agent ｜ 输入顾客消息 → 生成草稿 → 编辑后采纳，系统自动记住偏好</p>
</div>
""",
        unsafe_allow_html=True,
    )


def render_sidebar() -> tuple:
    with st.sidebar:
        st.markdown("### 🎧 记忆回响")
        st.caption("电商客服 · 反馈记忆 Agent")
        mode = st.radio("运行模式", ["离线规则", "在线 API"], index=0, horizontal=True)
        offline = mode == "离线规则"
        agent_id = st.selectbox("当前客服", list(AGENTS.keys()), format_func=lambda k: f"{AGENTS[k]}（{k}）")
        agent = get_agent(offline)
        stats = agent.memory.stats(agent_id)
        st.divider()
        st.markdown(f"**记忆统计** · 共 {stats['total']} 条")
        if stats["by_type"]:
            chips = "".join(type_tag(k) for k, v in stats["by_type"].items())
            st.markdown(chips + f"&nbsp;<span style='color:#94a3b8;font-size:.78rem'>（{dict(stats['by_type'])}）</span>", unsafe_allow_html=True)
        else:
            st.caption("（暂无记忆）")
        if st.button("🔄 重置记忆库", width='stretch'):
            st.session_state["confirm_reset"] = True
        if st.session_state.get("confirm_reset"):
            st.warning("将清空全部记忆（演示数据可重新生成），确认？")
            c1, c2 = st.columns(2)
            with c1:
                if st.button("确认清空", width='stretch'):
                    agent.memory.close()
                    for suffix in ("", "-wal", "-shm"):
                        p = ROOT / "data" / ("workbench.db" + suffix)
                        if p.exists():
                            p.unlink()
                    st.cache_resource.clear()
                    st.session_state["confirm_reset"] = False
                    st.rerun()
            with c2:
                if st.button("取消", width='stretch'):
                    st.session_state["confirm_reset"] = False
                    st.rerun()
        st.markdown('<div class="sidebar-foot">DUT Hackathon S2 · 七牛云赛道<br>Challenge 04 · 反馈记忆 Agent</div>', unsafe_allow_html=True)
    return agent, agent_id


def render_workbench(agent, agent_id: str) -> None:
    st.markdown("### 工单处理")
    col_msg, col_btn = st.columns([4, 1])
    with col_msg:
        msg = st.text_area(
            "顾客消息",
            value=st.session_state.get("ticket_msg", ""),
            height=110,
            key="msg_input",
            help="输入完成后按 Ctrl+Enter 提交，再点「生成草稿」。",
        )
        st.caption("提示：输入后请按 **Ctrl+Enter** 提交文字。")
    with col_btn:
        st.write("")
        st.write("")
        if st.button("⚡ 生成草稿", type="primary", width='stretch'):
            if msg.strip():
                st.session_state["ticket_msg"] = msg
                st.session_state["ticket"] = agent.run_ticket(msg, agent_id=agent_id)
                st.rerun()

    st.caption("示例场景：")
    sample_cols = st.columns(len(SAMPLES))
    for col, (label, sample) in zip(sample_cols, SAMPLES.items()):
        with col:
            if st.button(label, width='stretch'):
                st.session_state["ticket_msg"] = sample
                st.session_state["ticket"] = agent.run_ticket(sample, agent_id=agent_id)
                st.rerun()

    ticket = st.session_state.get("ticket")
    if not ticket:
        st.markdown(card("使用说明", "<p style='color:#64748b;margin:0'>输入顾客消息（或点示例按钮）→ 生成草稿 → 满意点「一键采纳」，不满意点「编辑后采纳」让系统记住你的改法。</p>"), unsafe_allow_html=True)
        return

    st.divider()
    st.caption(f"本次实际读取的顾客消息：{st.session_state.get('ticket_msg', '')[:80]}")
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.markdown(f'<div class="stat-box"><div class="stat-label">意图</div><div class="stat-value">{intent_badge(ticket.intent)}</div></div>', unsafe_allow_html=True)
    with c2:
        st.markdown(f'<div class="stat-box"><div class="stat-label">参考记忆</div><div class="stat-value">{len(ticket.memories)} 条</div></div>', unsafe_allow_html=True)
    with c3:
        st.markdown(f'<div class="stat-box"><div class="stat-label">耗时</div><div class="stat-value">{ticket.latency_ms}ms</div></div>', unsafe_allow_html=True)
    with c4:
        st.markdown(f'<div class="stat-box"><div class="stat-label">约 token</div><div class="stat-value">{ticket.token_estimate}</div></div>', unsafe_allow_html=True)

    ctx = ticket.context
    order = ctx.get("order")
    if order:
        product = ctx.get("product", {})
        st.caption(f"工具上下文：订单 {order['order_id']}（{order['status']}，¥{order['amount']}） · 商品 {product.get('name', '-')}")

    st.markdown(card("回复草稿", f'<div class="draft-box">{ticket.draft}</div>'), unsafe_allow_html=True)

    memory_html = ""
    if ticket.memories:
        rows = []
        for m in ticket.memories:
            owner = "团队" if m.get("shared") else "个人"
            score = f"score {m.get('_score', 0):.2f} · {owner}"
            rows.append(f'<div class="memory-row">{type_tag(m["type"])}<span class="memory-content">{m["content"]}</span><span class="memory-meta">{score}</span></div>')
        memory_html = "".join(rows)
    else:
        memory_html = "<p style='color:#94a3b8;margin:0'>（本次未参考任何记忆）</p>"
    st.markdown(card("本次参考记忆", memory_html), unsafe_allow_html=True)

    v = ticket.verify
    chips = ""
    chips += f'<span class="chip chip-ok">✅ 应用 {len(v["applied"])} 条</span>'
    chips += f'<span class="chip chip-skip">⏭ 不适用 {len(v["skipped"])} 条</span>'
    chips += f'<span class="chip chip-miss">❌ 遗漏 {len(v["missed"])} 条</span>'
    taboo_text = "、".join(v["taboo_hit"]) if v["taboo_hit"] else "无"
    chips += f'<span class="chip chip-taboo">🚫 禁忌词：{taboo_text}</span>'
    miss_details = ""
    if v["missed"]:
        miss_details = "<ul style='margin:8px 0 0;padding-left:18px;color:#b91c1c;font-size:.85rem'>" + "".join(f"<li>{m['content']}（{m['reason']}）</li>" for m in v["missed"]) + "</ul>"
    st.markdown(card("校验报告", chips + miss_details), unsafe_allow_html=True)

    st.divider()
    c1, c2 = st.columns(2)
    with c1:
        if st.button("✅ 一键采纳（记忆强化）", type="primary", width='stretch'):
            applied_ids = [m["id"] for m in ticket.memories if m.get("content") in ticket.verify.get("applied", [])]
            st.session_state["pending_feedback"] = {
                "applied_ids": applied_ids,
                "learned_ids": [],
                "final_reply": ticket.draft,
                "intent": ticket.intent,
                "customer_msg": st.session_state.get("ticket_msg", ""),
                "draft": ticket.draft,
            }
            st.session_state.pop("ticket", None)
            st.toast("已采纳，请为本次回复评分 🎉")
            st.rerun()
    with c2:
        if st.button("✏️ 编辑后采纳", width='stretch'):
            st.session_state["editing"] = True
            st.session_state["edit_draft"] = ticket.draft
            st.rerun()

    if st.session_state.get("editing"):
        st.markdown("### 修改草稿")
        edited = st.text_area("修改后的最终回复", value=st.session_state.get("edit_draft", ""), height=140, help="这是系统要记住的「你的改法」，输入后按 Ctrl+Enter 提交。")
        if st.button("💾 保存并提炼记忆", type="primary"):
            if edited.strip() and edited != ticket.draft:
                fb = agent.on_feedback(
                    st.session_state.get("ticket_msg", ""),
                    ticket.draft,
                    edited,
                    agent_id=agent_id,
                    source_ticket="workbench",
                )
                new = fb["written"]["inserted"] + fb["written"]["updated"]
                if fb["candidates"]:
                    st.toast(f"已沉淀/更新 {len(new)} 条记忆 🎯")
                else:
                    st.warning("未提炼到新记忆：请确认你真的修改了草稿；在线模式请检查网络与模型是否可用。")
                st.session_state["pending_feedback"] = {
                    "applied_ids": [m["id"] for m in ticket.memories if m.get("content") in ticket.verify.get("applied", [])],
                    "learned_ids": new,
                    "final_reply": edited,
                    "intent": ticket.intent,
                    "customer_msg": st.session_state.get("ticket_msg", ""),
                    "draft": ticket.draft,
                }
                st.session_state.pop("ticket", None)
                st.session_state.pop("editing", None)
                st.rerun()
            else:
                st.warning("回复未变化或为空，未触发记忆提炼。")

    pending = st.session_state.get("pending_feedback")
    if pending:
        st.markdown("### 顾客评分")
        st.caption("评分决定本次记忆的强化程度：4-5 星强化、3 星轻微强化、1-2 星重点强化纠正内容并降低未被认可记忆的置信度。")
        rating = st.select_slider(
            "顾客对本次回复的评分",
            options=[1, 2, 3, 4, 5],
            value=5,
            format_func=lambda v: {1: "😞 1 星", 2: "🙁 2 星", 3: "😐 3 星", 4: "😊 4 星", 5: "🤩 5 星"}[v],
        )
        if st.button("提交评分", type="primary"):
            result = agent.on_rating(
                rating,
                agent_id=agent_id,
                applied_ids=pending.get("applied_ids", []),
                learned_ids=pending.get("learned_ids", []),
                intent=pending.get("intent", ""),
                customer_msg=pending.get("customer_msg", ""),
                draft=pending.get("draft", ""),
                final_reply=pending.get("final_reply", ""),
            )
            st.session_state.pop("pending_feedback", None)
            st.session_state["rating_result"] = result["effect"]
            st.rerun()
    if st.session_state.get("rating_result"):
        st.success(st.session_state.pop("rating_result"))


def render_memory_library(agent, agent_id: str) -> None:
    st.markdown("### 记忆库")
    rows = agent.memory.list_active(agent_id)
    if not rows:
        st.info("暂无记忆。在「客服工作台」编辑并采纳草稿后，记忆会沉淀在这里。")
        return
    df = pd.DataFrame(
        [
            {"ID": r["id"], "类型": r["type"], "归属": "团队" if r["shared"] else "个人", "内容": r["content"], "置信度": round(r["confidence"], 2), "版本": r["version"], "命中": r["hit_count"]}
            for r in rows
        ]
    )
    st.dataframe(df, width='stretch', hide_index=True)
    ids = {r["id"]: r["content"] for r in rows}
    mid = st.selectbox("选择要删除的记忆", list(ids.keys()), format_func=lambda i: f"#{i} {ids[i][:30]}...")
    if st.button("🗑 删除该记忆（软删除）"):
        agent.memory.delete(int(mid))
        st.toast(f"记忆 #{mid} 已标记为废弃")
        st.rerun()


def render_dashboard(agent, agent_id: str) -> None:
    st.markdown("### 记忆仪表盘")
    report_path = ROOT / "data" / "eval_report.json"
    if not report_path.exists():
        st.info("还没有评测数据。先运行 `python scripts/evaluate.py` 生成 data/eval_report.json。")
        return
    report = json.loads(report_path.read_text(encoding="utf-8"))
    m = report.get("metrics", {})
    st.markdown("**评测指标**（离线确定性评测）")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("R3-R5 人工介入率", f"{m.get('intervention_rate_r3_5', 0) * 100:.0f}%")
    c2.metric("口径一致性", f"{m.get('policy_consistency', 0) * 100:.0f}%")
    c3.metric("记忆准确使用率", f"{m.get('memory_accuracy', 0) * 100:.0f}%")
    c4.metric("额外 token/工单", int(m.get("extra_token_per_ticket", 0)))
    c5, c6, c7, c8 = st.columns(4)
    c5.metric("延迟增量", f"{m.get('latency_delta_ms', 0):.0f}ms")
    c6.metric("禁忌词识别率", f"{report.get('taboo_detect_rate', 0) * 100:.0f}%")
    c7.metric("记忆利用率", f"{m.get('memory_utilization', 0) * 100:.0f}%")
    base_rate = report.get("baseline_intervention_rate")
    c8.metric("对照组介入率", "—" if base_rate is None else f"{base_rate * 100:.0f}%")

    fb = agent.memory.feedback_stats(agent_id)
    confs = [m["confidence"] for m in agent.memory.list_active(agent_id)]
    avg_conf = round(sum(confs) / len(confs), 2) if confs else 0.0
    st.markdown("**顾客反馈**")
    f1, f2, f3 = st.columns(3)
    f1.metric("平均评分", f"{fb['avg_rating']} / 5" if fb["total"] else "暂无")
    f2.metric("评价次数", fb["total"])
    f3.metric("记忆平均置信度", f"{avg_conf:.2f}")
    if fb["distribution"]:
        dist_df = pd.DataFrame({"评分": list(fb["distribution"].keys()), "次数": list(fb["distribution"].values())}).sort_values("评分")
        st.bar_chart(dist_df.set_index("评分"))
    if fb["by_intent"]:
        st.caption("分场景平均评分：" + "、".join(f"{k} {v['avg']} 分（{v['count']} 次）" for k, v in fb["by_intent"].items()))

    records = report.get("records_a", [])
    if records:
        df = pd.DataFrame(
            [
                {
                    "轮次": r["round"],
                    "意图": r["intent"],
                    "注入记忆": r["memories_injected"],
                    "应用": r["applied"],
                    "遗漏": r["missed"],
                    "需修改": "是" if r["needed_edit"] else "否",
                    "token": r["token"],
                    "延迟ms": r["latency_ms"],
                    "记忆数": r["memory_count"],
                }
                for r in records
            ]
        )
        st.markdown("**逐轮明细**")
        st.dataframe(df, width='stretch', hide_index=True)
        st.markdown("**成本与记忆增长趋势**")
        chart = df[["轮次", "token", "延迟ms", "记忆数"]].set_index("轮次")
        st.line_chart(chart[["token", "记忆数"]])

    st.markdown("**实时记忆库**")
    stats = agent.memory.stats(agent_id)
    if stats["by_type"]:
        chips = "".join(type_tag(k) for k in stats["by_type"].keys())
        st.markdown(chips, unsafe_allow_html=True)
    rows = agent.memory.list_active(agent_id)
    if rows:
        live = pd.DataFrame(
            [
                {"ID": r["id"], "类型": r["type"], "归属": "团队" if r["shared"] else "个人", "内容": r["content"], "置信度": round(r["confidence"], 2), "版本": r["version"], "命中": r["hit_count"]}
                for r in rows
            ]
        )
        st.dataframe(live, width='stretch', hide_index=True)

    st.markdown("**学习报告**")
    st.caption("一键生成 Markdown 报告：记忆学习情况 + 顾客反馈汇总，可下载分享。")
    if st.button("📊 生成学习报告", type="primary"):
        data = build_report(agent.memory, agent_id)
        md = render_markdown(data)
        st.session_state["report_md"] = md
        st.session_state["report_name"] = f"学习报告_{data['generated_at'].replace(':', '-')}.md"
    if st.session_state.get("report_md"):
        st.download_button(
            "⬇️ 下载报告",
            st.session_state["report_md"],
            file_name=st.session_state["report_name"],
            mime="text/markdown",
        )
        with st.expander("报告预览"):
            st.markdown(st.session_state["report_md"])


def main() -> None:
    render_hero()
    agent, agent_id = render_sidebar()
    tab_work, tab_mem, tab_dash = st.tabs(["客服工作台", "记忆库", "记忆仪表盘"])
    with tab_work:
        render_workbench(agent, agent_id)
    with tab_mem:
        render_memory_library(agent, agent_id)
    with tab_dash:
        render_dashboard(agent, agent_id)


if __name__ == "__main__":
    main()
