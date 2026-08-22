"""记忆模块：存储、检索、注入、反馈提炼（SQLite + 本地向量）。"""

from __future__ import annotations

import json
import threading
from datetime import datetime

import numpy as np

from .config import Settings
from .db import connect, init_db
from .embeddings import Embedder
from .llm import LLMClient, LLMError
from .textutil import cosine, normalize

EXTRACT_PROMPT = """你是客服个性化偏好提炼器。根据以下材料，提炼可复用的客服偏好与业务口径。
要求：
1. 输出 JSON，格式为 {"memories": [...]}，每个元素含 type/scope/content/confidence/shared；
2. type 只能是 preference（风格偏好）、rule（业务口径）、workflow（处理流程）、taboo（禁忌词）、fact（产品事实）之一；
3. scope 只能是 cs_style（个人风格）或 cs_policy（团队口径）或 product:{商品ID} 之一；
4. content 必须是可泛化规则，不超过 100 字；
5. 顾客的临时要求（改地址、本次优惠）不要提炼；
6. confidence：显式指令 0.9-1.0，编辑修正 0.7-0.9，采纳正例 0.5-0.7；
7. 若存在明显应避免的说法（如敷衍话术），单独输出一条 type=taboo 的记忆。"""

_TYPE_HINTS = {
    "taboo": ["禁用", "不要", "避免", "禁止"],
    "workflow": ["流程", "步骤", "先", "再"],
    "rule": ["口径", "统一", "必须", "一律"],
    "fact": ["不适用", "质保", "支持"],
}
_VALID_TYPES = {"preference", "rule", "workflow", "taboo", "fact"}
_VALID_SCOPES = ("cs_style", "cs_policy")


def normalize_candidate(cand: dict) -> dict:
    """在线模型输出的字段可能不规范：这里做兜底规范化。"""
    c = dict(cand)
    t = str(c.get("type", "")).lower()
    if t not in _VALID_TYPES:
        content = str(c.get("content", ""))
        t = next((k for k, words in _TYPE_HINTS.items() if any(w in content for w in words)), "preference")
        c["type"] = t
    scope = str(c.get("scope", ""))
    if scope not in _VALID_SCOPES and not scope.startswith("product:"):
        if t == "taboo" or c.get("shared") or "统一" in str(c.get("content", "")):
            c["scope"] = "cs_policy"
        else:
            c["scope"] = "cs_style"
    return c


