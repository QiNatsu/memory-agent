"""文本工具：引号提取、归一化、余弦相似度、检索探针。"""

from __future__ import annotations

import re

import numpy as np


def extract_quoted_words(text: str) -> list[str]:
    """提取「」『』“”" ' 等引号内的短语。"""
    words = re.findall(r"[「『“\"'‘]([^」』”\"'’]{1,40})[」』”\"'’]", text or "")
    return [w.strip() for w in words if w.strip()]


def normalize(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def cosine(a, b) -> float:
    """两个向量的余弦相似度；维度不一致或为空时返回 0。"""
    if a is None or b is None:
        return 0.0
    na = np.asarray(a, dtype=np.float32).ravel()
    nb = np.asarray(b, dtype=np.float32).ravel()
    if na.size == 0 or nb.size == 0 or na.size != nb.size:
        return 0.0
    denom = float(np.linalg.norm(na) * np.linalg.norm(nb))
    if denom == 0.0:
        return 0.0
    return float(np.dot(na, nb) / denom)


_TABOO_LEAD = re.compile(r"(?:禁用|禁止|不要说|不要用|不得使用|不可使用|避免使用|避免说|避免)\s*[:：]?\s*")
_TABOO_TAIL = re.compile(
    r"(?:等|之类|这类|此类|类)?(?:敷衍|空洞|模糊|生硬|不当)?"
    r"(?:话术|说法|表述|用语|措辞|字样|称呼|词汇|词语|说辞|表达|词)"
)


def taboo_phrases(content: str) -> list[str]:
    """从未加引号的禁忌词记忆里抽取可拦截短语。

    在线模型常输出「禁用请耐心等待等敷衍话术」这类无引号写法，
    引号提取会返回空导致拦截静默失效，这里作为兜底。
    """
    text = normalize(content)
    if not text:
        return []
    out: list[str] = []
    for seg in re.split(r"[，。；、,.;!！?？]+", text):
        m = _TABOO_LEAD.search(seg)
        if not m:
            continue
        phrase = seg[m.end():]
        phrase = _TABOO_TAIL.sub("", phrase).strip()
        # 过短是噪声，过长不像可直接匹配的固定说法
        if 2 <= len(phrase) <= 20 and phrase not in out:
            out.append(phrase)
    return out


def keyword_probe(content: str) -> str:
    """为一条记忆挑选用于“草稿是否体现”判定的探针词。"""
    if "→" in content:
        segs = [s.strip() for s in content.split("→") if s.strip()]
        if segs:
            return segs[-1]
    quoted = extract_quoted_words(content)
    if quoted:
        return quoted[0]
    segs = [s for s in re.split(r"[，。；：、,.;:！？!?\s]+", content) if len(s) >= 2]
    return max(segs, key=len) if segs else content
