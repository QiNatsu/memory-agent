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

EXTRACT_PROMPT = """你是客服个性化偏好提炼器。根据「顾客咨询 + Agent 草稿 + 客服最终回复 + 现有记忆」提炼新的或需要更新的偏好。
要求：
1. 输出 JSON：{"memories":[...], "supersedes":[...]}；supersedes 填被本条新记忆取代的现有记忆 id（没有则空数组）；
2. memories 每个元素含 type/scope/content/confidence/shared/example；
3. type 只能是 preference / rule / workflow / taboo / fact 之一；
4. scope 只能是 cs_style / cs_policy / product:{商品ID} 之一；
5. content 必须是"可执行、可检查"的规则：说明什么场景下做什么/不做什么，不超过 80 字；避免"态度好一点"这类模糊表述；
6. 一条记忆只讲一条规则；明显应避免的说法单独输出一条 type=taboo；
7. 与现有记忆重复且无需变更的，不要重复输出；需要更新的，输出新版本并在 supersedes 中给出旧 id；
8. confidence：显式指令 0.9-1.0，编辑修正 0.7-0.9，单次示例 0.5-0.7；
9. example 记录修正前后对比（不含引号）；
10. 只输出 JSON，不要输出任何解释文字。"""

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

    def reinforce(self, ids: list[int], boost: float = 0.05) -> None:
        """采纳 = 正例：命中数 +1，置信度按 boost 上调。"""
        now = datetime.now().isoformat(timespec="seconds")
        for mid in ids or []:
            self._execute(
                "UPDATE memories SET hit_count=hit_count+1, confidence=MIN(confidence+?,1.0), last_used_at=? WHERE id=?",
                (boost, now, mid),
            )
        self._commit()

    def adjust_confidence(self, ids: list[int], delta: float) -> None:
        """按增量调整置信度（限制在 0.5-1.0）。"""
        for mid in ids or []:
            self._execute(
                "UPDATE memories SET confidence=MAX(0.5,MIN(1.0,confidence+?)) WHERE id=?",
                (delta, mid),
            )
        self._commit()

    # ------------------------------------------------------------- 顾客评分
    def apply_rating(self, rating: int, agent_id: str, applied_ids: list[int] | None = None,
                     learned_ids: list[int] | None = None, intent: str = "", customer_msg: str = "",
                     draft: str = "", final_reply: str = "", note: str = "") -> dict:
        """顾客评分决定记忆的存留与强度：
        - 4-5 星：满意 → 强化被应用的记忆；
        - 3 星：一般 → 轻微强化；
        - 1-2 星：不满意 → 本次纠正内容重点强化，被采纳回复对应的记忆降置信度。
        """
        rating = int(rating)
        applied = [int(i) for i in (applied_ids or []) if i]
        learned = [int(i) for i in (learned_ids or []) if i]
        if rating >= 4:
            self.reinforce(applied or learned, boost=0.05)
            self.adjust_confidence(learned, 0.02)
            effect = f"顾客满意（{rating} 星）：已强化本次应用/学习的记忆"
        elif rating == 3:
            self.reinforce(applied or learned, boost=0.02)
            effect = f"顾客评价一般（3 星）：轻微强化相关记忆"
        else:
            self.adjust_confidence(learned, 0.10)
            self.adjust_confidence(applied, -0.05)
            effect = f"顾客不满意（{rating} 星）：重点强化本次纠正内容，降低未被认可回复对应记忆的置信度"
        log_id = self.log_feedback(
            agent_id=agent_id, rating=rating, intent=intent, customer_msg=customer_msg,
            draft=draft, final_reply=final_reply, applied_ids=applied, learned_ids=learned, note=note,
        )
        return {"rating": rating, "effect": effect, "logged_id": log_id}

    def log_feedback(self, agent_id: str, rating: int, intent: str = "", customer_msg: str = "",
                     draft: str = "", final_reply: str = "", applied_ids: list | None = None,
                     learned_ids: list | None = None, note: str = "") -> int:
        now = datetime.now().isoformat(timespec="seconds")
        cur = self._execute(
            """INSERT INTO feedback_log
               (agent_id, rating, intent, customer_msg, draft, final_reply, applied_ids, learned_ids, note, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (agent_id, int(rating), intent, customer_msg, draft, final_reply,
             ",".join(str(i) for i in (applied_ids or [])), ",".join(str(i) for i in (learned_ids or [])), note, now),
        )
        self._commit()
        return int(cur.lastrowid)

    def feedback_stats(self, agent_id: str) -> dict:
        rows = self._execute("SELECT rating, intent FROM feedback_log WHERE agent_id=?", (agent_id,)).fetchall()
        total = len(rows)
        if total == 0:
            return {"total": 0, "avg_rating": 0.0, "distribution": {}, "by_intent": {}}
        dist: dict = {}
        by_intent: dict = {}
        for r in rows:
            dist[r["rating"]] = dist.get(r["rating"], 0) + 1
            bi = by_intent.setdefault(r["intent"] or "general", {"count": 0, "sum": 0})
            bi["count"] += 1
            bi["sum"] += int(r["rating"])
        avg = sum(int(r["rating"]) for r in rows) / total
        return {
            "total": total,
            "avg_rating": round(avg, 2),
            "distribution": dist,
            "by_intent": {k: {"count": v["count"], "avg": round(v["sum"] / v["count"], 2)} for k, v in by_intent.items()},
        }

    def feedback_recent(self, agent_id: str, limit: int = 20) -> list[dict]:
        rows = self._execute(
            "SELECT * FROM feedback_log WHERE agent_id=? ORDER BY id DESC LIMIT ?", (agent_id, limit)
        ).fetchall()
        return [dict(r) for r in rows]

    def mark_hit(self, ids: list[int]) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        for mid in ids or []:
            self._execute("UPDATE memories SET hit_count=hit_count+1, last_used_at=? WHERE id=?", (now, mid))
        self._commit()

    def delete(self, mid: int) -> None:
        """软删除：标记 deprecated，保留历史记录。"""
        self._execute("UPDATE memories SET status='deprecated' WHERE id=?", (mid,))
        self._commit()

    def deprecate_ids(self, ids: list) -> None:
        """批量软删除（用于提炼结果中 supersedes 指定的旧记忆）。"""
        ids = [int(i) for i in ids or [] if i]
        if not ids:
            return
        placeholders = ",".join("?" * len(ids))
        self._execute(f"UPDATE memories SET status='deprecated' WHERE id IN ({placeholders})", ids)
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
    @staticmethod
    def _fmt_memory_line(m: dict) -> str:
        line = f"- {m['content']}"
        if m.get("example"):
            line += f"（示例：{str(m['example'])[:160]}）"
        return line

    def build_memory_block(self, memories: list[dict]) -> str:
        style = [m for m in memories if m["scope"] == "cs_style"]
        policy = [m for m in memories if m["scope"] == "cs_policy" and m["type"] != "taboo"]
        taboo = [m for m in memories if m["type"] == "taboo"]
        product = [m for m in memories if m["scope"].startswith("product:")]
        lines: list[str] = []
        if style:
            lines.append("【客服个人风格】")
            lines += [self._fmt_memory_line(m) for m in style]
        if policy:
            lines.append("【团队业务口径】（必须遵守，全员一致）")
            lines += [self._fmt_memory_line(m) for m in policy]
        if product:
            lines.append("【产品专属口径】")
            lines += [self._fmt_memory_line(m) for m in product]
        if taboo:
            lines.append("【禁忌词】（草稿中禁止出现）")
            lines += [self._fmt_memory_line(m) for m in taboo]
        return "\n".join(lines)

    # ------------------------------------------------------------- 反馈提炼
    def extract_feedback(self, customer_msg: str, draft: str, final_reply: str, agent_id: str) -> dict:
        """提炼反馈 → 返回 {"candidates": [...], "supersedes": [id...]}。"""
        existing = [
            {"id": m["id"], "type": m["type"], "scope": m["scope"], "content": m["content"]}
            for m in self.list_active(agent_id)
        ]
        user = json.dumps(
            {
                "customer_msg": customer_msg,
                "draft": draft,
                "final_reply": final_reply,
                "existing_memories": existing,
            },
            ensure_ascii=False,
        )
        messages = [
            {"role": "system", "content": EXTRACT_PROMPT},
            {"role": "user", "content": user},
        ]
        try:
            data = self.llm.chat_json(messages, model=self.settings.extract_model, max_tokens=4000, temperature=0.2)
        except LLMError:
            return {"candidates": [], "supersedes": []}
        if isinstance(data, dict) and isinstance(data.get("memories"), list):
            return {"candidates": data["memories"], "supersedes": data.get("supersedes") or []}
        if isinstance(data, list):
            return {"candidates": data, "supersedes": []}
        return {"candidates": [], "supersedes": []}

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
