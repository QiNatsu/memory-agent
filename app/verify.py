"""应用校验：禁忌词拦截 + 记忆应用判定。

校验结果以「记忆 id」为准（applied_ids / missed_ids / skipped_ids），
content 字段仅用于展示。在线模型不会逐字复述 content，用字符串匹配回填 id
会导致强化链路恒空，因此这里让模型直接输出 id。
"""

from __future__ import annotations

import logging

from .textutil import extract_quoted_words, keyword_probe, taboo_phrases

log = logging.getLogger(__name__)

VERIFY_PROMPT = """你是客服回复校验器。检查回复草稿是否符合注入的记忆。
每条记忆以 [id] 开头，你必须用该数字 id 引用记忆，不要复述记忆原文。

记忆列表：
{memory_block}

草稿：{draft}

输出 JSON（三个字段都必须有，元素为记忆 id 数字）：
{{"applied":[1,2],"missed":[{{"id":3,"reason":"未体现的原因"}}],"taboo_hit":["草稿中命中的禁忌说法原文"]}}"""


def check_taboo(draft: str, memories: list[dict]) -> list[str]:
    """返回草稿中出现的禁忌词（用于强拦截重写）。

    优先取 content 中引号内的词；模型未加引号时回退到 taboo_phrases 兜底，
    避免「提取为空 → 静默不拦截」。
    """
    words: list[str] = []
    for m in memories or []:
        if m.get("type") != "taboo":
            continue
        content = m.get("content", "")
        quoted = extract_quoted_words(content)
        if quoted:
            words.extend(quoted)
            continue
        fallback = taboo_phrases(content)
        if fallback:
            words.extend(fallback)
            log.debug("禁忌词记忆无引号，回退短语提取：%s -> %s", content, fallback)
        else:
            log.warning("禁忌词记忆无法提取可拦截短语，该条不会生效：%s", content)
    seen, hits = set(), []
    for w in words:
        if w and w not in seen and w in (draft or ""):
            seen.add(w)
            hits.append(w)
    return hits


def check_applied(memories: list[dict], draft: str, use_llm: bool = False, llm=None, intent: str = "") -> dict:
    """判定每条注入记忆是否被草稿体现；intent 用于识别“本次任务不适用”的记忆。

    返回结构（id 为权威，content 供展示）：
      applied / missed / skipped：[{"id":int,"content":str,"reason":str?}]
      applied_ids / missed_ids / skipped_ids：list[int]
      taboo_hit：list[str]
      verifier："llm" | "rule"
    """
    memories = memories or []
    if use_llm and llm is not None and not llm.offline:
        report = _check_applied_llm(memories, draft, llm)
        if report is not None:
            return report
    return _check_applied_rule(memories, draft, intent)


def _check_applied_llm(memories: list[dict], draft: str, llm) -> dict | None:
    """让模型按 id 判定；任何异常/格式不符返回 None 交给规则兜底。"""
    by_id = {int(m["id"]): m for m in memories if m.get("id") is not None}
    mem_block = "\n".join(
        f"- [{int(m['id'])}] ({m.get('type')}) {m.get('content')}" for m in memories if m.get("id") is not None
    )
    try:
        data = llm.chat_json(
            [
                {
                    "role": "system",
                    "content": VERIFY_PROMPT.format(memory_block=mem_block or "（无）", draft=draft),
                }
            ],
            model=llm.settings.extract_model,
            max_tokens=2000,
        )
    except Exception as exc:  # noqa: BLE001 - 校验失败必须降级，但要留痕
        log.warning("LLM 校验失败，回退规则校验：%s", exc)
        return None
    if not isinstance(data, dict):
        log.warning("LLM 校验返回非对象（%s），回退规则校验", type(data).__name__)
        return None

    applied = _resolve_ids(data.get("applied"), by_id)
    missed = _resolve_ids(data.get("missed"), by_id, with_reason="模型判定未体现")
    skipped = _resolve_ids(data.get("skipped"), by_id, with_reason="模型判定本次不适用")
    # 禁忌词不信模型：始终用确定性规则复核，命中即并入
    taboo_hit = check_taboo(draft, memories)
    for w in data.get("taboo_hit") or []:
        w = str(w).strip()
        if w and w in (draft or "") and w not in taboo_hit:
            taboo_hit.append(w)
    return {
        "applied": applied,
        "missed": missed,
        "skipped": skipped,
        "applied_ids": [m["id"] for m in applied],
        "missed_ids": [m["id"] for m in missed],
        "skipped_ids": [m["id"] for m in skipped],
        "taboo_hit": taboo_hit,
        "verifier": "llm",
    }


def _resolve_ids(raw, by_id: dict[int, dict], with_reason: str = "") -> list[dict]:
    """把模型输出的 id（可能是数字/字符串/带 reason 的对象）解析成统一条目。"""
    out: list[dict] = []
    seen: set[int] = set()
    for item in raw or []:
        reason = with_reason
        if isinstance(item, dict):
            candidate = item.get("id", item.get("memory_id"))
            reason = str(item.get("reason") or with_reason)
        else:
            candidate = item
        try:
            mid = int(str(candidate).strip())
        except (TypeError, ValueError):
            log.debug("校验结果中无法解析的记忆 id：%r", candidate)
            continue
        if mid in seen or mid not in by_id:
            continue
        seen.add(mid)
        entry = {"id": mid, "content": by_id[mid].get("content", "")}
        if reason:
            entry["reason"] = reason
        out.append(entry)
    return out


def _check_applied_rule(memories: list[dict], draft: str, intent: str) -> dict:
    """确定性规则校验：探针词命中判定 + 意图适用性过滤。"""
    applied: list[dict] = []
    missed: list[dict] = []
    skipped: list[dict] = []
    for m in memories:
        if m.get("type") == "taboo":
            continue
        entry = {"id": int(m["id"]) if m.get("id") is not None else None, "content": m.get("content", "")}
        if _not_applicable(m, intent):
            skipped.append({**entry, "reason": "本次任务不适用（意图无关）"})
            continue
        probe = keyword_probe(m.get("content", ""))
        if probe and probe in (draft or ""):
            applied.append(entry)
        else:
            missed.append({**entry, "reason": "草稿未体现该偏好/口径"})
    return {
        "applied": applied,
        "missed": missed,
        "skipped": skipped,
        "applied_ids": [m["id"] for m in applied if m["id"] is not None],
        "missed_ids": [m["id"] for m in missed if m["id"] is not None],
        "skipped_ids": [m["id"] for m in skipped if m["id"] is not None],
        "taboo_hit": check_taboo(draft, memories),
        "verifier": "rule",
    }


def _not_applicable(m: dict, intent: str) -> bool:
    """判断某条记忆是否与本次任务意图无关（不应计入“遗漏”）。"""
    if not intent:
        return False
    content = m.get("content", "")
    if m.get("type") == "rule" and ("发货" in content or "时效" in content):
        return intent in ("complaint", "refund", "product", "price")
    if m.get("type") == "workflow" and "投诉" in content:
        return intent != "complaint"
    return False
