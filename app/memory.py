"""记忆模块：存储、检索、注入、反馈提炼（SQLite + 本地向量）。"""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timedelta

import numpy as np

from .config import Settings
from .db import connect, init_db
from .embeddings import Embedder
from .llm import LLMClient, LLMError
from .privacy import redact_candidate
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

log = logging.getLogger(__name__)

# 记忆内容 → 适用意图。用于把 scope 打分从常数变成真实的相关性信号。
_INTENT_KEYWORDS: dict[str, tuple[str, ...]] = {
    "logistics": ("发货", "时效", "物流", "快递", "运输", "小时内", "揽收", "派送", "签收", "运单"),
    "refund": ("退货", "退款", "换货", "七天无理由", "退换", "寄回"),
    "complaint": ("投诉", "补偿", "道歉", "安抚", "货不对板", "不符", "差评", "升级"),
    "price": ("优惠", "价格", "折扣", "优惠券", "降价", "活动"),
    "product": ("库存", "颜色", "规格", "尺寸", "型号", "有货", "材质"),
}


def _content_intents(content: str) -> set[str]:
    """一条记忆内容命中的意图集合（可能为空 = 通用）。"""
    text = normalize(content)
    return {intent for intent, words in _INTENT_KEYWORDS.items() if any(w in text for w in words)}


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

    # ------------------------------------------------------------- 候选审核
    def submit_candidates_for_review(
        self,
        candidates: list[dict],
        agent_id: str,
        source_ticket: str = "",
        supersedes: list | None = None,
    ) -> dict:
        """把提炼结果放入候选池，等待管理员审核后再进入正式记忆库。"""
        pending: list[int] = []
        skipped: list[dict] = []
        redactions: list[dict] = []
        now = datetime.now().isoformat(timespec="seconds")
        supersedes_text = ",".join(str(int(i)) for i in (supersedes or []) if i)
        with self._lock:
            for raw in candidates or []:
                cand = normalize_candidate(raw)
                cand, privacy_hits = redact_candidate(cand)
                if privacy_hits:
                    cand["privacy_hits"] = privacy_hits
                    redactions.append({"content": cand.get("content", ""), "hits": privacy_hits})
                content = str(cand.get("content", "")).strip()
                if not content:
                    skipped.append({"candidate": raw, "reason": "empty_content"})
                    continue
                cur = self.conn.execute(
                    """INSERT INTO memory_candidates
                       (type, scope, content, example, agent_id, shared, source_ticket, confidence,
                        supersedes_ids, status, privacy_hits, created_at)
                       VALUES (?,?,?,?,?,?,?,?,?,'pending',?,?)""",
                    (
                        cand["type"],
                        cand["scope"],
                        content,
                        cand.get("example", ""),
                        agent_id,
                        1 if cand.get("shared") else 0,
                        cand.get("source_ticket") or source_ticket,
                        float(cand.get("confidence", 0.8)),
                        supersedes_text,
                        self._privacy_hits_text(privacy_hits),
                        now,
                    ),
                )
                pending.append(int(cur.lastrowid))
            self.conn.commit()
        return {"pending": pending, "skipped": skipped, "privacy_redactions": redactions}

    def list_candidates(self, status: str = "pending", agent_id: str | None = None, limit: int = 50) -> list[dict]:
        sql = "SELECT * FROM memory_candidates WHERE status=?"
        args: list = [status]
        if agent_id:
            sql += " AND agent_id=?"
            args.append(agent_id)
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        rows = self._execute(sql, args).fetchall()
        return [dict(r) for r in rows]

    def candidate_stats(self, agent_id: str | None = None) -> dict:
        sql = "SELECT status, COUNT(*) AS n FROM memory_candidates"
        args: list = []
        if agent_id:
            sql += " WHERE agent_id=?"
            args.append(agent_id)
        sql += " GROUP BY status"
        rows = self._execute(sql, args).fetchall()
        by_status = {r["status"]: int(r["n"]) for r in rows}
        return {"total": sum(by_status.values()), "by_status": by_status}

    def approve_candidate(self, candidate_id: int, reviewer_id: str = "admin", note: str = "") -> dict:
        """审核通过候选：写入正式记忆库，并把候选状态标为 approved。"""
        row = self._execute("SELECT * FROM memory_candidates WHERE id=?", (int(candidate_id),)).fetchone()
        if not row:
            return {"approved": False, "reason": "not_found", "written": {"inserted": [], "updated": [], "forked": []}}
        cand = dict(row)
        if cand.get("status") != "pending":
            return {"approved": False, "reason": "not_pending", "written": {"inserted": [], "updated": [], "forked": []}}
        payload = {
            "type": cand["type"],
            "scope": cand["scope"],
            "content": cand["content"],
            "example": cand.get("example", ""),
            "confidence": cand.get("confidence", 0.8),
            "shared": bool(cand.get("shared")),
            "source_ticket": cand.get("source_ticket", ""),
            "privacy_hits": cand.get("privacy_hits", ""),
        }
        written = self.add_candidates([payload], cand["agent_id"])
        learned_ids = written["inserted"] + written["updated"] + written.get("forked", [])
        supersedes = self._parse_ids(cand.get("supersedes_ids"))
        if supersedes:
            self.deprecate_ids(supersedes)
        now = datetime.now().isoformat(timespec="seconds")
        self._execute(
            """UPDATE memory_candidates
               SET status='approved', reviewer_id=?, review_note=?, memory_ids=?, reviewed_at=?
               WHERE id=?""",
            (reviewer_id, note, ",".join(str(i) for i in learned_ids), now, int(candidate_id)),
        )
        self._commit()
        return {"approved": True, "written": written, "memory_ids": learned_ids}

    def reject_candidate(self, candidate_id: int, reviewer_id: str = "admin", note: str = "") -> dict:
        """审核驳回候选：不写入正式记忆库，只记录审核人和原因。"""
        row = self._execute("SELECT status FROM memory_candidates WHERE id=?", (int(candidate_id),)).fetchone()
        if not row:
            return {"rejected": False, "reason": "not_found"}
        if row["status"] != "pending":
            return {"rejected": False, "reason": "not_pending"}
        now = datetime.now().isoformat(timespec="seconds")
        self._execute(
            """UPDATE memory_candidates
               SET status='rejected', reviewer_id=?, review_note=?, reviewed_at=?
               WHERE id=?""",
            (reviewer_id, note, now, int(candidate_id)),
        )
        self._commit()
        return {"rejected": True}

    @staticmethod
    def _parse_ids(text: str | None) -> list[int]:
        ids: list[int] = []
        for part in str(text or "").split(","):
            part = part.strip()
            if not part:
                continue
            try:
                ids.append(int(part))
            except ValueError:
                continue
        return ids

    @staticmethod
    def _privacy_hits_text(hits) -> str:
        if not hits:
            return ""
        if isinstance(hits, str):
            return hits
        return ",".join(str(h) for h in hits if h)

    # ------------------------------------------------------------- 版本历史
    def _snapshot_memory(self, memory_id: int, reason: str, actor_id: str = "system") -> int | None:
        row = self._execute("SELECT * FROM memories WHERE id=?", (int(memory_id),)).fetchone()
        if not row:
            return None
        item = dict(row)
        now = datetime.now().isoformat(timespec="seconds")
        cur = self.conn.execute(
            """INSERT INTO memory_versions
               (memory_id, version, type, scope, content, example, agent_id, shared, source_ticket,
                confidence, supersedes, status, hit_count, last_used_at, status_changed_at,
                original_created_at, privacy_hits, snapshot_reason, actor_id, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                int(item["id"]),
                int(item.get("version") or 1),
                item["type"],
                item["scope"],
                item["content"],
                item.get("example", ""),
                item["agent_id"],
                int(item.get("shared") or 0),
                item.get("source_ticket", ""),
                float(item.get("confidence") or 0.8),
                item.get("supersedes"),
                item.get("status", "active"),
                int(item.get("hit_count") or 0),
                item.get("last_used_at", ""),
                item.get("status_changed_at", ""),
                item.get("created_at", ""),
                item.get("privacy_hits", ""),
                reason,
                actor_id,
                now,
            ),
        )
        return int(cur.lastrowid)

    def list_memory_versions(self, memory_id: int) -> list[dict]:
        rows = self._execute(
            "SELECT * FROM memory_versions WHERE memory_id=? ORDER BY id DESC",
            (int(memory_id),),
        ).fetchall()
        return [dict(r) for r in rows]

    def rollback_memory(self, memory_id: int, history_id: int, actor_id: str = "admin", note: str = "") -> dict:
        """回滚到某个历史快照。回滚本身会升一个新版本，保留完整审计链。"""
        current = self._execute("SELECT * FROM memories WHERE id=?", (int(memory_id),)).fetchone()
        target = self._execute(
            "SELECT * FROM memory_versions WHERE id=? AND memory_id=?",
            (int(history_id), int(memory_id)),
        ).fetchone()
        if not current:
            return {"rolled_back": False, "reason": "memory_not_found"}
        if not target:
            return {"rolled_back": False, "reason": "version_not_found"}
        current_item = dict(current)
        target_item = dict(target)
        with self._lock:
            self._snapshot_memory(int(memory_id), "before_rollback", actor_id=actor_id)
            vec = self.embedder.embed_one(target_item["content"])
            new_version = int(current_item.get("version") or 1) + 1
            now = datetime.now().isoformat(timespec="seconds")
            source = target_item.get("source_ticket") or ""
            suffix = f"rollback:{target_item['version']}"
            source_ticket = f"{source}|{suffix}" if source else suffix
            self.conn.execute(
                """UPDATE memories
                   SET type=?, scope=?, content=?, example=?, shared=?, source_ticket=?,
                       confidence=?, supersedes=?, status='active', version=?,
                       embedding=?, embedding_dim=?, status_changed_at=?
                   WHERE id=?""",
                (
                    target_item["type"],
                    target_item["scope"],
                    target_item["content"],
                    target_item.get("example", ""),
                    int(target_item.get("shared") or 0),
                    source_ticket,
                    float(target_item.get("confidence") or 0.8),
                    target_item.get("supersedes"),
                    new_version,
                    vec.tobytes(),
                    int(vec.size),
                    now,
                    int(memory_id),
                ),
            )
            self.conn.commit()
        return {
            "rolled_back": True,
            "memory_id": int(memory_id),
            "restored_from_version": int(target_item["version"]),
            "new_version": new_version,
            "note": note,
        }

    # ------------------------------------------------------------- 写入
    def add_candidates(self, candidates: list[dict], agent_id: str) -> dict:
        """批量写入提炼候选。整批要么全部生效，要么全部回滚。

        旧实现循环内多次写、末尾一次 commit，中途异常没有 rollback，
        半成品会被下一次 commit 顺带提交。
        """
        inserted: list[int] = []
        updated: list[int] = []
        forked: list[int] = []
        redactions: list[dict] = []
        with self._lock:
            try:
                for cand in candidates or []:
                    cand = normalize_candidate(cand)
                    cand, privacy_hits = redact_candidate(cand)
                    if privacy_hits:
                        cand["privacy_hits"] = privacy_hits
                        redactions.append({"content": cand.get("content", ""), "hits": privacy_hits})
                    cand.setdefault("agent_id", agent_id)
                    cand.setdefault("status", "active")
                    cand.setdefault("shared", False)
                    cand.setdefault("confidence", 0.8)
                    existing = self._find_similar(cand, agent_id)
                    if existing is None:
                        keep_id = self._insert(cand)
                        inserted.append(keep_id)
                    elif self._must_fork(existing, agent_id):
                        # 命中的是别人的团队口径：另存个人版本，不覆盖团队记忆
                        keep_id = self._fork_personal(existing, cand, agent_id)
                        forked.append(keep_id)
                    else:
                        keep_id = self._merge_or_version(existing, cand)
                        updated.append(keep_id)
                    self._deprecate_other_shipping_rules(cand, keep_id, agent_id)
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                log.exception("写入记忆候选失败，已回滚整批（agent=%s）", agent_id)
                raise
        return {"inserted": inserted, "updated": updated, "forked": forked, "privacy_redactions": redactions}

    def _must_fork(self, existing: dict, agent_id: str) -> bool:
        """团队共享记忆不允许被他人的一次编辑原地改写。

        _find_similar 的查询包含 shared=1，因此任一客服的编辑都可能命中团队口径。
        直接 UPDATE 会让全员口径被单人静默改掉，这里改为派生个人版本。
        """
        return bool(existing.get("shared")) and existing.get("agent_id") != agent_id

    def _fork_personal(self, existing: dict, cand: dict, agent_id: str) -> int:
        """由团队记忆派生一条个人记忆（不共享、记录来源）。"""
        fork = dict(cand)
        fork["agent_id"] = agent_id
        fork["shared"] = False
        fork["supersedes"] = int(existing["id"])
        fork["version"] = 1
        new_id = self._insert(fork)
        log.info(
            "团队记忆 #%s 未被覆盖：为 %s 派生个人版本 #%s", existing["id"], agent_id, new_id
        )
        return new_id

    # 互斥口径主题：同一主题下只允许一条 active 规则，避免模型两头参考。
    # 旧实现只硬编码了发货时效一类，所谓「口径唯一」并未覆盖其它口径。
    _EXCLUSIVE_TOPICS: tuple[tuple[str, tuple[str, ...]], ...] = (
        ("发货时效", ("发货时效", "小时内发出", "小时内发货")),
        ("退货时限", ("退货时限", "天内退货", "无理由退货")),
        ("换货时限", ("换货时限", "天内换货")),
        ("质保时长", ("质保", "保修")),
    )

    @classmethod
    def _topic_of(cls, content: str) -> str | None:
        text = normalize(content)
        for topic, markers in cls._EXCLUSIVE_TOPICS:
            if any(mk in text for mk in markers):
                return topic
        return None

    def _deprecate_other_shipping_rules(self, cand: dict, keep_id: int, agent_id: str = "") -> None:
        """口径唯一：同一互斥主题下只保留最新一条规则。

        只在同归属范围内废弃：个人编辑不得把团队口径判死，
        否则一名客服的一次改动会让全员失去团队规则。
        """
        if cand.get("type") != "rule" or cand.get("scope") != "cs_policy":
            return
        topic = self._topic_of(str(cand.get("content", "")))
        if topic is None:
            return
        keep_row = self._execute("SELECT shared, agent_id FROM memories WHERE id=?", (keep_id,)).fetchone()
        keep_is_shared = bool(keep_row["shared"]) if keep_row else bool(cand.get("shared"))
        if keep_is_shared:
            # 团队口径更新：废弃同主题的其它团队口径
            rows = self._execute(
                "SELECT id, content FROM memories WHERE status='active' AND scope=? AND type='rule' AND shared=1 AND id!=?",
                (cand["scope"], keep_id),
            ).fetchall()
        else:
            # 个人口径更新：只废弃自己的同主题记忆
            rows = self._execute(
                "SELECT id, content FROM memories WHERE status='active' AND scope=? AND type='rule' "
                "AND shared=0 AND agent_id=? AND id!=?",
                (cand["scope"], agent_id or cand.get("agent_id", ""), keep_id),
            ).fetchall()
        kill = [r["id"] for r in rows if self._topic_of(r["content"]) == topic]
        if kill:
            placeholders = ",".join("?" * len(kill))
            now = datetime.now().isoformat(timespec="seconds")
            for mid in kill:
                self._snapshot_memory(int(mid), "before_exclusive_deprecate", actor_id=agent_id or "system")
            self._execute(
                f"UPDATE memories SET status='deprecated', status_changed_at=? WHERE id IN ({placeholders})",
                [now, *kill],
            )
            log.debug("口径唯一（%s）：废弃 %s，保留 #%s", topic, kill, keep_id)

    def _find_similar(self, cand: dict, agent_id: str) -> dict | None:
        """找同 scope 下语义重复的现有记忆。

        阈值随向量空间变化（本地 bigram 与真实 embedding 的相似度分布差异很大），
        写死常数会导致离线时该合并的不合并、在线时不该合并的被合并。
        """
        rows = self._active_rows(agent_id, scope=cand.get("scope"))
        if not rows:
            return None
        vec = self.embedder.embed_one(cand.get("content", ""))
        best, best_score = None, -1.0
        for row in rows:
            sim = self._embed_sim(row, vec)
            if sim > best_score:
                best, best_score = row, sim
        threshold = self.embedder.merge_threshold
        if best_score >= threshold:
            log.debug("记忆合并命中 #%s（sim=%.3f ≥ %.2f）", best["id"], best_score, threshold)
            return best
        return None

    def _insert(self, cand: dict) -> int:
        vec = self.embedder.embed_one(cand.get("content", ""))
        now = datetime.now().isoformat(timespec="seconds")
        cur = self._execute(
            """INSERT INTO memories
               (type, scope, content, example, agent_id, shared, embedding, embedding_dim,
                source_ticket, confidence, version, supersedes, status, hit_count, last_used_at,
                status_changed_at, privacy_hits, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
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
                self._privacy_hits_text(cand.get("privacy_hits")),
                now,
            ),
        )
        return int(cur.lastrowid)

    def _merge_or_version(self, existing: dict, cand: dict) -> int:
        """同 scope 相似条目：最新反馈胜出，原地更新并升版本（历史回滚留作后续迭代）。

        content 变了必须同步重算 embedding，否则检索仍用旧内容的向量，
        越更新越检索不准。
        """
        self._snapshot_memory(int(existing["id"]), "before_update", actor_id=str(cand.get("agent_id") or "system"))
        new_conf = max(float(existing.get("confidence", 0.8)), float(cand.get("confidence", 0.8)))
        vec = self.embedder.embed_one(cand.get("content", ""))
        self._execute(
            """UPDATE memories
               SET content=?, example=?, confidence=?, version=version+1, source_ticket=?,
                   embedding=?, embedding_dim=?, privacy_hits=?
               WHERE id=?""",
            (
                cand["content"],
                cand.get("example") or existing.get("example"),
                new_conf,
                cand.get("source_ticket", ""),
                vec.tobytes(),
                int(vec.size),
                self._privacy_hits_text(cand.get("privacy_hits")),
                existing["id"],
            ),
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

    # ------------------------------------------------------------- 拒用/负反馈
    def reject_memory_use(
        self,
        memory_id: int,
        agent_id: str,
        intent: str = "",
        customer_msg: str = "",
        reason: str = "",
    ) -> dict:
        """记录“本次不该用这条记忆”的客服反馈，并影响后续同意图检索。"""
        mid = int(memory_id)
        row = self._execute(
            "SELECT id, agent_id, shared, confidence FROM memories WHERE id=? AND status='active'",
            (mid,),
        ).fetchone()
        if not row:
            return {"rejected": False, "reason": "not_found"}
        now = datetime.now().isoformat(timespec="seconds")
        with self._lock:
            self.conn.execute(
                """INSERT INTO memory_refusals(memory_id, agent_id, intent, customer_msg, reason, created_at)
                   VALUES (?,?,?,?,?,?)""",
                (mid, agent_id, intent, customer_msg, reason, now),
            )
            confidence_delta = 0.0
            if row["agent_id"] == agent_id or not bool(row["shared"]):
                confidence_delta = -0.08
                self.conn.execute(
                    "UPDATE memories SET confidence=MAX(0.5,MIN(1.0,confidence+?)) WHERE id=?",
                    (confidence_delta, mid),
                )
            self.conn.commit()
        count = self.refusal_count(mid, agent_id, intent=intent)
        return {
            "rejected": True,
            "memory_id": mid,
            "refusal_count": count,
            "confidence_delta": confidence_delta,
            "effect": "已记录拒用信号，后续同类场景会降低这条记忆的召回优先级",
        }

    def refusal_count(self, memory_id: int, agent_id: str, intent: str = "") -> int:
        where = "memory_id=? AND agent_id=?"
        args: list = [int(memory_id), agent_id]
        if intent:
            where += " AND intent=?"
            args.append(intent)
        row = self._execute(f"SELECT COUNT(*) AS n FROM memory_refusals WHERE {where}", args).fetchone()
        return int(row["n"] if row else 0)

    def refusal_stats(self, agent_id: str | None = None) -> dict:
        sql = "SELECT intent, COUNT(*) AS n FROM memory_refusals"
        args: list = []
        if agent_id:
            sql += " WHERE agent_id=?"
            args.append(agent_id)
        sql += " GROUP BY intent"
        rows = self._execute(sql, args).fetchall()
        by_intent = {r["intent"] or "general": int(r["n"]) for r in rows}
        return {"total": sum(by_intent.values()), "by_intent": by_intent}

    def _refusal_counts(self, agent_id: str, intent: str = "") -> dict[int, int]:
        sql = "SELECT memory_id, COUNT(*) AS n FROM memory_refusals WHERE agent_id=?"
        args: list = [agent_id]
        if intent:
            sql += " AND intent=?"
            args.append(intent)
        sql += " GROUP BY memory_id"
        rows = self._execute(sql, args).fetchall()
        return {int(r["memory_id"]): int(r["n"]) for r in rows}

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

    def mark_used(self, ids: list[int]) -> None:
        """「被检索注入」即记一次使用：只刷新 last_used_at，不动 hit_count。

        hit_count 表示「被采纳/被认可」的正例次数，参与检索打分；
        last_used_at 表示「最近被用到」，供遗忘策略判断陈旧记忆。两者语义分开。
        """
        ids = [int(i) for i in ids or [] if i]
        if not ids:
            return
        now = datetime.now().isoformat(timespec="seconds")
        placeholders = ",".join("?" * len(ids))
        self._execute(f"UPDATE memories SET last_used_at=? WHERE id IN ({placeholders})", [now, *ids])
        self._commit()

    def mark_hit(self, ids: list[int]) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        for mid in ids or []:
            self._execute("UPDATE memories SET hit_count=hit_count+1, last_used_at=? WHERE id=?", (now, mid))
        self._commit()

    def delete(self, mid: int) -> None:
        """软删除：标记 deprecated，保留历史记录。"""
        now = datetime.now().isoformat(timespec="seconds")
        self._snapshot_memory(int(mid), "before_delete")
        self._execute("UPDATE memories SET status='deprecated', status_changed_at=? WHERE id=?", (now, mid))
        self._commit()

    def deprecate_ids(self, ids: list) -> None:
        """批量软删除（用于提炼结果中 supersedes 指定的旧记忆）。"""
        ids = [int(i) for i in ids or [] if i]
        if not ids:
            return
        placeholders = ",".join("?" * len(ids))
        now = datetime.now().isoformat(timespec="seconds")
        for mid in ids:
            self._snapshot_memory(int(mid), "before_deprecate")
        self._execute(
            f"UPDATE memories SET status='deprecated', status_changed_at=? WHERE id IN ({placeholders})",
            [now, *ids],
        )
        self._commit()

    def restore_memory(self, mid: int, actor_id: str = "admin", note: str = "") -> dict:
        """把待淘汰/已废弃记忆恢复为 active，并保留恢复前快照。"""
        row = self._execute("SELECT * FROM memories WHERE id=?", (int(mid),)).fetchone()
        if not row:
            return {"restored": False, "reason": "not_found"}
        item = dict(row)
        if item.get("status") == "active":
            return {"restored": False, "reason": "already_active"}
        now = datetime.now().isoformat(timespec="seconds")
        confidence = max(float(item.get("confidence") or 0.0), self.MIN_CONFIDENCE)
        with self._lock:
            self._snapshot_memory(int(mid), "before_restore", actor_id=actor_id)
            self.conn.execute(
                "UPDATE memories SET status='active', confidence=?, status_changed_at=? WHERE id=?",
                (confidence, now, int(mid)),
            )
            self.conn.commit()
        return {
            "restored": True,
            "memory_id": int(mid),
            "previous_status": item.get("status") or "active",
            "note": note,
        }

    def deprecate_memory(self, mid: int, actor_id: str = "admin", note: str = "") -> dict:
        """人工废弃一条记忆，用于处理生命周期待确认项。"""
        row = self._execute("SELECT * FROM memories WHERE id=?", (int(mid),)).fetchone()
        if not row:
            return {"deprecated": False, "reason": "not_found"}
        item = dict(row)
        if item.get("status") == "deprecated":
            return {"deprecated": False, "reason": "already_deprecated"}
        now = datetime.now().isoformat(timespec="seconds")
        with self._lock:
            self._snapshot_memory(int(mid), "before_manual_deprecate", actor_id=actor_id)
            self.conn.execute(
                "UPDATE memories SET status='deprecated', status_changed_at=? WHERE id=?",
                (now, int(mid)),
            )
            self.conn.commit()
        return {
            "deprecated": True,
            "memory_id": int(mid),
            "previous_status": item.get("status") or "active",
            "note": note,
        }

    # ------------------------------------------------------------- 遗忘策略
    def run_forgetting_policy(
        self,
        days_unused: int = 30,
        pending_grace_days: int = 7,
        confidence_decay: float = 0.05,
    ) -> dict:
        """执行一次遗忘检查，返回本次处理统计。

        - taboo 是安全项，永不自动遗忘；
        - 0 命中且长期未使用：active -> pending；
        - pending 超过宽限期仍未恢复：pending -> deprecated；
        - 有命中的陈旧记忆不直接废弃，只按周期轻微降置信度。
        """
        now_dt = datetime.now()
        now = now_dt.isoformat(timespec="seconds")
        stale_cutoff = now_dt - timedelta(days=max(0, int(days_unused)))
        pending_cutoff = now_dt - timedelta(days=max(0, int(pending_grace_days)))
        min_conf = self.MIN_CONFIDENCE
        stats = {
            "scanned": 0,
            "pending": 0,
            "deprecated": 0,
            "decayed": 0,
            "skipped_taboo": 0,
        }
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM memories WHERE status IN ('active','pending')"
            ).fetchall()
            stats["scanned"] = len(rows)
            for row in rows:
                item = dict(row)
                if item.get("type") == "taboo":
                    stats["skipped_taboo"] += 1
                    continue

                status = item.get("status") or "active"
                ref_time = self._memory_reference_time(item)
                if status == "pending":
                    changed_at = self._parse_time(item.get("status_changed_at")) or ref_time
                    if changed_at <= pending_cutoff:
                        self._snapshot_memory(int(item["id"]), "before_forgetting_deprecate")
                        self.conn.execute(
                            "UPDATE memories SET status='deprecated', status_changed_at=? WHERE id=?",
                            (now, int(item["id"])),
                        )
                        stats["deprecated"] += 1
                    continue

                if ref_time > stale_cutoff:
                    continue

                hit_count = int(item.get("hit_count") or 0)
                if hit_count == 0:
                    self._snapshot_memory(int(item["id"]), "before_forgetting_pending")
                    self.conn.execute(
                        "UPDATE memories SET status='pending', status_changed_at=? WHERE id=?",
                        (now, int(item["id"])),
                    )
                    stats["pending"] += 1
                    continue

                action_time = self._parse_time(item.get("status_changed_at")) or ref_time
                if action_time <= stale_cutoff:
                    current = float(item.get("confidence") or 0.0)
                    new_conf = max(min_conf, current - float(confidence_decay))
                    if new_conf < current:
                        self._snapshot_memory(int(item["id"]), "before_forgetting_decay")
                        self.conn.execute(
                            "UPDATE memories SET confidence=?, status_changed_at=? WHERE id=?",
                            (new_conf, now, int(item["id"])),
                        )
                        stats["decayed"] += 1
            self.conn.commit()
        return stats

    @staticmethod
    def _parse_time(value: str | None) -> datetime | None:
        if not value:
            return None
        try:
            return datetime.fromisoformat(str(value))
        except ValueError:
            return None

    def _memory_reference_time(self, item: dict) -> datetime:
        return (
            self._parse_time(item.get("last_used_at"))
            or self._parse_time(item.get("created_at"))
            or datetime.min
        )

    @staticmethod
    def _score_parts(
        sim: float,
        scope_score: float,
        kw: float,
        conf: float,
        usage: float,
        refusal_penalty: float,
    ) -> dict:
        return {
            "semantic": round(0.40 * sim, 4),
            "scope": round(0.20 * scope_score, 4),
            "keyword": round(0.10 * kw, 4),
            "confidence": round(0.20 * conf, 4),
            "usage": round(0.10 * usage, 4),
            "refusal_penalty": round(refusal_penalty, 4),
        }

    @staticmethod
    def _retrieval_reason(
        item: dict,
        sim: float,
        scope_score: float,
        kw: float,
        conf: float,
        usage: float,
        refusal_count: int,
        refusal_penalty: float,
    ) -> str:
        """把检索打分信号转成人能读懂的召回解释。"""
        reasons: list[str] = []
        if item.get("type") == "taboo":
            reasons.append("安全禁忌词强制注入")
        if scope_score >= 0.95:
            reasons.append("意图/范围匹配")
        elif scope_score >= 0.75:
            reasons.append("通用口径相关")
        elif scope_score > 0:
            reasons.append("范围弱相关")
        if kw >= 0.18:
            reasons.append(f"关键词重合 {kw:.2f}")
        if sim >= 0.40:
            reasons.append(f"语义相似 {sim:.2f}")
        if conf >= 0.80:
            reasons.append(f"高置信度 {conf:.2f}")
        elif conf > 0:
            reasons.append(f"置信度 {conf:.2f}")
        if usage > 0.5:
            reasons.append("历史使用较多")
        reasons.append("团队共享" if item.get("shared") else "个人记忆")
        if refusal_count:
            reasons.append(f"本意图已拒用 {refusal_count} 次，降权 {refusal_penalty:.2f}")
        return "；".join(reasons)

    # ------------------------------------------------------------- 检索
    MIN_CONFIDENCE = 0.55

    def retrieve(self, query: str, agent_id: str, top_k: int | None = None, intent: str = "",
                 product_id: str = "", mark_used: bool = True) -> list[dict]:
        """混合检索：向量 + 意图相关性 + 关键词 + 置信度 + 使用热度。

        置信度既参与打分也做下限过滤，顾客差评降权后该记忆会真正退出注入；
        禁忌词不受 top_k 与置信度限制（安全项必须全量注入）。
        """
        top_k = top_k or self.settings.top_k
        rows = self._active_rows(agent_id)
        if not rows:
            return []
        qvec = self.embedder.embed_one(query)
        refusal_counts = self._refusal_counts(agent_id, intent=intent)
        scored: list[dict] = []
        for row in rows:
            sim = self._embed_sim(row, qvec)
            scope_score = self._scope_match(row["scope"], intent, row.get("content", ""), product_id)
            kw = self._keyword_overlap(query, row["content"])
            conf = float(row.get("confidence") or 0.0)
            usage = min(1.0, (row.get("hit_count") or 0) / 5.0) * 0.5 + 0.5
            refusal_count = refusal_counts.get(int(row["id"]), 0)
            refusal_penalty = min(0.45, refusal_count * 0.18)
            score = 0.40 * sim + 0.20 * scope_score + 0.10 * kw + 0.20 * conf + 0.10 * usage - refusal_penalty
            item = dict(row)
            item.pop("embedding", None)
            item.pop("embedding_dim", None)
            item["_score"] = round(score, 4)
            item["_refusal_count"] = refusal_count
            item["_score_parts"] = self._score_parts(sim, scope_score, kw, conf, usage, refusal_penalty)
            item["_reason"] = self._retrieval_reason(
                item, sim, scope_score, kw, conf, usage, refusal_count, refusal_penalty
            )
            scored.append(item)
        scored.sort(key=lambda r: r["_score"], reverse=True)
        taboo = [r for r in scored if r["type"] == "taboo"]
        others = [
            r for r in scored
            if r["type"] != "taboo" and float(r.get("confidence") or 0.0) >= self.MIN_CONFIDENCE
        ][:top_k]
        selected = others + taboo
        if mark_used and selected:
            # 「被检索」即算一次使用：为遗忘策略（30 天未使用降权）提供数据基础
            self.mark_used([m["id"] for m in selected])
        return selected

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

    def _scope_match(self, scope: str, intent: str, content: str = "", product_id: str = "") -> float:
        """相关性打分：风格记忆恒相关，口径记忆看内容命中的意图，产品记忆看商品 id。

        旧实现对三类 scope 都返回常数（product 分支拿意图标签去比对商品 id，永远不等），
        该项因此没有区分度。现在改为按 content 推断适用意图。
        """
        if scope == "cs_style":
            return 1.0  # 称呼/语气等风格偏好对所有意图都适用
        if scope == "cs_policy":
            intents = _content_intents(content)
            if not intents:
                return 0.8  # 未识别出专属场景：视为通用口径
            if intent and intent in intents:
                return 1.0
            return 0.2  # 明确属于其它场景：显著降权
        if scope.startswith("product:"):
            pid = scope.split(":", 1)[1]
            return 1.0 if product_id and pid == product_id else 0.3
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
        """拼接注入区块，并按 MEMORY_TOKEN_BUDGET 截断。

        禁忌词是安全项，永不截断；其余按 _score 从低到高丢弃，
        避免记忆增长后 prompt 无上限膨胀（该配置此前读了但没用）。
        """
        taboo = [m for m in memories if m["type"] == "taboo"]
        others = [m for m in memories if m["type"] != "taboo"]
        budget = int(getattr(self.settings, "memory_token_budget", 0) or 0)
        if budget > 0:
            taboo_cost = sum(self._line_cost(m) for m in taboo)
            room = max(0, budget - taboo_cost)
            kept: list[dict] = []
            used = 0
            # 高分优先保留；同分下先保留 rule/workflow 这类硬口径
            for m in sorted(others, key=lambda r: (-float(r.get("_score") or 0), r.get("type") != "rule")):
                cost = self._line_cost(m)
                if used + cost > room:
                    continue
                kept.append(m)
                used += cost
            if len(kept) < len(others):
                dropped = len(others) - len(kept)
                log.info("记忆注入超预算（%s token），按分数丢弃 %s 条", budget, dropped)
            # 保持原检索顺序，便于展示与调试
            keep_ids = {id(m) for m in kept}
            others = [m for m in others if id(m) in keep_ids]

        style = [m for m in others if m["scope"] == "cs_style"]
        policy = [m for m in others if m["scope"] == "cs_policy"]
        product = [m for m in others if m["scope"].startswith("product:")]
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

    @classmethod
    def _line_cost(cls, m: dict) -> int:
        """粗估一行记忆的 token 数（中文按 ~1.5 字/token）。"""
        return max(1, int(len(cls._fmt_memory_line(m)) / 1.5))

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
    def list_by_status(self, agent_id: str, status: str = "active", limit: int = 100) -> list[dict]:
        rows = self._execute(
            """SELECT id, type, scope, content, confidence, version, hit_count, shared, status, privacy_hits,
                      last_used_at, status_changed_at, created_at
               FROM memories
               WHERE status=? AND (agent_id=? OR shared=1)
               ORDER BY COALESCE(status_changed_at, created_at, '') DESC, id DESC
               LIMIT ?""",
            (status, agent_id, int(limit)),
        ).fetchall()
        return [dict(r) for r in rows]

    def list_active(self, agent_id: str) -> list[dict]:
        rows = self._execute(
            """SELECT id, type, scope, content, confidence, version, hit_count, shared, privacy_hits
               FROM memories
               WHERE status='active' AND (agent_id=? OR shared=1)
               ORDER BY id""",
            (agent_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def lifecycle_stats(self, agent_id: str) -> dict:
        rows = self._execute(
            """SELECT status, COUNT(*) AS n
               FROM memories
               WHERE agent_id=? OR shared=1
               GROUP BY status""",
            (agent_id,),
        ).fetchall()
        by_status = {r["status"] or "active": int(r["n"]) for r in rows}
        return {
            "active": by_status.get("active", 0),
            "pending": by_status.get("pending", 0),
            "deprecated": by_status.get("deprecated", 0),
            "total": sum(by_status.values()),
            "by_status": by_status,
        }

    def stats(self, agent_id: str) -> dict:
        rows = self.list_active(agent_id)
        by_type: dict[str, int] = {}
        for r in rows:
            by_type[r["type"]] = by_type.get(r["type"], 0) + 1
        return {"total": len(rows), "by_type": by_type}
