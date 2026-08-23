"""UI 交互回归：用 Streamlit AppTest 真跑脚本，覆盖源码扫描测不到的运行时行为。

这里锁住一个真实缺陷：评分入口曾位于「无 ticket 时提前 return」之后，
而采纳会清掉 ticket，导致评分环节永远无法渲染。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

pytest.importorskip("streamlit", reason="需要 streamlit 才能跑 UI 交互测试")
from streamlit.testing.v1 import AppTest  # noqa: E402

UI = str(ROOT / "app" / "ui.py")
TEACH = "亲，不好意思让您久等了～您的订单将在48小时内发出，请留意物流更新哦。"


def _app() -> AppTest:
    return AppTest.from_file(UI, default_timeout=120).run()


def _click(at: AppTest, label: str) -> AppTest:
    matches = [b for b in at.button if b.label == label]
    assert matches, f"找不到按钮「{label}」，现有：{[b.label for b in at.button]}"
    return matches[0].click().run()


def _md(at: AppTest) -> str:
    return "\n".join(m.value for m in at.markdown)


def test_app_loads_without_exception():
    at = _app()
    assert not at.exception, [e.value for e in at.exception]
    assert len(at.tabs) == 3


def test_generate_draft_renders_memory_and_verify_cards():
    at = _click(_app(), "物流催单")
    assert not at.exception, [e.value for e in at.exception]
    md = _md(at)
    assert "本次参考记忆" in md
    assert "校验报告" in md
    assert 'class="stat"' in md, "KPI 卡片未渲染"


def test_rating_step_is_reachable_after_adopt():
    """核心回归：采纳会清掉 ticket，评分入口必须仍然可达。"""
    at = _click(_click(_app(), "物流催单"), "一键采纳")
    assert not at.exception, [e.value for e in at.exception]
    assert at.select_slider, "采纳后评分滑块未出现（评分环节不可达）"
    assert [b.label for b in at.button][:2] == ["提交评分", "跳过评分"]


def test_submit_rating_reports_effect():
    at = _click(_click(_app(), "物流催单"), "一键采纳")
    at.select_slider[0].set_value(5).run()
    at = _click(at, "提交评分")
    assert not at.exception, [e.value for e in at.exception]
    msgs = [s.value for s in at.success]
    assert msgs and "强化" in msgs[0]


def test_low_rating_reports_downgrade_effect():
    at = _click(_click(_app(), "物流催单"), "一键采纳")
    at.select_slider[0].set_value(1).run()
    at = _click(at, "提交评分")
    assert not at.exception, [e.value for e in at.exception]
    msgs = [s.value for s in at.success]
    assert msgs and "置信度" in msgs[0]


def test_skip_rating_clears_pending():
    at = _click(_click(_app(), "物流催单"), "一键采纳")
    at = _click(at, "跳过评分")
    assert not at.exception, [e.value for e in at.exception]
    assert not at.select_slider, "跳过评分后不应仍显示滑块"


def test_edit_then_save_extracts_memory_and_asks_rating():
    at = _click(_click(_app(), "物流催单"), "编辑后采纳")
    assert not at.exception, [e.value for e in at.exception]
    at.text_area[-1].set_value(TEACH).run()
    at = _click(at, "保存并提炼记忆")
    assert not at.exception, [e.value for e in at.exception]
    assert at.select_slider, "保存后应进入评分环节"


def test_memory_library_has_filters():
    """数据密集界面必须提供过滤（skill 反模式：dense + no filtering）。"""
    at = _click(_app(), "物流催单")
    at = _click(at, "编辑后采纳")
    at.text_area[-1].set_value(TEACH).run()
    at = _click(at, "保存并提炼记忆")
    # 类型 / 归属两个筛选下拉 + 侧栏客服选择
    assert len(at.selectbox) >= 3, f"记忆库缺少筛选控件，实际 {len(at.selectbox)}"
    assert not at.exception, [e.value for e in at.exception]


def test_topbar_shows_live_status():
    md = _md(_app())
    assert 'class="topbar"' in md, "顶栏未渲染"
    assert "离线规则" in md, "顶栏应显示当前运行模式"
    # 状态不能只靠颜色：必须有文字标签
    assert "记忆 " in md


def test_no_hero_gradient_block_remains():
    """A 方案：hero 已压成 56px 状态栏，不应再有大块渐变横幅。"""
    md = _md(_app())
    assert 'class="hero"' not in md
