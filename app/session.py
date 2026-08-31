"""多轮会话存储：保存会话、消息与可跨轮复用的临时上下文。"""

from __future__ import annotations

import re
import sqlite3
import uuid
from datetime import datetime


ORDER_RE = re.compile(r"(ORD-\d+)")


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def extract_order_id(text: str | None) -> str:
    match = ORDER_RE.search(text or "")
    return match.group(1) if match else ""


class SessionStore:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def create_session(self, agent_id: str, customer_id: str = "", session_id: str | None = None) -> str:
        sid = session_id or uuid.uuid4().hex[:12]
        ts = now_iso()
        self.conn.execute(
            """
            INSERT INTO sessions(session_id, agent_id, customer_id, title, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'active', ?, ?)
            """,
            (sid, agent_id, customer_id, "新会话", ts, ts),
        )
        self.conn.commit()
        return sid

    def get_session(self, session_id: str) -> dict | None:
        row = self.conn.execute("SELECT * FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
        return dict(row) if row else None

    def list_sessions(self, agent_id: str, limit: int = 30) -> list[dict]:
        rows = self.conn.execute(
            """
            SELECT s.*, COUNT(m.id) AS message_count
            FROM sessions s
            LEFT JOIN messages m ON m.session_id = s.session_id
            WHERE s.agent_id = ? AND s.status = 'active'
            GROUP BY s.session_id
            ORDER BY s.updated_at DESC
            LIMIT ?
            """,
            (agent_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    def prune_empty_sessions(self, agent_id: str, keep_session_id: str = "") -> int:
        cur = self.conn.execute(
            """
            DELETE FROM sessions
            WHERE agent_id = ?
              AND session_id != ?
              AND NOT EXISTS (
                SELECT 1 FROM messages WHERE messages.session_id = sessions.session_id
              )
            """,
            (agent_id, keep_session_id),
        )
        self.conn.commit()
        return int(cur.rowcount or 0)

    def delete_session(self, session_id: str) -> bool:
        with self.conn:
            self.conn.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
            cur = self.conn.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))
        return bool(cur.rowcount)

    def append_message(
        self,
        session_id: str,
        role: str,
        content: str,
        intent: str = "",
        order_id: str | None = None,
    ) -> int:
        ts = now_iso()
        resolved_order_id = order_id or extract_order_id(content)
        self.conn.execute(
            """
            INSERT INTO messages(session_id, role, content, intent, order_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (session_id, role, content, intent, resolved_order_id, ts),
        )
        updates = ["updated_at = ?"]
        params: list[str] = [ts]
        if resolved_order_id:
            updates.append("order_id = COALESCE(NULLIF(order_id, ''), ?)")
            params.append(resolved_order_id)
        title = self._title_from(content)
        if role == "user" and title:
            updates.append("title = CASE WHEN title = '新会话' OR title = '' THEN ? ELSE title END")
            params.append(title)
        params.append(session_id)
        self.conn.execute(f"UPDATE sessions SET {', '.join(updates)} WHERE session_id = ?", params)
        self.conn.commit()
        row = self.conn.execute("SELECT last_insert_rowid()").fetchone()
        return int(row[0])

    def list_messages(self, session_id: str, limit: int = 50) -> list[dict]:
        rows = self.conn.execute(
            """
            SELECT * FROM messages
            WHERE session_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (session_id, limit),
        ).fetchall()
        return [dict(r) for r in reversed(rows)]

    def resolve_order_id(self, session_id: str, customer_msg: str, explicit_order_id: str | None = None) -> str | None:
        if explicit_order_id:
            return explicit_order_id
        from_msg = extract_order_id(customer_msg)
        if from_msg:
            return from_msg
        row = self.conn.execute("SELECT order_id FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
        if row and row["order_id"]:
            return row["order_id"]
        row = self.conn.execute(
            """
            SELECT order_id FROM messages
            WHERE session_id = ? AND order_id IS NOT NULL AND order_id != ''
            ORDER BY id DESC
            LIMIT 1
            """,
            (session_id,),
        ).fetchone()
        return row["order_id"] if row else None

    def ensure_session(self, agent_id: str, session_id: str | None = None, customer_id: str = "") -> str:
        if session_id and self.get_session(session_id):
            return session_id
        return self.create_session(agent_id, customer_id=customer_id, session_id=session_id)

    @staticmethod
    def _title_from(content: str) -> str:
        compact = " ".join((content or "").split())
        return compact[:24]
