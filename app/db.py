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
  privacy_hits TEXT,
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

CREATE TABLE IF NOT EXISTS sessions (
  session_id TEXT PRIMARY KEY,
  agent_id TEXT NOT NULL,
  customer_id TEXT DEFAULT '',
  title TEXT DEFAULT '',
  status TEXT DEFAULT 'active',
  order_id TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sessions_agent ON sessions(agent_id, updated_at);

CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id TEXT NOT NULL,
  role TEXT NOT NULL,
  content TEXT NOT NULL,
  intent TEXT,
  order_id TEXT,
  created_at TEXT NOT NULL,
  FOREIGN KEY(session_id) REFERENCES sessions(session_id)
);
CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, id);

CREATE TABLE IF NOT EXISTS memory_candidates (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  type TEXT NOT NULL,
  scope TEXT NOT NULL,
  content TEXT NOT NULL,
  example TEXT,
  agent_id TEXT NOT NULL,
  shared INTEGER DEFAULT 0,
  source_ticket TEXT,
  confidence REAL DEFAULT 0.8,
  supersedes_ids TEXT,
  status TEXT DEFAULT 'pending',
  reviewer_id TEXT,
  review_note TEXT,
  memory_ids TEXT,
  privacy_hits TEXT,
  created_at TEXT NOT NULL,
  reviewed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_memory_candidates_status ON memory_candidates(status, created_at);
CREATE INDEX IF NOT EXISTS idx_memory_candidates_agent ON memory_candidates(agent_id, status);

CREATE TABLE IF NOT EXISTS memory_refusals (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  memory_id INTEGER NOT NULL,
  agent_id TEXT NOT NULL,
  intent TEXT,
  customer_msg TEXT,
  reason TEXT,
  created_at TEXT NOT NULL,
  FOREIGN KEY(memory_id) REFERENCES memories(id)
);
CREATE INDEX IF NOT EXISTS idx_memory_refusals_memory ON memory_refusals(memory_id, agent_id, intent);
CREATE INDEX IF NOT EXISTS idx_memory_refusals_agent ON memory_refusals(agent_id, created_at);

CREATE TABLE IF NOT EXISTS memory_versions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  memory_id INTEGER NOT NULL,
  version INTEGER NOT NULL,
  type TEXT NOT NULL,
  scope TEXT NOT NULL,
  content TEXT NOT NULL,
  example TEXT,
  agent_id TEXT NOT NULL,
  shared INTEGER DEFAULT 0,
  source_ticket TEXT,
  confidence REAL DEFAULT 0.8,
  supersedes INTEGER,
  status TEXT DEFAULT 'active',
  hit_count INTEGER DEFAULT 0,
  last_used_at TEXT,
  status_changed_at TEXT,
  original_created_at TEXT,
  privacy_hits TEXT,
  snapshot_reason TEXT,
  actor_id TEXT,
  created_at TEXT NOT NULL,
  FOREIGN KEY(memory_id) REFERENCES memories(id)
);
CREATE INDEX IF NOT EXISTS idx_memory_versions_memory ON memory_versions(memory_id, version);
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
    if "privacy_hits" not in columns:
        conn.execute("ALTER TABLE memories ADD COLUMN privacy_hits TEXT")
    candidate_columns = {row[1] for row in conn.execute("PRAGMA table_info(memory_candidates)").fetchall()}
    if candidate_columns and "privacy_hits" not in candidate_columns:
        conn.execute("ALTER TABLE memory_candidates ADD COLUMN privacy_hits TEXT")
    version_columns = {row[1] for row in conn.execute("PRAGMA table_info(memory_versions)").fetchall()}
    if version_columns and "privacy_hits" not in version_columns:
        conn.execute("ALTER TABLE memory_versions ADD COLUMN privacy_hits TEXT")
    session_columns = {row[1] for row in conn.execute("PRAGMA table_info(sessions)").fetchall()}
    if session_columns and "order_id" not in session_columns:
        conn.execute("ALTER TABLE sessions ADD COLUMN order_id TEXT")
    conn.commit()
