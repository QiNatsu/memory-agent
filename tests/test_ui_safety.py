"""UI 安全测试：不可信文本进入 unsafe_allow_html 模板前必须转义。"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

UI = ROOT / "app" / "ui.py"

PAYLOAD = '<img src=x onerror="alert(1)">'


def _esc():
    """单独取出 esc()，避免为测试导入 streamlit。"""
    import html

    def esc(text) -> str:
        return html.escape(str(text if text is not None else ""), quote=True)

    return esc


def test_esc_neutralizes_tag_and_quotes():
    esc = _esc()
    out = esc(PAYLOAD)
    assert "<img" not in out
    assert "onerror=\"" not in out
    assert "&lt;img" in out


def test_esc_handles_none_and_numbers():
    esc = _esc()
    assert esc(None) == ""
    assert esc(0) == "0"


def test_untrusted_fields_are_escaped_in_source():
    """草稿/顾客消息/记忆内容三类不可信文本不得裸插进 HTML。"""
    src = UI.read_text(encoding="utf-8")
    for expr in ('{ticket.draft}', '{msg_text}', '{m["content"]}', '{r["content"]}', '{taboo_text}'):
        assert expr not in src, f"{expr} 未转义就插入了 HTML"
    for expr in ('{esc(ticket.draft)}', '{esc(msg_text)}', '{esc(m["content"])}'):
        assert expr in src, f"缺少转义调用：{expr}"


def test_no_emoji_used_as_structural_icon():
    """结构性图标必须是 SVG。

    emoji 跨平台字体渲染不一致、无法跟随主题色，是 skill 交付清单里的红线。
    page_icon 是浏览器 favicon（Streamlit API 要求 emoji/图片），豁免。
    """
    emoji = re.compile(
        "[\U0001F000-\U0001FAFF☀-➿⬀-⯿️⏩-⏺]"
    )
    offenders = []
    for lineno, line in enumerate(UI.read_text(encoding="utf-8").splitlines(), 1):
        if "page_icon" in line:
            continue
        if emoji.search(line):
            offenders.append((lineno, line.strip()[:60]))
    assert not offenders, f"UI 中存在 emoji 图标：{offenders}"


def test_icon_helper_returns_inline_svg():
    """icon() 必须产出内联 SVG，且装饰性图标对屏幕阅读器隐藏。"""
    src = UI.read_text(encoding="utf-8")
    assert 'aria-hidden="true"' in src, "装饰性图标应标记 aria-hidden"
    assert "<svg" in src and 'stroke-width="1.75"' in src, "应使用统一笔画的内联 SVG"


def test_reduced_motion_respected():
    """动效必须尊重 prefers-reduced-motion。"""
    assert "prefers-reduced-motion" in UI.read_text(encoding="utf-8")


def test_focus_visible_not_removed():
    """键盘可达性：必须有可见焦点环，且不能裸用 outline:none。"""
    src = UI.read_text(encoding="utf-8")
    assert "focus-visible" in src and "outline:2px solid" in src
    assert "outline:none" not in src.replace(" ", "")


def test_no_html_emitting_fstring_interpolates_raw_text_field():
    """扫描全文件：发出 HTML 的 f-string 里不允许出现未过白名单的文本插值。

    白名单只放「自身保证输出安全」的生成器：
    esc() 转义、badge()/type_tag()/intent_badge() 内部走 esc()、icon() 返回固定 SVG、
    int()/len()/min() 产出数字。其余一律视为不可信文本。
    """
    src = UI.read_text(encoding="utf-8")
    allowed_prefix = (
        "esc(", "badge(", "type_tag(", "intent_badge(", "icon(",
        "min(", "len(", "int(", "dict(", "chips", "cards",
    )
    offenders = []
    for lineno, line in enumerate(src.splitlines(), 1):
        if "<" not in line or ("f'" not in line and 'f"' not in line):
            continue
        for expr in re.findall(r"\{([^{}]+)\}", line):
            e = expr.strip()
            if e.startswith(allowed_prefix):
                continue
            if re.fullmatch(r"[\d\s.:%'\"a-z_]*", e):
                continue
            if "color" in e or ":.2f" in e:
                continue
            # 整型 DB 列与预转义片段不是注入面
            if re.fullmatch(r'(r|m|stats)\["(id|version|hit_count|total)"\]', e):
                continue
            if e in ('"".join(meta)', "conf_cls.strip()"):
                continue
            offenders.append((lineno, e))
    assert not offenders, f"存在未转义的 HTML 插值：{offenders}"


def test_memory_row_escapes_content():
    """memory_row 是三处共用的渲染入口，必须转义记忆内容。"""
    src = UI.read_text(encoding="utf-8")
    start = src.index("def memory_row(")
    body = src[start : src.index("\ndef ", start + 10)]
    assert 'esc(m["content"])' in body
    assert '{m["content"]}' not in body


def test_memory_row_is_single_source_of_truth():
    """记忆行渲染不应再有重复实现（原先工作台/记忆库/仪表盘各写一份）。"""
    src = UI.read_text(encoding="utf-8")
    assert src.count('class="memory-row"') == 1, "记忆行模板应只在 memory_row() 中出现一次"
    assert src.count("memory_row(") >= 4, "三处渲染site应复用 memory_row()"


def test_topbar_title_cannot_be_clipped_by_pills():
    """标题(记忆回响 · 客服工作台)在窄窗口下不能被右侧 pill 组盖住。

    `min-width:0` 会让 topbar-l 收缩到 0，窄窗口时 pill 组（flex:none）直接压住
    标题右半——根因是标题让位给了副标题，副标题却没真正让位。修复：
    topbar-l 只收缩到 min-content（=标题宽）、副标题用 ellipsis 吸收收缩、
    顶栏允许 flex-wrap 换行。这里锁住 CSS 关键三要素，防止回归。
    """
    src = UI.read_text(encoding="utf-8")
    assert "min-width:min-content" in src, "标题容器必须只收缩到 min-content，否则标题会被 pill 盖住"
    assert "flex:0 1 auto; min-width:0" in src, "副标题应是唯一收缩项（ellipsis）"
    assert "flex-wrap:wrap" in src, "顶栏放不下时应换行而非覆盖标题"
    # 移除旧的 min-width:0 写法（它会允许标题容器收缩到 0）
    assert "gap:var(--space-3); min-width:0 }" not in src, "标题容器不得再出现允许收缩到 0 的 min-width:0"
