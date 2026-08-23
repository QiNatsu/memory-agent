"""注入预算测试：MEMORY_TOKEN_BUDGET 必须真正生效，且禁忌词永不被截断。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import Settings, _as_int  # noqa: E402
from app.embeddings import Embedder  # noqa: E402
from app.llm import LLMClient  # noqa: E402
from app.memory import MemoryStore  # noqa: E402


def _store(tmp_path, budget: int):
    s = Settings.load()
    s.offline = True
    s.api_key = ""
    s.db_path = tmp_path / f"b{budget}.db"
    s.memory_token_budget = budget
    return MemoryStore(s, Embedder(s), LLMClient(s))


def _mems(n: int, score_desc: bool = True) -> list[dict]:
    out = []
    for i in range(n):
        out.append(
            {
                "id": i + 1,
                "type": "preference",
                "scope": "cs_style",
                "content": f"风格偏好第{i}条：" + "占位说明" * 6,
                "example": "",
                "_score": (n - i) / n if score_desc else 0.5,
            }
        )
    return out


def test_budget_truncates_low_score_memories(tmp_path):
    st = _store(tmp_path, budget=60)
    try:
        block = st.build_memory_block(_mems(10))
        assert block, "预算内应至少保留一条"
        # 高分条目优先保留，低分被丢
        assert "第0条" in block
        assert "第9条" not in block
    finally:
        st.close()


def test_generous_budget_keeps_everything(tmp_path):
    st = _store(tmp_path, budget=10000)
    try:
        block = st.build_memory_block(_mems(10))
        assert all(f"第{i}条" in block for i in range(10))
    finally:
        st.close()


def test_taboo_never_truncated(tmp_path):
    """安全项即使预算极小也必须完整注入。"""
    st = _store(tmp_path, budget=10)
    try:
        mems = _mems(8) + [
            {
                "id": 99,
                "type": "taboo",
                "scope": "cs_policy",
                "content": "禁用'请耐心等待'等敷衍话术",
                "example": "",
                "_score": 0.01,
            }
        ]
        block = st.build_memory_block(mems)
        assert "请耐心等待" in block
        assert "【禁忌词】" in block
    finally:
        st.close()


def test_zero_budget_disables_truncation(tmp_path):
    """预算设为 0 表示不限制（向后兼容旧行为）。"""
    st = _store(tmp_path, budget=0)
    try:
        block = st.build_memory_block(_mems(12))
        assert all(f"第{i}条" in block for i in range(12))
    finally:
        st.close()


def test_policy_section_still_rendered_after_truncation(tmp_path):
    st = _store(tmp_path, budget=200)
    try:
        mems = [
            {"id": 1, "type": "rule", "scope": "cs_policy", "content": "发货时效统一口径：'48小时内发出'",
             "example": "", "_score": 0.9},
            {"id": 2, "type": "preference", "scope": "cs_style", "content": "称呼用'亲'", "example": "", "_score": 0.8},
        ]
        block = st.build_memory_block(mems)
        assert "【团队业务口径】" in block
        assert "【客服个人风格】" in block
    finally:
        st.close()


# ---------------------------------------------------------------- 配置容错
@pytest.mark.parametrize("raw,expected", [("8", 8), ("", 4), ("abc", 4), ("-3", 4), ("0", 4), (" 6 ", 6)])
def test_as_int_tolerates_bad_env(monkeypatch, raw, expected):
    """.env 写错不应让程序崩在启动阶段。"""
    monkeypatch.setenv("MEMORY_TOP_K", raw)
    assert _as_int("MEMORY_TOP_K", 4) == expected


def test_settings_load_with_broken_env(monkeypatch):
    monkeypatch.setenv("MEMORY_TOP_K", "not-a-number")
    monkeypatch.setenv("MEMORY_TOKEN_BUDGET", "")
    s = Settings.load()
    assert s.top_k == 4
    assert s.memory_token_budget == 400
