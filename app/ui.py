"""客服工作台 Web 界面（Streamlit）—— 现代产品风格。

运行：streamlit run app/ui.py
"""

from __future__ import annotations

import html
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
:root { --p:#4f7cff; --p2:#7b5cff; --ink:#1b2333; --sub:#8a94a6; --line:#e8ecf4; --card:rgba(255,255,255,.92); }
html, body, [class*="css"] { font-family:"Inter","HarmonyOS Sans SC","PingFang SC","Microsoft YaHei",sans-serif; }
.stApp { background:linear-gradient(160deg,#f7f9ff 0%,#eef3fb 55%,#f6f0ff 100%); }
.block-container { max-width:1180px; padding-top:1rem; padding-bottom:3rem; }
.hero { position:relative; overflow:hidden; background:linear-gradient(120deg,#4f7cff,#7b5cff 65%,#a45cff); color:#fff; border-radius:22px; padding:26px 32px; margin-bottom:20px; box-shadow:0 14px 34px rgba(96,110,255,.25); }
.hero::before, .hero::after { content:""; position:absolute; border-radius:50%; background:rgba(255,255,255,.14); }
.hero::before { width:190px; height:190px; right:-50px; top:-80px; }
.hero::after { width:120px; height:120px; right:120px; bottom:-70px; }
.hero h1 { margin:0; font-size:1.55rem; font-weight:800; letter-spacing:.4px; position:relative; }
.hero p { margin:8px 0 0; opacity:.94; font-size:.92rem; position:relative; }
.card { background:var(--card); border:1px solid var(--line); border-radius:18px; padding:18px 20px; margin-bottom:16px; box-shadow:0 6px 20px rgba(28,38,70,.07); backdrop-filter:blur(4px); }
.card-title { font-size:.95rem; font-weight:800; color:#2b3550; margin-bottom:12px; display:flex; align-items:center; gap:8px; }
.chat { display:flex; flex-direction:column; gap:14px; }
.msg-row { display:flex; align-items:flex-end; gap:8px; }
.msg-row.customer { justify-content:flex-end; }
.avatar { width:32px; height:32px; border-radius:50%; flex:none; display:inline-flex; align-items:center; justify-content:center; font-size:15px; box-shadow:0 2px 6px rgba(28,38,70,.12); }
.avatar.c { background:linear-gradient(135deg,#e9edff,#dbe3ff); }
.avatar.a { background:linear-gradient(135deg,#4f7cff,#7b5cff); }
.bubble { max-width:82%; padding:11px 16px; border-radius:18px; line-height:1.75; font-size:.95rem; white-space:pre-wrap; word-break:break-word; }
.bubble.c { background:linear-gradient(135deg,#eef2ff,#e7ecff); border:1px solid #dde5ff; border-bottom-right-radius:6px; color:#1b2333; }
.bubble.a { background:#fff; border:1px solid var(--line); border-bottom-left-radius:6px; color:#1e293b; box-shadow:0 3px 10px rgba(28,38,70,.06); }
.meta-caption { color:#9aa5b8; font-size:.78rem; margin:6px 2px 0; }
.stat { background:#fff; border:1px solid var(--line); border-radius:14px; padding:12px 14px; text-align:center; box-shadow:0 3px 10px rgba(28,38,70,.05); }
.stat .label { color:#8a94a6; font-size:.74rem; margin-bottom:3px; }
.stat .value { font-size:1.05rem; font-weight:800; color:#1b2333; }
.badge { display:inline-block; padding:3px 12px; border-radius:999px; font-size:.76rem; font-weight:700; color:#fff; }
.chip { display:inline-block; padding:3px 12px; border-radius:999px; font-size:.8rem; font-weight:600; margin:2px 4px 2px 0; }
.chip-ok { background:#ecfdf5; color:#059669; border:1px solid #a7f3d0; }
.chip-skip { background:#f1f5f9; color:#64748b; border:1px solid #e2e8f0; }
.chip-miss { background:#fef2f2; color:#dc2626; border:1px solid #fecaca; }
.chip-taboo { background:#fff1f2; color:#e11d48; border:1px solid #fecdd3; }
.memory-row { display:flex; align-items:flex-start; gap:10px; padding:10px 4px; border-bottom:1px dashed #eef2f8; }
.memory-row:last-child { border-bottom:none; }
.mdot { width:9px; height:9px; border-radius:50%; margin-top:7px; flex:none; }
.memory-main { flex:1; min-width:0; }
.memory-content { color:#263044; line-height:1.6; font-size:.9rem; }
.memory-meta { color:#9aa5b8; font-size:.75rem; margin-top:5px; display:flex; gap:10px; flex-wrap:wrap; }
.confbar { height:6px; border-radius:99px; background:#eef1f7; overflow:hidden; margin-top:6px; }
.confbar i { display:block; height:100%; border-radius:99px; background:linear-gradient(90deg,#4f7cff,#7b5cff); }
.stTabs [data-baseweb="tab-list"] { gap:8px; background:rgba(255,255,255,.85); padding:6px; border-radius:14px; box-shadow:0 3px 12px rgba(28,38,70,.06); }
.stTabs [data-baseweb="tab"] { border-radius:10px; padding:8px 18px; font-weight:600; }
.stTabs [aria-selected="true"] { background:linear-gradient(120deg,#4f7cff,#7b5cff); color:#fff !important; }
.stButton > button { border-radius:12px; font-weight:600; border:1px solid var(--line); box-shadow:0 2px 6px rgba(28,38,70,.06); }
.stButton > button[kind="primary"] { background:linear-gradient(120deg,#4f7cff,#7b5cff); border:none; color:#fff; }
.stButton > button:hover { transform:translateY(-1px); box-shadow:0 6px 14px rgba(79,124,255,.25); }
div[data-testid="stSidebar"] { background:rgba(255,255,255,.88); border-right:1px solid var(--line); }
.sidebar-foot { margin-top:20px; padding-top:12px; border-top:1px solid var(--line); color:#9aa5b8; font-size:.75rem; }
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
    "logistics": ("物流", "#4f7cff"),
    "refund": ("退换货", "#f59e0b"),
    "complaint": ("投诉", "#e11d48"),
    "product": ("产品", "#10b981"),
    "price": ("价格", "#8b5cf6"),
    "general": ("通用", "#64748b"),
}

TYPE_META = {
    "rule": ("口径", "#4f7cff"),
    "preference": ("风格", "#8b5cf6"),
    "taboo": ("禁忌", "#e11d48"),
    "workflow": ("流程", "#f59e0b"),
    "fact": ("事实", "#10b981"),
}


def esc(text) -> str:
    """转义后再插入 HTML。

    顾客消息、模型草稿、记忆内容都是不可信文本，直接拼进
    unsafe_allow_html 的模板会被当作标签执行（如 <img src=x onerror=...>）。
    """
    return html.escape(str(text if text is not None else ""), quote=True)


def badge(text: str, color: str) -> str:
    return f'<span class="badge" style="background:{color}">{esc(text)}</span>'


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
  <p>输入顾客消息 → 生成草稿 → 采纳或编辑 → 顾客评分 → 系统越用越懂你</p>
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
            chips = "".join(type_tag(k) for k in stats["by_type"].keys())
            st.markdown(chips + f"&nbsp;<span style='color:#9aa5b8;font-size:.78rem'>（{dict(stats['by_type'])}）</span>", unsafe_allow_html=True)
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
            height=100,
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
        st.markdown(
            card(
                "使用说明",
                "<p style='color:#8a94a6;margin:0'>输入顾客消息（或点示例按钮）→ 生成草稿 → 满意点「一键采纳」，不满意点「编辑后采纳」让系统记住你的改法 → 最后给顾客评分。</p>",
            ),
            unsafe_allow_html=True,
        )
        return

    st.divider()
    msg_text = st.session_state.get("ticket_msg", "")
    chat_html = (
        '<div class="chat">'
        f'<div class="msg-row customer"><div class="bubble c">{esc(msg_text)}</div><div class="avatar c">👤</div></div>'
        f'<div class="msg-row"><div class="avatar a">🎧</div><div class="bubble a">{esc(ticket.draft)}</div></div>'
        "</div>"
    )
    st.markdown(card("对话", chat_html), unsafe_allow_html=True)

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.markdown(f'<div class="stat"><div class="label">意图</div><div class="value">{intent_badge(ticket.intent)}</div></div>', unsafe_allow_html=True)
    with c2:
        st.markdown(f'<div class="stat"><div class="label">参考记忆</div><div class="value">{len(ticket.memories)} 条</div></div>', unsafe_allow_html=True)
    with c3:
        st.markdown(f'<div class="stat"><div class="label">耗时</div><div class="value">{ticket.latency_ms}ms</div></div>', unsafe_allow_html=True)
    with c4:
        st.markdown(f'<div class="stat"><div class="label">约 token</div><div class="value">{ticket.token_estimate}</div></div>', unsafe_allow_html=True)

    ctx = ticket.context
    order = ctx.get("order")
    if order:
        product = ctx.get("product", {})
        st.caption(f"工具上下文：订单 {order['order_id']}（{order['status']}，¥{order['amount']}） · 商品 {product.get('name', '-')}")

    memory_html = ""
    if ticket.memories:
        rows = []
        for m in ticket.memories:
            tlabel, tcolor = TYPE_META.get(m["type"], (m["type"], "#64748b"))
            owner = "团队" if m.get("shared") else "个人"
            score = m.get("_score", 0)
            conf = m.get("confidence", 0.8)
            rows.append(
                f'<div class="memory-row">'
                f'<span class="mdot" style="background:{tcolor}"></span>'
                f'<div class="memory-main"><div class="memory-content">{badge(tlabel, tcolor)}&nbsp;{esc(m["content"])}</div>'
                f'<div class="confbar"><i style="width:{min(100, int(conf * 100))}%"></i></div>'
                f'<div class="memory-meta"><span>置信度 {conf:.2f}</span><span>score {score:.2f}</span><span>{esc(owner)}</span></div>'
                f"</div></div>"
            )
        memory_html = "".join(rows)
    else:
        memory_html = "<p style='color:#9aa5b8;margin:0'>（本次未参考任何记忆）</p>"
    st.markdown(card("本次参考记忆", memory_html), unsafe_allow_html=True)

    v = ticket.verify
    chips = ""
    chips += f'<span class="chip chip-ok">✅ 应用 {len(v["applied"])} 条</span>'
    chips += f'<span class="chip chip-skip">⏭ 不适用 {len(v["skipped"])} 条</span>'
    chips += f'<span class="chip chip-miss">❌ 遗漏 {len(v["missed"])} 条</span>'
    taboo_text = "、".join(v["taboo_hit"]) if v["taboo_hit"] else "无"
    chips += f'<span class="chip chip-taboo">🚫 禁忌词：{esc(taboo_text)}</span>'
    miss_details = ""
    if v["missed"]:
        miss_details = (
            "<ul style='margin:8px 0 0;padding-left:18px;color:#b91c1c;font-size:.85rem'>"
            + "".join(
                f"<li>{esc(m.get('content'))}（{esc(m.get('reason', '未体现'))}）</li>"
                for m in v["missed"]
            )
            + "</ul>"
        )
    st.markdown(card("校验报告", chips + miss_details), unsafe_allow_html=True)

    st.divider()
    c1, c2 = st.columns(2)
    with c1:
        if st.button("✅ 一键采纳（记忆强化）", type="primary", width='stretch'):
            # 强化统一由评分环节触发（apply_rating），此处只登记待评分内容，避免双倍加权
            st.session_state["pending_feedback"] = {
                "applied_ids": ticket.applied_ids,
                "learned_ids": [],
                "final_reply": ticket.draft,
                "intent": ticket.intent,
                "customer_msg": msg_text,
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
        edited = st.text_area("修改后的最终回复", value=st.session_state.get("edit_draft", ""), height=120, help="这是系统要记住的「你的改法」，输入后按 Ctrl+Enter 提交。")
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
                    "applied_ids": ticket.applied_ids,
                    "learned_ids": new,
                    "final_reply": edited,
                    "intent": ticket.intent,
                    "customer_msg": msg_text,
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
    cards = []
    for r in rows:
        tlabel, tcolor = TYPE_META.get(r["type"], (r["type"], "#64748b"))
        owner = "团队" if r["shared"] else "个人"
        conf = r["confidence"]
        cards.append(
            f'<div class="memory-row">'
            f'<span class="mdot" style="background:{tcolor}"></span>'
            f'<div class="memory-main"><div class="memory-content">{badge(tlabel, tcolor)}&nbsp;{esc(r["content"])}</div>'
            f'<div class="confbar"><i style="width:{min(100, int(conf * 100))}%"></i></div>'
            f'<div class="memory-meta"><span>#{r["id"]}</span><span>置信度 {conf:.2f}</span><span>版本 v{r["version"]}</span><span>命中 {r["hit_count"]}</span><span>{esc(owner)}</span></div>'
            f"</div></div>"
        )
    st.markdown('<div class="card">' + "".join(cards) + "</div>", unsafe_allow_html=True)
    ids = {r["id"]: r["content"] for r in rows}
    mid = st.selectbox("选择要删除的记忆", list(ids.keys()), format_func=lambda i: f"#{i} {ids[i][:30]}...")
    if st.button("🗑 删除该记忆（软删除）"):
        agent.memory.delete(int(mid))
        st.toast(f"记忆 #{mid} 已标记为废弃")
        st.rerun()


def render_dashboard(agent, agent_id: str) -> None:
    st.markdown("### 记忆仪表盘")
    report_path = ROOT / "data" / "eval_report.json"
    if report_path.exists():
        report = json.loads(report_path.read_text(encoding="utf-8"))
        m = report.get("metrics", {})

        def as_pct(key: str) -> str:
            v = m.get(key)
            return "—" if v is None else f"{v * 100:.0f}%"

        def as_num(key: str, unit: str = "") -> str:
            v = m.get(key)
            return "—" if v is None else f"{v:.0f}{unit}"

        if report.get("basis") == "rule_baseline":
            st.warning(
                "**评测口径：离线规则基线**　草稿与校验均由 `app/llm.py` 内置规则生成，"
                "指标反映记忆存取链路是否连通，**不代表真实模型能力**。"
                "模型能力请运行 `python scripts/evaluate.py --online`。"
            )
            st.markdown("**评测指标**（离线规则基线）")
        else:
            st.success("**评测口径：真实模型评测**（在线 API）")
            st.markdown("**评测指标**（在线真实模型）")
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("R3-R5 人工介入率", as_pct("intervention_rate_r3_5"))
        c2.metric("口径一致性", as_pct("policy_consistency"))
        c3.metric("记忆准确使用率", as_pct("memory_accuracy"))
        c4.metric("额外 token/工单", as_num("extra_token_per_ticket"),
                  help="需要开记忆/关记忆对照组才能计算；显示「—」表示本次未跑对照组。")
        c5, c6, c7, c8 = st.columns(4)
        c5.metric("延迟增量", as_num("latency_delta_ms", "ms"))
        c6.metric("禁忌词识别率",
                  "—" if report.get("taboo_detect_rate") is None else f"{report['taboo_detect_rate'] * 100:.0f}%")
        c7.metric("记忆利用率", as_pct("memory_utilization"),
                  help=f"本轮沉淀 {m.get('learned_total', 0)} 条；无沉淀时显示「—」而非 100%。")
        base_rate = report.get("baseline_intervention_rate")
        c8.metric("对照组介入率", "—" if base_rate is None else f"{base_rate * 100:.0f}%")
        st.caption(
            f"token 来源：{'网关真实 usage' if m.get('token_source') == 'api' else '字符数估算'}"
            f"　·　「—」表示该指标本次不适用，不是 0 也不是满分"
        )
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
            chart = df[["轮次", "token", "记忆数"]].set_index("轮次")
            st.line_chart(chart)
    else:
        st.info("还没有评测数据。先运行 `python scripts/evaluate.py` 生成 data/eval_report.json。")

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

    st.markdown("**实时记忆库**")
    stats = agent.memory.stats(agent_id)
    if stats["by_type"]:
        chips = "".join(type_tag(k) for k in stats["by_type"].keys())
        st.markdown(chips, unsafe_allow_html=True)
    rows = agent.memory.list_active(agent_id)
    if rows:
        cards = []
        for r in rows:
            tlabel, tcolor = TYPE_META.get(r["type"], (r["type"], "#64748b"))
            owner = "团队" if r["shared"] else "个人"
            conf = r["confidence"]
            cards.append(
                f'<div class="memory-row">'
                f'<span class="mdot" style="background:{tcolor}"></span>'
                f'<div class="memory-main"><div class="memory-content">{badge(tlabel, tcolor)}&nbsp;{esc(r["content"])}</div>'
                f'<div class="confbar"><i style="width:{min(100, int(conf * 100))}%"></i></div>'
                f'<div class="memory-meta"><span>#{r["id"]}</span><span>置信度 {conf:.2f}</span><span>版本 v{r["version"]}</span><span>命中 {r["hit_count"]}</span><span>{esc(owner)}</span></div>'
                f"</div></div>"
            )
        st.markdown('<div class="card">' + "".join(cards) + "</div>", unsafe_allow_html=True)

    st.markdown("**学习报告**")
    st.caption("一键生成 Markdown 报告：记忆学习情况 + 顾客反馈汇总，可下载分享。")
    if st.button("📊 生成学习报告", type="primary"):
        data = build_report(agent.memory, agent_id, offline=agent.settings.offline)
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