class MemoryStore:
    def __init__(self, settings: Settings, embedder: Embedder, llm: LLMClient):
        self.settings = settings
        self.embedder = embedder
        self.llm = llm
        self._lock = threading.RLock()
        self.conn = connect(settings.db_path)
        init_db(self.conn)

    def close(self):
        with self._lock:
            self.conn.close()

    def _execute(self, sql: str, args=()):
        with self._lock:
            return self.conn.execute(sql, args)

    def _commit(self) -> None:
        with self._lock:
            self.conn.commit()

    # ------------------------------------------------------------- 写入
    def add_candidates(self, candidates: list[dict], agent_id: str) -> dict:
        inserted: list[int] = []
        updated: list[int] = []
        for cand in candidates or []:
            cand = normalize_candidate(cand)
            cand.setdefault("agent_id", agent_id)
            cand.setdefault("status", "active")
            cand.setdefault("shared", False)
            cand.setdefault("confidence", 0.8)
            existing = self._find_similar(cand, agent_id)
            if existing is None:
                inserted.append(self._insert(cand))
                keep_id = inserted[-1]
            else:
                keep_id = self._merge_or_version(existing, cand)
                updated.append(keep_id)
            self._deprecate_other_shipping_rules(cand, keep_id)
        self._commit()
        return {"inserted": inserted, "updated": updated}

    def _deprecate_other_shipping_rules(self, cand: dict, keep_id: int) -> None:
        """口径唯一：新增/更新发货时效规则时，废弃同场景下其它时效规则，避免模型两头参考。"""
        if cand.get("type") != "rule" or cand.get("scope") != "cs_policy":
            return
        content = str(cand.get("content", ""))
        if "发货时效" not in content and "小时内" not in content:
            return
        rows = self._execute(
            "SELECT id, content FROM memories WHERE status='active' AND scope=? AND type='rule' AND id!=?",
            (cand["scope"], keep_id),
        ).fetchall()
        kill = [r["id"] for r in rows if ("发货时效" in r["content"]) or ("小时内" in r["content"])]
        if kill:
            placeholders = ",".join("?" * len(kill))
            self._execute(f"UPDATE memories SET status='deprecated' WHERE id IN ({placeholders})", kill)

    def _find_similar(self, cand: dict, agent_id: str) -> dict | None:
        rows = self._active_rows(agent_id, scope=cand.get("scope"))
        if not rows:
            return None
        vec = self.embedder.embed_one(cand.get("content", ""))
        best, best_score = None, -1.0
        for row in rows:
            sim = self._embed_sim(row, vec)
            if sim > best_score:
                best, best_score = row, sim
        return best if best_score >= 0.85 else None

    def _insert(self, cand: dict) -> int:
        vec = self.embedder.embed_one(cand.get("content", ""))
        now = datetime.now().isoformat(timespec="seconds")
        cur = self._execute(
            """INSERT INTO memories
               (type, scope, content, example, agent_id, shared, embedding, embedding_dim,
                source_ticket, confidence, version, supersedes, status, hit_count, last_used_at, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                cand["type"],
                cand["scope"],
                cand["content"],
                cand.get("example", ""),
                cand["agent_id"],
                1 if cand.get("shared") else 0,
                vec.tobytes(),
                int(vec.size),
                cand.get("source_ticket", ""),
                float(cand.get("confidence", 0.8)),
                int(cand.get("version", 1)),
                cand.get("supersedes"),
                cand.get("status", "active"),
                0,
                "",
                now,
            ),
        )
        return int(cur.lastrowid)

    def _merge_or_version(self, existing: dict, cand: dict) -> int:
        """同 scope 相似条目：最新反馈胜出，原地更新并升版本（历史回滚留作后续迭代）。"""
        new_conf = max(float(existing.get("confidence", 0.8)), float(cand.get("confidence", 0.8)))
        self._execute(
            """UPDATE memories
               SET content=?, example=?, confidence=?, version=version+1, source_ticket=?
               WHERE id=?""",
            (cand["content"], cand.get("example") or existing.get("example"), new_conf, cand.get("source_ticket", ""), existing["id"]),
        )
        return int(existing["id"])

    def reinforce(self, ids: list[int]) -> None:
        """采纳 = 正例：命中数 +1，置信度小幅上调。"""
        now = datetime.now().isoformat(timespec="seconds")
        for mid in ids or []:
            self._execute(
                "UPDATE memories SET hit_count=hit_count+1, confidence=MIN(confidence+0.05,1.0), last_used_at=? WHERE id=?",
                (now, mid),
            )
        self._commit()

    def mark_hit(self, ids: list[int]) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        for mid in ids or []:
            self._execute("UPDATE memories SET hit_count=hit_count+1, last_used_at=? WHERE id=?", (now, mid))
        self._commit()

    def delete(self, mid: int) -> None:
        """软删除：标记 deprecated，保留历史记录。"""
        self._execute("UPDATE memories SET status='deprecated' WHERE id=?", (mid,))
        self._commit()

    # ------------------------------------------------------------- 检索
    def retrieve(self, query: str, agent_id: str, top_k: int | None = None, intent: str = "") -> list[dict]:
        top_k = top_k or self.settings.top_k
        rows = self._active_rows(agent_id)
        if not rows:
            return []
        qvec = self.embedder.embed_one(query)
        scored: list[dict] = []
        for row in rows:
            sim = self._embed_sim(row, qvec)
            scope_score = self._scope_match(row["scope"], intent)
            kw = self._keyword_overlap(query, row["content"])
            usage = min(1.0, (row.get("hit_count") or 0) / 5.0) * 0.5 + 0.5
            score = 0.5 * sim + 0.3 * scope_score + 0.1 * kw + 0.1 * usage
            item = dict(row)
            item.pop("embedding", None)
            item.pop("embedding_dim", None)
            item["_score"] = round(score, 4)
            scored.append(item)
        scored.sort(key=lambda r: r["_score"], reverse=True)
        taboo = [r for r in scored if r["type"] == "taboo"]
        others = [r for r in scored if r["type"] != "taboo"][:top_k]
        return others + taboo

    def _active_rows(self, agent_id: str, scope: str | None = None) -> list[dict]:
        sql = "SELECT * FROM memories WHERE status='active' AND (agent_id=? OR shared=1)"
        args: list = [agent_id]
        if scope:
            sql += " AND scope=?"
            args.append(scope)
        rows = self._execute(sql, args).fetchall()
        out = []
        for r in rows:
            item = dict(r)
            emb = item.get("embedding")
            item["embedding"] = np.frombuffer(emb, dtype=np.float32) if emb else None
            out.append(item)
        return out

    def _embed_sim(self, row: dict, vec: np.ndarray) -> float:
        return cosine(row.get("embedding"), vec)

    def _scope_match(self, scope: str, intent: str) -> float:
        if scope in ("cs_style", "cs_policy"):
            return 1.0
        if scope.startswith("product:"):
            pid = scope.split(":", 1)[1]
            return 1.0 if pid in (intent or "") else 0.3
        return 0.0

    @staticmethod
    def _keyword_overlap(query: str, content: str) -> float:
        q, c = normalize(query), normalize(content)
        if not q or not c:
            return 0.0
        hits = sum(1 for ch in set(c) if ch in q)
        return min(1.0, hits / max(1, len(set(c))))

    # ------------------------------------------------------------- 注入
    def build_memory_block(self, memories: list[dict]) -> str:
        style = [m for m in memories if m["scope"] == "cs_style"]
        policy = [m for m in memories if m["scope"] == "cs_policy" and m["type"] != "taboo"]
        taboo = [m for m in memories if m["type"] == "taboo"]
        product = [m for m in memories if m["scope"].startswith("product:")]
        lines: list[str] = []
        if style:
            lines.append("【客服个人风格】")
            lines += [f"- {m['content']}" for m in style]
        if policy:
            lines.append("【团队业务口径】（必须遵守，全员一致）")
            lines += [f"- {m['content']}" for m in policy]
        if product:
            lines.append("【产品专属口径】")
            lines += [f"- {m['content']}" for m in product]
        if taboo:
            lines.append("【禁忌词】（草稿中禁止出现）")
            lines += [f"- {m['content']}" for m in taboo]
        return "\n".join(lines)

    # ------------------------------------------------------------- 反馈提炼
    def extract_feedback(self, customer_msg: str, draft: str, final_reply: str, agent_id: str) -> list[dict]:
        user = json.dumps({"customer_msg": customer_msg, "draft": draft, "final_reply": final_reply}, ensure_ascii=False)
        messages = [
            {"role": "system", "content": EXTRACT_PROMPT},
            {"role": "user", "content": user},
        ]
        try:
            data = self.llm.chat_json(messages, model=self.settings.extract_model, max_tokens=2000, temperature=0.2)
        except LLMError:
            return []
        if isinstance(data, dict) and isinstance(data.get("memories"), list):
            return data["memories"]
        if isinstance(data, list):
            return data
        return []

    # ------------------------------------------------------------- 展示
    def list_active(self, agent_id: str) -> list[dict]:
        rows = self._execute(
            "SELECT id, type, scope, content, confidence, version, hit_count, shared FROM memories WHERE status='active' AND (agent_id=? OR shared=1) ORDER BY id",
            (agent_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def stats(self, agent_id: str) -> dict:
        rows = self.list_active(agent_id)
        by_type: dict[str, int] = {}
        for r in rows:
            by_type[r["type"]] = by_type.get(r["type"], 0) + 1
        return {"total": len(rows), "by_type": by_type}
