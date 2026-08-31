"""多轮会话测试：会话持久化、消息顺序、订单号跨轮复用。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import build_agent  # noqa: E402
from app.config import Settings  # noqa: E402
from app.db import connect, init_db  # noqa: E402
from app.session import SessionStore, extract_order_id  # noqa: E402


@pytest.fixture()
def session_store(tmp_path):
    conn = connect(tmp_path / "session.db")
    init_db(conn)
    store = SessionStore(conn)
    yield store
    conn.close()


def test_extract_order_id():
    assert extract_order_id("订单号 ORD-20260801，帮我查一下") == "ORD-20260801"
    assert extract_order_id("我的快递到哪了") == ""


def test_create_session_and_append_messages(session_store):
    sid = session_store.create_session("agent_t", customer_id="C001")
    session_store.append_message(sid, "user", "我的快递到哪了？订单号 ORD-20260801")
    session_store.append_message(sid, "assistant", "已为您查询。", intent="logistics")

    session = session_store.get_session(sid)
    messages = session_store.list_messages(sid)

    assert session is not None
    assert session["agent_id"] == "agent_t"
    assert session["customer_id"] == "C001"
    assert session["order_id"] == "ORD-20260801"
    assert session["title"].startswith("我的快递")
    assert [m["role"] for m in messages] == ["user", "assistant"]


def test_resolve_order_id_from_previous_turn(session_store):
    sid = session_store.create_session("agent_t")
    session_store.append_message(sid, "user", "我的快递到哪了？")
    assert session_store.resolve_order_id(sid, "ORD-20260801") == "ORD-20260801"
    session_store.append_message(sid, "user", "ORD-20260801")
    assert session_store.resolve_order_id(sid, "还有多久到？") == "ORD-20260801"


def test_prune_empty_sessions_keeps_sessions_with_messages(session_store):
    empty = session_store.create_session("agent_t")
    keep_empty = session_store.create_session("agent_t")
    with_msg = session_store.create_session("agent_t")
    session_store.append_message(with_msg, "user", "我的快递到哪了？")

    deleted = session_store.prune_empty_sessions("agent_t", keep_session_id=keep_empty)
    left = {s["session_id"] for s in session_store.list_sessions("agent_t")}

    assert deleted == 1
    assert empty not in left
    assert keep_empty in left
    assert with_msg in left


def test_delete_session_removes_messages(session_store):
    sid = session_store.create_session("agent_t")
    session_store.append_message(sid, "user", "我的快递到哪了？")
    session_store.append_message(sid, "assistant", "已为您查询。")

    assert session_store.delete_session(sid) is True

    assert session_store.get_session(sid) is None
    assert session_store.list_messages(sid) == []


def test_run_message_keeps_conversation_and_reuses_order(tmp_path):
    settings = Settings.load()
    settings.offline = True
    settings.api_key = ""
    settings.db_path = tmp_path / "agent.db"
    settings.data_dir = tmp_path / "data"
    agent = build_agent(settings)
    try:
        first = agent.run_message("我的快递到哪了？", agent_id="agent_t")
        second = agent.run_message("ORD-20260801", agent_id="agent_t", session_id=first.session_id)
        third = agent.run_message("现在到哪了？", agent_id="agent_t", session_id=first.session_id)

        assert first.session_id
        assert second.context["order"]["order_id"] == "ORD-20260801"
        assert third.context["order"]["order_id"] == "ORD-20260801"
        assert len(third.messages) == 6
    finally:
        agent.memory.close()


def test_run_message_uses_previous_question_when_customer_only_sends_order(tmp_path):
    settings = Settings.load()
    settings.offline = True
    settings.api_key = ""
    settings.db_path = tmp_path / "agent-intent.db"
    settings.data_dir = tmp_path / "data"
    agent = build_agent(settings)
    try:
        first = agent.run_message("我的快递到哪了？", agent_id="agent_t")
        second = agent.run_message("ORD-20260801", agent_id="agent_t", session_id=first.session_id)

        assert first.intent == "logistics"
        assert "订单号" in first.draft
        assert second.intent == "logistics"
        assert second.context["order"]["order_id"] == "ORD-20260801"
    finally:
        agent.memory.close()
