"""客服工作台 Web 界面（Streamlit）。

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

st.set_page_config(page_title="记忆回响 · 客服工作台", page_icon="🎧", layout="wide")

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


@st.cache_resource
def get_agent(offline: bool):
    settings = Settings.load()
    settings.offline = offline
    settings.db_path = ROOT / "data" / "workbench.db"
    return build_agent(settings)


def memory_card(memories: list) -> None:
    if not memories:
        st.caption("（本次未参考任何记忆）")
        return
    for m in memories:
        owner = "团队" if m.get("shared") else "个人"
        st.markdown(
            f"- `[{m['type']}]` {m['content']}  "
            f"<span style='color:#888;font-size:0.85em'>（score {m.get('_score', 0):.2f} · {owner}）</span>",
            unsafe_allow_html=True,
        )


def render_workbench(agent, agent_id: str) -> None:
    st.subheader("工单处理")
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
        if st.button("⚡ 生成草稿", type="primary", use_container_width=True):
            if msg.strip():
                st.session_state["ticket_msg"] = msg
                st.session_state["ticket"] = agent.run_ticket(msg, agent_id=agent_id)
                st.rerun()

    st.caption("示例场景：")
    sample_cols = st.columns(len(SAMPLES))
    for col, (label, sample) in zip(sample_cols, SAMPLES.items()):
        with col:
            if st.button(label, use_container_width=True):
                st.session_state["ticket_msg"] = sample
                st.session_state["ticket"] = agent.run_ticket(sample, agent_id=agent_id)
                st.rerun()

    ticket = st.session_state.get("ticket")
    if not ticket:
        st.info("输入顾客消息后生成回复草稿。")
        return

    st.divider()
    st.caption(f"本次实际读取的顾客消息：{st.session_state.get('ticket_msg', '')[:60]}……")
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("意图", {"logistics": "物流", "refund": "退换货", "complaint": "投诉", "product": "产品", "price": "价格", "general": "通用"}.get(ticket.intent, ticket.intent))
    m2.metric("参考记忆", len(ticket.memories))
    m3.metric("耗时", f"{ticket.latency_ms}ms")
    m4.metric("约 token", ticket.token_estimate)

    ctx = ticket.context
    order = ctx.get("order")
    if order:
        st.caption(f"工具上下文：订单 {order['order_id']}（{order['status']}，¥{order['amount']}） · 商品 {ctx.get('product', {}).get('name', '-')}")

    st.markdown("**回复草稿**")
    st.code(ticket.draft, language=None)

    st.markdown("**本次参考记忆**")
    memory_card(ticket.memories)

    v = ticket.verify
    st.markdown("**校验报告**")
    st.write(f"✅ 应用 {len(v['applied'])} 条 · ⏭ 不适用 {len(v['skipped'])} 条 · ❌ 遗漏 {len(v['missed'])} 条 · 🚫 禁忌词 {v['taboo_hit'] or '无'}")
    if v["missed"]:
        for item in v["missed"]:
            st.warning(f"未应用：{item['content']}（{item['reason']}）")

    st.divider()
    c1, c2 = st.columns(2)
    with c1:
        if st.button("✅ 一键采纳（记忆强化）", use_container_width=True):
            agent.adopt(ticket, agent_id=agent_id)
            st.session_state.pop("ticket", None)
            st.success("已采纳，命中记忆已强化。")
            st.rerun()
    with c2:
        if st.button("✏️ 编辑后采纳", use_container_width=True):
            st.session_state["editing"] = True
            st.session_state["edit_draft"] = ticket.draft
            st.rerun()

    if st.session_state.get("editing"):
        edited = st.text_area("修改后的最终回复", value=st.session_state.get("edit_draft", ""), height=140)
        if st.button("保存并提炼记忆", type="primary"):
            if edited.strip() and edited != ticket.draft:
                fb = agent.on_feedback(
                    st.session_state.get("ticket_msg", ""),
                    ticket.draft,
                    edited,
                    agent_id=agent_id,
                    source_ticket="workbench",
                )
                new = fb["written"]["inserted"] + fb["written"]["updated"]
                st.success(f"已沉淀/更新 {len(new)} 条记忆：{len(fb['candidates'])} 个候选")
                st.session_state.pop("ticket", None)
                st.session_state.pop("editing", None)
                st.rerun()
            else:
                st.warning("回复未变化或为空，未触发记忆提炼。")


def render_memory_library(agent, agent_id: str) -> None:
    st.subheader("记忆库")
    rows = agent.memory.list_active(agent_id)
    if not rows:
        st.info("暂无记忆。")
        return
    df = [
        {
            "ID": r["id"],
            "类型": r["type"],
            "归属": "团队" if r["shared"] else "个人",
            "内容": r["content"],
            "置信度": round(r["confidence"], 2),
            "版本": r["version"],
            "命中": r["hit_count"],
        }
        for r in rows
    ]
    st.dataframe(df, use_container_width=True, hide_index=True)

    ids = {r["id"]: r["content"] for r in rows}
    mid = st.selectbox("选择要删除的记忆", list(ids.keys()), format_func=lambda i: f"#{i} {ids[i][:30]}...")
    if st.button("🗑 删除该记忆（软删除）"):
        agent.memory.delete(int(mid))
        st.success(f"记忆 #{mid} 已标记为废弃。")
        st.rerun()


def render_dashboard(agent, agent_id: str) -> None:
    st.subheader("记忆仪表盘")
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
    c7.metric("最终记忆数", int(m.get("final_memory_count", 0)))
    base_rate = report.get("baseline_intervention_rate")
    c8.metric("对照组介入率", "—" if base_rate is None else f"{base_rate * 100:.0f}%")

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
        st.dataframe(df, use_container_width=True, hide_index=True)
        st.markdown("**成本与记忆增长趋势**")
        chart = df[["轮次", "token", "延迟ms", "记忆数"]].set_index("轮次")
        st.line_chart(chart[["token", "记忆数"]])
        st.caption("token 为每轮估算；记忆数为该轮结束后记忆库规模。")

    st.markdown("**实时记忆库**")
    stats = agent.memory.stats(agent_id)
    st.write(stats["by_type"] or "（空）")
    rows = agent.memory.list_active(agent_id)
    if rows:
        live = pd.DataFrame(
            [
                {"ID": r["id"], "类型": r["type"], "归属": "团队" if r["shared"] else "个人", "内容": r["content"], "置信度": round(r["confidence"], 2), "版本": r["version"], "命中": r["hit_count"]}
                for r in rows
            ]
        )
        st.dataframe(live, use_container_width=True, hide_index=True)


def render_sidebar() -> tuple:
    with st.sidebar:
        st.title("🎧 记忆回响")
        st.caption("电商客服 · 反馈记忆 Agent")
        mode = st.radio("运行模式", ["离线规则", "在线 API"], index=0)
        offline = mode == "离线规则"
        agent_id = st.selectbox("当前客服", list(AGENTS.keys()), format_func=lambda k: f"{AGENTS[k]}（{k}）")
        agent = get_agent(offline)
        stats = agent.memory.stats(agent_id)
        st.divider()
        st.markdown(f"**记忆统计**：共 {stats['total']} 条")
        st.write(stats["by_type"] or "（空）")
        if st.button("🔄 重置记忆库", use_container_width=True):
            st.session_state["confirm_reset"] = True
        if st.session_state.get("confirm_reset"):
            st.warning("将清空全部记忆（演示数据可重新生成），确认？")
            c1, c2 = st.columns(2)
            with c1:
                if st.button("确认清空"):
                    agent.memory.close()
                    for suffix in ("", "-wal", "-shm"):
                        p = ROOT / "data" / ("workbench.db" + suffix)
                        if p.exists():
                            p.unlink()
                    st.cache_resource.clear()
                    st.session_state["confirm_reset"] = False
                    st.rerun()
            with c2:
                if st.button("取消"):
                    st.session_state["confirm_reset"] = False
                    st.rerun()
    return agent, agent_id


def main() -> None:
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
