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
@import url('https://fonts.googleapis.com/css2?family=Fira+Code:wght@400;500;600;700&family=Fira+Sans:wght@300;400;500;600;700&display=swap');

/* Data-Dense Dashboard tokens：专业深蓝 + 蓝色 CTA，无渐变无毛玻璃。
   数据类文本统一走等宽（--font-mono），避免置信度/score 列宽度跳动。 */
:root {
  --color-primary:#0F172A; --color-on-primary:#FFFFFF;
  --color-secondary:#334155; --color-accent:#0369A1;
  --color-background:#F8FAFC; --color-foreground:#020617;
  --color-card:#FFFFFF; --color-muted:#E8ECF1; --color-muted-fg:#556274;
  --color-border:#E2E8F0; --color-destructive:#DC2626; --color-ring:#0369A1;
  --font-sans:"Fira Sans","HarmonyOS Sans SC","PingFang SC","Microsoft YaHei",sans-serif;
  --font-mono:"Fira Code","SFMono-Regular",Consolas,monospace;
  /* density 8/10：8-32px 栅格 */
  --space-1:4px; --space-2:8px; --space-3:12px; --space-4:16px; --space-6:24px; --space-8:32px;
  --radius-sm:4px; --radius:6px; --radius-lg:10px;
  --card-padding:12px; --table-row-height:36px; --header-height:56px;
  --shadow-sm:0 1px 2px rgba(2,6,23,.06); --shadow:0 1px 3px rgba(2,6,23,.10);
}
html, body, [class*="css"] { font-family:var(--font-sans); }
.stApp { background:var(--color-background); }
.block-container { max-width:1320px; padding-top:52px; padding-bottom:var(--space-8); }

/* 顶栏：从 26px 大 hero 压成一条 56px 状态栏，首屏留给数据 */
.topbar { display:flex; align-items:center; justify-content:space-between; gap:var(--space-4);
  min-height:var(--header-height); background:var(--color-primary); color:var(--color-on-primary);
  border-radius:var(--radius-lg); padding:var(--space-3) var(--space-4); margin-bottom:var(--space-4); }
/* 顶栏布局必须保证标题永远完整：左侧组只收缩到标题宽度以上（min-content），
   收缩压力全部由副标题（ellipsis）吸收；仍放不下时整根顶栏换行（flex-wrap），
   而不是让 pill 组盖住标题。旧版 topbar-l 用 min-width:0 允许收缩到 0，
   窄窗口下标题右半被 pill 覆盖（"客服工作台"被裁成"记忆回响 · 客服工"）。 */
.topbar { flex-wrap:wrap; }
.topbar-l { display:flex; align-items:center; gap:var(--space-3);
  flex:1 1 auto; min-width:min-content; }
.topbar h1 { margin:0; padding:0 !important; font-size:1.05rem; font-weight:600;
  letter-spacing:.2px; white-space:nowrap; flex:0 0 auto; line-height:1.35; }
.topbar h1 a, .topbar h1 span[data-testid] { display:none !important; }
.topbar .sub { color:#94A3B8; font-size:.8rem; white-space:nowrap; overflow:hidden;
  text-overflow:ellipsis; flex:0 1 auto; min-width:0; }
