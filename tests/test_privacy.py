"""隐私脱敏：敏感信息不能进入长期记忆和候选池。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import Settings  # noqa: E402
from app.embeddings import Embedder  # noqa: E402
from app.llm import LLMClient  # noqa: E402
from app.memory import MemoryStore  # noqa: E402
from app.privacy import redact_candidate, redact_text  # noqa: E402
from app.report import build_report, render_markdown  # noqa: E402

AGENT = "agent_privacy"


@pytest.fixture()
def store(tmp_path):
    settings = Settings.load()
    settings.offline = True
    settings.api_key = ""
    settings.db_path = tmp_path / "privacy.db"
    st = MemoryStore(settings, Embedder(settings), LLMClient(settings))
    yield st
    st.close()


def _candidate(content: str, **kw) -> dict:
    base = {
        "type": "fact",
        "scope": "cs_policy",
        "content": content,
        "confidence": 0.8,
        "example": "",
        "shared": True,
    }
    base.update(kw)
    return base


def test_redact_text_masks_common_sensitive_fields():
    text = "顾客手机号13812345678，身份证110101199001011234，邮箱a@example.com，地址北京市朝阳区望京路88号，订单ORD-20260801。"

    result = redact_text(text)

    assert "13812345678" not in result.text
    assert "110101199001011234" not in result.text
    assert "a@example.com" not in result.text
    assert "北京市朝阳区望京路88号" not in result.text
    assert "ORD-20260801" not in result.text
    assert set(result.detected) == {"phone", "id_card", "email", "address", "order_id"}


def test_redact_text_does_not_treat_order_word_as_address():
    result = redact_text("发货口径：请根据订单号查询，不要承诺当天送达")

    assert result.text == "发货口径：请根据订单号查询，不要承诺当天送达"
    assert result.detected == []


def test_redact_candidate_cleans_content_example_and_source():
    cand, hits = redact_candidate(
        _candidate(
            "记住顾客电话13812345678，地址北京市朝阳区望京路88号",
            example="订单 ORD-20260801 联系 a@example.com",
            source_ticket="ORD-20260801",
        )
    )

    joined = cand["content"] + cand["example"] + cand["source_ticket"]
    assert "13812345678" not in joined
    assert "北京市朝阳区望京路88号" not in joined
    assert "a@example.com" not in joined
    assert "ORD-20260801" not in joined
    assert set(hits) == {"phone", "address", "email", "order_id"}


def test_submit_candidate_for_review_persists_redacted_content(store):
    result = store.submit_candidates_for_review(
        [_candidate("顾客手机号13812345678，要求以后都打这个电话")],
        AGENT,
        source_ticket="ticket_01",
    )

    pending = store.list_candidates("pending")[0]

    assert result["privacy_redactions"]
    assert "13812345678" not in pending["content"]
    assert "[手机号]" in pending["content"]
    assert pending["privacy_hits"] == "phone"


def test_add_candidates_persists_redaction_metadata(store):
    result = store.add_candidates(
        [_candidate("顾客订单 ORD-20260801 的特殊要求：不要放快递柜")],
        AGENT,
    )

    row = store.list_active(AGENT)[0]

    assert result["privacy_redactions"]
    assert "ORD-20260801" not in row["content"]
    assert "[订单号]" in row["content"]
    assert row["privacy_hits"] == "order_id"


def test_approved_candidate_keeps_redaction_metadata(store):
    cid = store.submit_candidates_for_review(
        [_candidate("顾客邮箱 a@example.com 用于售后通知")],
        AGENT,
    )["pending"][0]

    store.approve_candidate(cid)
    row = store.list_active(AGENT)[0]

    assert "a@example.com" not in row["content"]
    assert row["privacy_hits"] == "email"


def test_report_includes_privacy_summary(store):
    store.add_candidates([_candidate("顾客电话13812345678不要进入长期记忆")], AGENT)

    data = build_report(store, AGENT, offline=True)
    markdown = render_markdown(data)

    assert data["privacy"]["redacted_memory_count"] == 1
    assert data["privacy"]["by_type"] == {"phone": 1}
    assert "已脱敏记忆" in markdown
    assert "手机号" in markdown
