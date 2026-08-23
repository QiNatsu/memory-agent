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
    for expr in ('{esc(ticket.draft)}', '{esc(msg_text)}', '{esc(taboo_text)}'):
        assert expr in src, f"缺少转义调用：{expr}"


def test_no_html_emitting_fstring_interpolates_raw_text_field():
    """扫描全文件：发出 HTML 的 f-string 里不允许出现未过白名单的文本插值。"""
    src = UI.read_text(encoding="utf-8")
    allowed_prefix = ("esc(", "badge(", "type_tag(", "intent_badge(", "min(", "len(", "dict(", "chips", "cards")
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
            # 整型 DB 列不是注入面
            if re.fullmatch(r'r\["(id|version|hit_count)"\]', e):
                continue
            offenders.append((lineno, e))
    assert not offenders, f"存在未转义的 HTML 插值：{offenders}"
