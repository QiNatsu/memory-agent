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