.topbar-r { display:flex; align-items:center; gap:var(--space-2); flex:0 0 auto; }
@media (max-width: 760px) { .topbar .sub { display:none; } }
.pill { display:inline-flex; align-items:center; gap:6px; padding:3px 10px; border-radius:999px;
  font-size:.75rem; font-weight:500; font-family:var(--font-mono);
  background:rgba(255,255,255,.10); border:1px solid rgba(255,255,255,.18); color:#E2E8F0; }
.pill .dot { width:7px; height:7px; border-radius:50%; flex:none; }

.card { background:var(--color-card); border:1px solid var(--color-border); border-radius:var(--radius-lg);
  padding:var(--card-padding) var(--space-4); margin-bottom:var(--space-3); box-shadow:var(--shadow-sm); }
.card-title { font-size:.8rem; font-weight:600; color:var(--color-secondary); margin-bottom:var(--space-3);
  display:flex; align-items:center; gap:6px; text-transform:uppercase; letter-spacing:.6px; }
.icon { width:15px; height:15px; flex:none; vertical-align:-2px; }

.chat { display:flex; flex-direction:column; gap:var(--space-3); }
.msg-row { display:flex; align-items:flex-start; gap:var(--space-2); }
.msg-row.customer { justify-content:flex-end; }
.avatar { width:26px; height:26px; border-radius:var(--radius-sm); flex:none; display:inline-flex;
  align-items:center; justify-content:center; border:1px solid var(--color-border); background:var(--color-muted); }
.avatar.a { background:var(--color-primary); border-color:var(--color-primary); }
.bubble { max-width:80%; padding:var(--space-2) var(--space-3); border-radius:var(--radius);
  line-height:1.65; font-size:.875rem; white-space:pre-wrap; word-break:break-word; }
.bubble.c { background:var(--color-muted); border:1px solid var(--color-border); color:var(--color-foreground); }
.bubble.a { background:var(--color-card); border:1px solid var(--color-border); color:var(--color-foreground); }

/* KPI：左侧 3px 语义色条代替满色块，密度更高 */
.stat { background:var(--color-card); border:1px solid var(--color-border); border-left:3px solid var(--color-accent);
  border-radius:var(--radius); padding:var(--space-2) var(--space-3); }
.stat .label { color:var(--color-muted-fg); font-size:.7rem; font-weight:500; text-transform:uppercase;
  letter-spacing:.5px; margin-bottom:2px; }
.stat .value { font-size:1.05rem; font-weight:600; color:var(--color-foreground);
  font-family:var(--font-mono); font-variant-numeric:tabular-nums; line-height:1.25; }

.badge { display:inline-block; padding:1px 7px; border-radius:var(--radius-sm); font-size:.7rem;
  font-weight:600; color:#fff; letter-spacing:.3px; }
.chip { display:inline-flex; align-items:center; gap:4px; padding:2px 8px; border-radius:var(--radius-sm);
  font-size:.75rem; font-weight:500; margin:2px 4px 2px 0; font-family:var(--font-mono); }
.chip-ok { background:#ECFDF5; color:#046C4E; border:1px solid #A7F3D0; }
.chip-skip { background:#F1F5F9; color:#475569; border:1px solid #E2E8F0; }
.chip-miss { background:#FEF2F2; color:#B91C1C; border:1px solid #FECACA; }
.chip-taboo { background:#FFF1F2; color:#BE123C; border:1px solid #FECDD3; }

/* 记忆行：36px 行高、hover 高亮，向数据表靠 */
.memory-row { display:flex; align-items:flex-start; gap:var(--space-2); padding:var(--space-2) var(--space-1);
  border-bottom:1px solid #F1F5F9; transition:background 150ms ease; }
.memory-row:last-child { border-bottom:none; }
.memory-row:hover { background:#F8FAFC; }
.mdot { width:3px; align-self:stretch; min-height:20px; border-radius:2px; flex:none; }
.memory-main { flex:1; min-width:0; }
.memory-content { color:var(--color-foreground); line-height:1.55; font-size:.85rem; }
.memory-meta { color:var(--color-muted-fg); font-size:.72rem; margin-top:3px; display:flex;
  gap:var(--space-3); flex-wrap:wrap; font-family:var(--font-mono); font-variant-numeric:tabular-nums; }
.confbar { height:3px; border-radius:2px; background:var(--color-muted); overflow:hidden; margin-top:var(--space-1); }
.confbar i { display:block; height:100%; border-radius:2px; background:var(--color-accent); }
.confbar i.warn { background:#B45309; }
.confbar i.low { background:var(--color-destructive); }

.stTabs [data-baseweb="tab-list"] { gap:var(--space-1); background:var(--color-card);
  border:1px solid var(--color-border); padding:var(--space-1); border-radius:var(--radius); }
.stTabs [data-baseweb="tab"] { border-radius:var(--radius-sm); padding:6px 14px; font-weight:500; font-size:.85rem; }
.stTabs [aria-selected="true"] { background:var(--color-primary); color:#fff !important; }
.stButton > button { border-radius:var(--radius); font-weight:500; font-size:.85rem;
  border:1px solid var(--color-border); box-shadow:none; transition:background 150ms ease,border-color 150ms ease; }
.stButton > button[kind="primary"] { background:var(--color-accent); border-color:var(--color-accent); color:#fff; }
.stButton > button[kind="primary"]:hover { background:#025986; border-color:#025986; }
.stButton > button:not([kind="primary"]):hover { background:var(--color-muted); border-color:#CBD5E1; }
/* 可见焦点环：键盘可达性，不移除 outline */
.stButton > button:focus-visible, .stTabs [data-baseweb="tab"]:focus-visible,
input:focus-visible, textarea:focus-visible { outline:2px solid var(--color-ring); outline-offset:2px; }
div[data-testid="stSidebar"] { background:var(--color-card); border-right:1px solid var(--color-border); }
div[data-testid="stSidebar"] .block-container { padding-top:var(--space-4); }
.sidebar-foot { margin-top:var(--space-4); padding-top:var(--space-3); border-top:1px solid var(--color-border);
  color:var(--color-muted-fg); font-size:.72rem; line-height:1.6; }
div[data-testid="stRadio"] > div { gap:var(--space-1); }
div[data-testid="stMetricValue"] { font-family:var(--font-mono); font-variant-numeric:tabular-nums; font-size:1.15rem; }
div[data-testid="stDataFrame"] { font-family:var(--font-mono); font-size:.8rem; }
@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after { transition-duration:.01ms !important; animation-duration:.01ms !important; }
}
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


# 内联 SVG 图标（Lucide 线性风格，统一 1.75 笔画 / 15px）。
# 不用 emoji：跨平台字体渲染不一致，且无法跟随主题色。
_ICON_PATHS = {
    "headset": '<path d="M3 14v-3a9 9 0 0118 0v3"/><path d="M21 14v3a3 3 0 01-3 3h-1v-6h1a3 3 0 013 3z"/><path d="M3 14v3a3 3 0 003 3h1v-6H6a3 3 0 00-3 3z"/>',
    "message": '<path d="M21 15a2 2 0 01-2 2H7l-4 4V5a2 2 0 012-2h14a2 2 0 012 2z"/>',
    "brain": '<path d="M12 5a3 3 0 00-3 3v1a3 3 0 000 6v1a3 3 0 003 3"/><path d="M12 5a3 3 0 013 3v1a3 3 0 010 6v1a3 3 0 01-3 3"/>',
    "shield": '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="M9 12l2 2 4-4"/>',
    "chart": '<path d="M3 3v18h18"/><path d="M7 15l4-4 3 3 5-6"/>',
    "database": '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5"/><path d="M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>',
    "check": '<path d="M20 6L9 17l-5-5"/>',
    "edit": '<path d="M11 4h-7a2 2 0 00-2 2v14a2 2 0 002 2h14a2 2 0 002-2v-7"/><path d="M18.5 2.5a2.1 2.1 0 013 3L12 15l-4 1 1-4z"/>',
    "trash": '<path d="M3 6h18"/><path d="M19 6l-1 14a2 2 0 01-2 2H8a2 2 0 01-2-2L5 6"/><path d="M10 11v6M14 11v6"/>',
    "bolt": '<path d="M13 2L3 14h8l-1 8 10-12h-8l1-8z"/>',
    "star": '<path d="M12 2l3.1 6.3 6.9 1-5 4.9 1.2 6.8L12 17.8 5.8 21l1.2-6.8-5-4.9 6.9-1z"/>',
    "refresh": '<path d="M3 12a9 9 0 019-9 9 9 0 016.7 3H21"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 01-9 9 9 9 0 01-6.7-3H3"/><path d="M3 21v-5h5"/>',
    "download": '<path d="M21 15v4a2 2 0 01-2 2H5a2 2 0 01-2-2v-4"/><path d="M7 10l5 5 5-5"/><path d="M12 15V3"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 16v-4M12 8h.01"/>',
    "user": '<path d="M20 21v-2a4 4 0 00-4-4H8a4 4 0 00-4 4v2"/><circle cx="12" cy="7" r="4"/>',
}


def icon(name: str, color: str = "currentColor", size: int = 15) -> str:
    """返回内联 SVG。装饰性图标标 aria-hidden，避免屏幕阅读器读出无意义内容。"""
    paths = _ICON_PATHS.get(name, _ICON_PATHS["info"])
    return (
        f'<svg class="icon" viewBox="0 0 24 24" width="{size}" height="{size}" fill="none" '
        f'stroke="{color}" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" '
        f'aria-hidden="true" focusable="false">{paths}</svg>'
    )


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


def render_topbar(agent_id: str = "", offline: bool = True, mem_total: int = 0) -> None:
    """56px 状态栏取代原 hero：首屏留给数据，同时常驻显示模式/客服/记忆规模。

    状态不只用颜色区分（离线灰 / 在线绿），同时带文字标签，满足 color-not-only。
    """
    mode_label = "离线规则" if offline else "在线 API"
    mode_color = "#94A3B8" if offline else "#22C55E"
    who = f"{AGENTS.get(agent_id, '—')}" if agent_id else "—"
    st.markdown(
        f"""
<div class="topbar">
  <div class="topbar-l">
    {icon("headset", "#FFFFFF", 20)}
    <h1>记忆回响 · 客服工作台</h1>
    <span class="sub">拟稿 → 采纳/编辑 → 评分 → 记忆沉淀</span>
  </div>
  <div class="topbar-r">
    <span class="pill"><span class="dot" style="background:{mode_color}"></span>{esc(mode_label)}</span>
    <span class="pill">{esc(who)}</span>
    <span class="pill">记忆 {int(mem_total)}</span>
  </div>
</div>
""",
        unsafe_allow_html=True,
    )


def render_sidebar() -> tuple:
    with st.sidebar:
        st.markdown(
            f'<div style="display:flex;align-items:center;gap:8px;margin-bottom:2px">'
            f'{icon("headset", "#0F172A", 18)}'
            f'<span style="font-size:.95rem;font-weight:600;color:#0F172A">记忆回响</span></div>',
            unsafe_allow_html=True,
        )
        st.caption("电商客服 · 反馈记忆 Agent")
        mode = st.radio("运行模式", ["离线规则", "在线 API"], index=0, horizontal=True)
        offline = mode == "离线规则"
        agent_id = st.selectbox("当前客服", list(AGENTS.keys()), format_func=lambda k: f"{AGENTS[k]}（{k}）")
        agent = get_agent(offline)
        stats = agent.memory.stats(agent_id)
        st.divider()
        st.markdown(
            f'<div class="card-title" style="margin-bottom:6px">{icon("database", "#334155")}'
            f'记忆库 · {stats["total"]} 条</div>',
            unsafe_allow_html=True,
        )
        if stats["by_type"]:
            rows = "".join(
                f'<div style="display:flex;justify-content:space-between;align-items:center;'
                f'padding:3px 0;font-size:.78rem">{type_tag(k)}'
                f'<span style="font-family:var(--font-mono);color:#556274">{v}</span></div>'
                for k, v in sorted(stats["by_type"].items(), key=lambda kv: -kv[1])
            )
            st.markdown(rows, unsafe_allow_html=True)
        else:
            st.caption("（暂无记忆）")
        st.divider()
        if st.button("重置记忆库", width='stretch', help="清空当前记忆库，演示数据可重新生成"):
            st.session_state["confirm_reset"] = True
        if st.session_state.get("confirm_reset"):
            st.warning("将清空全部记忆，此操作不可撤销。确认？")
            c1, c2 = st.columns(2)
            with c1:
                if st.button("确认清空", width='stretch', type="primary"):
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
        st.markdown(
            '<div class="sidebar-foot">DUT Hackathon S2 · 七牛云赛道<br>Challenge 04 · 反馈记忆 Agent</div>',
            unsafe_allow_html=True,
        )
    return agent, agent_id, offline, stats["total"]


def memory_row(m: dict, score: float | None = None, show_id: bool = False) -> str:
    """记忆行（工作台/记忆库/仪表盘共用一套渲染，避免三处样式漂移）。

    置信度用色带分三档并同时给出数值，不靠颜色单独表意。
    """
    tlabel, tcolor = TYPE_META.get(m["type"], (m["type"], "#64748B"))
    owner = "团队" if m.get("shared") else "个人"
    conf = float(m.get("confidence") or 0)
    conf_cls = "" if conf >= 0.8 else (" warn" if conf >= 0.6 else " low")
    meta = []
    if show_id:
        meta.append(f'<span>#{int(m["id"])}</span>')
    meta.append(f"<span>置信度 {conf:.2f}</span>")
    if score is not None:
        meta.append(f"<span>score {float(score):.2f}</span>")
    if m.get("version"):
        meta.append(f'<span>v{int(m["version"])}</span>')
    if m.get("hit_count") is not None:
        meta.append(f'<span>命中 {int(m["hit_count"])}</span>')
    meta.append(f"<span>{esc(owner)}</span>")
    return (
        f'<div class="memory-row">'
        f'<span class="mdot" style="background:{tcolor}"></span>'
        f'<div class="memory-main">'
        f'<div class="memory-content">{badge(tlabel, tcolor)}&nbsp;{esc(m["content"])}</div>'
        f'<div class="confbar"><i class="{conf_cls.strip()}" style="width:{min(100, int(conf * 100))}%"></i></div>'
        f'<div class="memory-meta">{"".join(meta)}</div>'
        f"</div></div>"
    )


def stat_tile(label: str, value_html: str, accent: str = "#0369A1") -> str:
    """KPI 卡片：左侧 3px 语义色条 + 等宽数字。"""
    return (
        f'<div class="stat" style="border-left-color:{accent}">'
        f'<div class="label">{esc(label)}</div><div class="value">{value_html}</div></div>'
    )


def render_rating(agent, agent_id: str) -> None:
    """顾客评分环节。

    必须在「无 ticket 时提前 return」之前调用：采纳/保存后会清掉 ticket，
    若放在 return 之后，评分入口永远不会渲染（原实现即如此）。
    """
    pending = st.session_state.get("pending_feedback")
    if pending:
        st.markdown(
            f'<div class="card-title" style="margin-top:12px">{icon("star", "#334155")}顾客评分</div>',
            unsafe_allow_html=True,
        )
        st.caption("评分决定记忆强化程度：4-5 星强化 · 3 星轻微强化 · 1-2 星重点强化纠正内容并降低未被认可记忆的置信度。")
        st.markdown(
            card(
                f'{icon("message", "#334155")}待评分的回复',
                f"<p style='margin:0;font-size:.85rem;line-height:1.65;color:#020617'>"
                f"{esc(pending.get('final_reply', ''))}</p>",
            ),
            unsafe_allow_html=True,
        )
        rating = st.select_slider(
            "顾客对本次回复的评分",
            options=[1, 2, 3, 4, 5],
            value=5,
            format_func=lambda v: f"{v} 星 · " + {1: "很差", 2: "较差", 3: "一般", 4: "满意", 5: "非常满意"}[v],
        )
        c1, c2 = st.columns([1, 3])
        with c1:
            if st.button("提交评分", type="primary", width='stretch'):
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
        with c2:
            st.write("")
            if st.button("跳过评分", help="不评分，本次不调整记忆置信度"):
                st.session_state.pop("pending_feedback", None)
                st.rerun()
    if st.session_state.get("rating_result"):
        st.success(st.session_state.pop("rating_result"))


def render_workbench(agent, agent_id: str) -> None:
    # 评分入口必须在提前 return 之前渲染
    render_rating(agent, agent_id)

    pending_sample = st.session_state.pop("pending_sample", None)
    if pending_sample:
        st.session_state["ticket_msg"] = pending_sample
        st.session_state["msg_input"] = pending_sample
        with st.spinner("生成中…"):
            st.session_state["ticket"] = agent.run_ticket(pending_sample, agent_id=agent_id)

    if "msg_input" not in st.session_state:
        st.session_state["msg_input"] = st.session_state.get("ticket_msg", "")
    if st.session_state.pop("input_warning", False):
        st.warning("请先输入顾客消息（输入后按 Ctrl+Enter 提交）。")

    col_msg, col_btn = st.columns([5, 1])
    with col_msg:
        msg = st.text_area(
            "顾客消息",
            height=88,
            key="msg_input",
            help="输入完成后按 Ctrl+Enter 提交，再点「生成草稿」。",
        )
    with col_btn:
        st.write("")
        st.write("")
        if st.button("生成草稿", type="primary", width='stretch'):
            if msg.strip():
                st.session_state["ticket_msg"] = msg
                with st.spinner("生成中…"):
                    st.session_state["ticket"] = agent.run_ticket(msg, agent_id=agent_id)
                st.rerun()
            else:
                st.session_state["input_warning"] = True
                st.session_state.pop("ticket", None)
                st.rerun()

    sample_cols = st.columns(len(SAMPLES) + 1)
    with sample_cols[0]:
        st.caption("示例场景")
    def queue_sample(sample_text: str) -> None:
        st.session_state["pending_sample"] = sample_text

    for col, (label, sample) in zip(sample_cols[1:], SAMPLES.items()):
        with col:
            st.button(label, width='stretch', on_click=queue_sample, args=(sample,))

    ticket = st.session_state.get("ticket")
    if not ticket:
        st.markdown(
            card(
                f'{icon("info", "#334155")}使用说明',
                "<p style='color:#556274;margin:0;font-size:.85rem;line-height:1.7'>"
                "输入顾客消息（或点示例场景）→ 生成草稿 → 满意点「一键采纳」，"
                "不满意点「编辑后采纳」让系统记住你的改法 → 最后给顾客评分。</p>",
            ),
            unsafe_allow_html=True,
        )
        return

    msg_text = st.session_state.get("ticket_msg", "")
    chat_html = (
        '<div class="chat">'
        f'<div class="msg-row customer"><div class="bubble c">{esc(msg_text)}</div>'
        f'<div class="avatar">{icon("user", "#334155", 14)}</div></div>'
        f'<div class="msg-row"><div class="avatar a">{icon("headset", "#FFFFFF", 14)}</div>'
        f'<div class="bubble a">{esc(ticket.draft)}</div></div>'
        "</div>"
    )
    st.markdown(card(f'{icon("message", "#334155")}对话', chat_html), unsafe_allow_html=True)

    _, intent_color = INTENT_META.get(ticket.intent, INTENT_META["general"])
    tok_note = "网关实测" if ticket.token_source == "api" else "字符估算"
    cols = st.columns(5)
    tiles = [
        ("意图", intent_badge(ticket.intent), intent_color),
        ("参考记忆", f"{len(ticket.memories)}", "#0369A1"),
        ("耗时", f"{ticket.latency_ms}<span style='font-size:.7rem;color:#556274'>ms</span>", "#0369A1"),
        ("token", f"{ticket.token_estimate}", "#0369A1"),
        ("模型调用", f"{ticket.llm_calls}", "#334155"),
    ]
    for col, (label, value, accent) in zip(cols, tiles):
        with col:
            st.markdown(stat_tile(label, value, accent), unsafe_allow_html=True)
    st.caption(f"token 来源：{tok_note}")

    ctx = ticket.context
    order = ctx.get("order")
    if order:
        product = ctx.get("product", {})
        st.caption(f"工具上下文：订单 {order['order_id']}（{order['status']}，¥{order['amount']}） · 商品 {product.get('name', '-')}")

    if ticket.memories:
        memory_html = "".join(memory_row(m, score=m.get("_score")) for m in ticket.memories)
    else:
        memory_html = "<p style='color:#556274;margin:0;font-size:.85rem'>本次未参考任何记忆。</p>"
    st.markdown(
        card(f'{icon("brain", "#334155")}本次参考记忆 · {len(ticket.memories)}', memory_html),
        unsafe_allow_html=True,
    )

    v = ticket.verify
    verifier = "模型校验" if v.get("verifier") == "llm" else "规则校验"
    # 每个 chip 都带文字标签，不靠颜色单独表意（color-not-only）
    chips = (
        f'<span class="chip chip-ok">{icon("check", "#046C4E", 12)}应用 {len(v["applied"])}</span>'
        f'<span class="chip chip-skip">不适用 {len(v["skipped"])}</span>'
        f'<span class="chip chip-miss">遗漏 {len(v["missed"])}</span>'
    )
    if v["taboo_hit"]:
        chips += (
            f'<span class="chip chip-taboo">{icon("shield", "#BE123C", 12)}'
            f'禁忌词命中：{esc("、".join(v["taboo_hit"]))}</span>'
        )
    else:
        chips += f'<span class="chip chip-ok">{icon("shield", "#046C4E", 12)}禁忌词 0</span>'
    miss_details = ""
    if v["missed"]:
        miss_details = (
            "<ul style='margin:8px 0 0;padding-left:16px;color:#B91C1C;font-size:.8rem;line-height:1.7'>"
            + "".join(
                f"<li>{esc(m.get('content'))}（{esc(m.get('reason', '未体现'))}）</li>"
                for m in v["missed"]
            )
            + "</ul>"
        )
    st.markdown(
        card(f'{icon("shield", "#334155")}校验报告 · {verifier}', chips + miss_details),
        unsafe_allow_html=True,
    )

    c1, c2 = st.columns(2)
    with c1:
        if st.button("一键采纳", type="primary", width='stretch', help="草稿可直接发送，记忆将在评分后强化"):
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
            st.toast("已采纳，请为本次回复评分")
            st.rerun()
    with c2:
        if st.button("编辑后采纳", width='stretch', help="修改草稿，系统会记住你的改法"):
            st.session_state["editing"] = True
            st.session_state["edit_draft"] = ticket.draft
            st.rerun()

    if st.session_state.get("editing"):
        st.markdown(
            f'<div class="card-title" style="margin-top:12px">{icon("edit", "#334155")}修改草稿</div>',
            unsafe_allow_html=True,
        )
        edited = st.text_area(
            "修改后的最终回复",
            value=st.session_state.get("edit_draft", ""),
            height=120,
            help="这是系统要记住的「你的改法」，输入后按 Ctrl+Enter 提交。",
        )
        if st.button("保存并提炼记忆", type="primary"):
            if edited.strip() and edited != ticket.draft:
                fb = agent.on_feedback(
                    st.session_state.get("ticket_msg", ""),
                    ticket.draft,
                    edited,
                    agent_id=agent_id,
                    source_ticket="workbench",
                )
                written = fb["written"]
                new = written["inserted"] + written["updated"] + written.get("forked", [])
                if fb["candidates"]:
                    st.toast(f"已沉淀/更新 {len(new)} 条记忆")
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


def render_memory_library(agent, agent_id: str) -> None:
    rows = agent.memory.list_active(agent_id)
    if not rows:
        st.info("暂无记忆。在「客服工作台」编辑并采纳草稿后，记忆会沉淀在这里。")
        return

    # 筛选：数据密集型界面应提供过滤（skill 反模式：dense + no filtering）
    f1, f2, f3 = st.columns([2, 2, 3])
    with f1:
        types = ["全部"] + sorted({r["type"] for r in rows})
        pick_type = st.selectbox("类型", types, format_func=lambda t: TYPE_META.get(t, (t, ""))[0] if t != "全部" else "全部")
    with f2:
        pick_owner = st.selectbox("归属", ["全部", "团队", "个人"])
    with f3:
        kw = st.text_input("搜索内容", placeholder="按关键词过滤记忆")

    view = rows
    if pick_type != "全部":
        view = [r for r in view if r["type"] == pick_type]
    if pick_owner != "全部":
        want = 1 if pick_owner == "团队" else 0
        view = [r for r in view if int(r["shared"]) == want]
    if kw.strip():
        view = [r for r in view if kw.strip() in r["content"]]

    st.markdown(
        f'<div class="card-title">{icon("database", "#334155")}'
        f'记忆库 · 显示 {len(view)} / {len(rows)} 条</div>',
        unsafe_allow_html=True,
    )
    if not view:
        st.markdown(
            card("", "<p style='color:#556274;margin:0;font-size:.85rem'>没有符合筛选条件的记忆，试试放宽条件。</p>"),
            unsafe_allow_html=True,
        )
        return
    st.markdown(
        '<div class="card">' + "".join(memory_row(r, show_id=True) for r in view) + "</div>",
        unsafe_allow_html=True,
    )

    ids = {r["id"]: r["content"] for r in view}
    d1, d2 = st.columns([3, 1])
    with d1:
        mid = st.selectbox("选择要删除的记忆", list(ids.keys()), format_func=lambda i: f"#{i} {ids[i][:40]}")
    with d2:
        st.write("")
        st.write("")
        if st.button("删除该记忆", width='stretch', help="软删除：标记为废弃，保留历史记录"):
            agent.memory.delete(int(mid))
            st.toast(f"记忆 #{mid} 已标记为废弃")
            st.rerun()


def render_dashboard(agent, agent_id: str) -> None:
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
            basis_label = "离线规则基线"
        else:
            st.success("**评测口径：真实模型评测**（在线 API）")
            basis_label = "在线真实模型"
        st.markdown(
            f'<div class="card-title">{icon("chart", "#334155")}评测指标 · {esc(basis_label)}</div>',
            unsafe_allow_html=True,
        )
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
            st.markdown(
                f'<div class="card-title">{icon("chart", "#334155")}逐轮明细</div>',
                unsafe_allow_html=True,
            )
            st.dataframe(df, width='stretch', hide_index=True, height=228)
            st.markdown(
                f'<div class="card-title">{icon("chart", "#334155")}成本与记忆增长趋势</div>',
                unsafe_allow_html=True,
            )
            chart = df[["轮次", "token", "记忆数"]].set_index("轮次")
            st.line_chart(chart, height=220)
    else:
        st.info("还没有评测数据。先运行 `python scripts/evaluate.py` 生成 data/eval_report.json。")

    fb = agent.memory.feedback_stats(agent_id)
    confs = [m["confidence"] for m in agent.memory.list_active(agent_id)]
    avg_conf = round(sum(confs) / len(confs), 2) if confs else 0.0
    st.markdown(
        f'<div class="card-title">{icon("star", "#334155")}顾客反馈</div>',
        unsafe_allow_html=True,
    )
    f1, f2, f3 = st.columns(3)
    f1.metric("平均评分", f"{fb['avg_rating']} / 5" if fb["total"] else "—")
    f2.metric("评价次数", fb["total"])
    f3.metric("记忆平均置信度", f"{avg_conf:.2f}" if confs else "—")
    if fb["distribution"]:
        dist_df = pd.DataFrame(
            {"评分": list(fb["distribution"].keys()), "次数": list(fb["distribution"].values())}
        ).sort_values("评分")
        st.bar_chart(dist_df.set_index("评分"), height=200)
    else:
        st.caption("暂无评分数据：在「客服工作台」完成一次回复并提交评分后显示。")
    if fb["by_intent"]:
        st.caption("分场景平均评分：" + "、".join(f"{k} {v['avg']} 分（{v['count']} 次）" for k, v in fb["by_intent"].items()))

    st.markdown(
        f'<div class="card-title">{icon("refresh", "#334155")}记忆维护</div>',
        unsafe_allow_html=True,
    )
    m1, m2 = st.columns([1, 3])
    with m1:
        if st.button("执行遗忘检查", width='stretch', help="30 天未使用且 0 命中的记忆进入待淘汰；待淘汰超过 7 天后废弃。"):
            if not hasattr(agent.memory, "run_forgetting_policy"):
                try:
                    agent.memory.close()
                except Exception:
                    pass
                st.cache_resource.clear()
                st.session_state["forgetting_result"] = {
                    "reloaded": True,
                    "scanned": 0,
                    "pending": 0,
                    "deprecated": 0,
                    "decayed": 0,
                    "skipped_taboo": 0,
                }
                st.rerun()
            st.session_state["forgetting_result"] = agent.memory.run_forgetting_policy()
            st.rerun()
    result = st.session_state.pop("forgetting_result", None)
    if result:
        if result.get("reloaded"):
            st.info("检测到旧版缓存，已刷新记忆模块。请再点击一次「执行遗忘检查」。")
        else:
            st.success(
                "遗忘检查完成：扫描 {scanned} 条，进入待淘汰 {pending} 条，废弃 {deprecated} 条，"
                "降权 {decayed} 条，跳过禁忌词 {skipped_taboo} 条。".format(**result)
            )

    st.markdown("**实时记忆库**")
    stats = agent.memory.stats(agent_id)
    if stats["by_type"]:
        chips = "".join(type_tag(k) for k in stats["by_type"].keys())
        st.markdown(chips, unsafe_allow_html=True)
    rows = agent.memory.list_active(agent_id)
    if rows:
        st.markdown(
            '<div class="card">' + "".join(memory_row(r, show_id=True) for r in rows) + "</div>",
            unsafe_allow_html=True,
        )

    st.markdown(
        f'<div class="card-title">{icon("download", "#334155")}学习报告</div>',
        unsafe_allow_html=True,
    )
    st.caption("生成 Markdown 报告：记忆学习情况 + 顾客反馈汇总，可下载分享。")
    if st.button("生成学习报告", type="primary"):
        data = build_report(agent.memory, agent_id, offline=agent.settings.offline)
        md = render_markdown(data)
        st.session_state["report_md"] = md
        st.session_state["report_name"] = f"学习报告_{data['generated_at'].replace(':', '-')}.md"
    if st.session_state.get("report_md"):
        st.download_button(
            "下载报告",
            st.session_state["report_md"],
            file_name=st.session_state["report_name"],
            mime="text/markdown",
        )
        with st.expander("报告预览"):
            st.markdown(st.session_state["report_md"])


def main() -> None:
    # 侧栏先渲染：顶栏要用它的模式/客服/记忆规模来显示实时状态
    agent, agent_id, offline, mem_total = render_sidebar()
    render_topbar(agent_id, offline, mem_total)
    tab_work, tab_mem, tab_dash = st.tabs(["客服工作台", "记忆库", "记忆仪表盘"])
    with tab_work:
        render_workbench(agent, agent_id)
    with tab_mem:
        render_memory_library(agent, agent_id)
    with tab_dash:
        render_dashboard(agent, agent_id)


if __name__ == "__main__":
    main()
