"""应用校验：禁忌词拦截 + 记忆应用判定。"""

from __future__ import annotations

from .textutil import extract_quoted_words, keyword_probe

VERIFY_PROMPT = """你是客服回复校验器。检查回复草稿是否符合注入的记忆。
输入记忆：{memory_block}
草稿：{draft}
输出 JSON（必须包含 applied / missed / taboo_hit 三个字段）：
{{"applied":["已遵循的记忆内容"],"missed":[{{"content":"未遵循的记忆","reason":"原因"}}],"taboo_hit":["命中的禁忌词"]}}"""


def check_taboo(draft: str, memories: list[dict]) -> list[str]:
    """返回草稿中出现的禁忌词（用于强拦截重写）。"""
    words: list[str] = []
    for m in memories or []:
        if m.get("type") == "taboo":
            words.extend(extract_quoted_words(m.get("content", "")))
    seen, hits = set(), []
    for w in words:
        if w and w not in seen and w in draft:
            seen.add(w)
            hits.append(w)
    return hits


def check_applied(memories: list[dict], draft: str, use_llm: bool = False, llm=None, intent: str = "") -> dict:
    """判定每条注入记忆是否被草稿体现；intent 用于识别“本次任务不适用”的记忆。"""
    report = {"applied": [], "missed": [], "skipped": [], "taboo_hit": []}
    if use_llm and llm is not None and not llm.offline:
        mem_block = "\n".join(f"- [{m.get('type')}] {m.get('content')}" for m in memories or [])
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
            if isinstance(data, dict):
                report = {
                    "applied": data.get("applied") or [],
                    "missed": data.get("missed") or [],
                    "skipped": data.get("skipped") or [],
                    "taboo_hit": data.get("taboo_hit") or [],
                }
                return report
        except Exception:
            pass
    report["taboo_hit"] = check_taboo(draft, memories)
    for m in memories or []:
        if m.get("type") == "taboo":
            continue
        if _not_applicable(m, intent):
            report["skipped"].append({"content": m.get("content"), "reason": "本次任务不适用（意图无关）"})
            continue
        probe = keyword_probe(m.get("content", ""))
        if probe and probe in draft:
            report["applied"].append(m.get("content"))
        else:
            report["missed"].append({"content": m.get("content"), "reason": "草稿未体现该偏好/口径"})
    return report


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
