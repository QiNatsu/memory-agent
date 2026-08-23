"""SQLite 初始化与连接管理。"""

from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS memories (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  type TEXT NOT NULL,
  scope TEXT NOT NULL,
  content TEXT NOT NULL,
  example TEXT,
  agent_id TEXT NOT NULL,
  shared INTEGER DEFAULT 0,
  embedding BLOB,
  embedding_dim INTEGER,
  source_ticket TEXT,
  confidence REAL DEFAULT 0.8,
  version INTEGER DEFAULT 1,
  supersedes INTEGER,
  status TEXT DEFAULT 'active',
  hit_count INTEGER DEFAULT 0,
  last_used_at TEXT,
  status_changed_at TEXT,
  created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_memories_scope ON memories(scope, status);
CREATE INDEX IF NOT EXISTS idx_memories_agent ON memories(agent_id, status);

CREATE TABLE IF NOT EXISTS feedback_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  agent_id TEXT NOT NULL,
  rating INTEGER,
  intent TEXT,
  customer_msg TEXT,
  draft TEXT,
  final_reply TEXT,
  applied_ids TEXT,
  learned_ids TEXT,
  note TEXT,
  created_at TEXT
);
"""


def connect(db_path: Path) -> sqlite3.Connection:
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    # Streamlit 会在不同线程重跑脚本：允许连接跨线程使用
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(memories)").fetchall()}
    if "status_changed_at" not in columns:
        conn.execute("ALTER TABLE memories ADD COLUMN status_changed_at TEXT")
    conn.commit()
