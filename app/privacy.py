"""隐私脱敏：记忆沉淀前移除不应长期保存的个人敏感信息。"""

from __future__ import annotations

from dataclasses import dataclass
import re


@dataclass(frozen=True)
class RedactionResult:
    text: str
    detected: list[str]

    @property
    def changed(self) -> bool:
        return bool(self.detected)


PHONE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
EMAIL_RE = re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?![A-Za-z0-9.-])")
ID_CARD_RE = re.compile(r"(?<!\d)\d{6}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?!\d)")
ORDER_RE = re.compile(r"(?<![A-Za-z0-9-])ORD-\d+(?!\d)")
ADDRESS_RE = re.compile(
    r"[\u4e00-\u9fa5]{2,}(?:省|市|自治区|区|县)"
    r"[\u4e00-\u9fa5A-Za-z0-9\-#]{2,40}(?:路|街|巷|小区|栋|幢|单元|室|号)"
    r"[\u4e00-\u9fa5A-Za-z0-9\-#]{0,16}"
)

MASKS = {
    "phone": "[手机号]",
    "email": "[邮箱]",
    "id_card": "[身份证号]",
    "order_id": "[订单号]",
    "address": "[地址]",
}

PRIVACY_LABELS = {
    "phone": "手机号",
    "email": "邮箱",
    "id_card": "身份证号",
    "order_id": "订单号",
    "address": "地址",
}


def redact_text(text: str | None) -> RedactionResult:
    """对单段文本做确定性脱敏，返回清洗结果和命中的敏感类型。"""
    value = str(text or "")
    detected: list[str] = []
    for label, pattern in (
        ("id_card", ID_CARD_RE),
        ("order_id", ORDER_RE),
        ("phone", PHONE_RE),
        ("email", EMAIL_RE),
        ("address", ADDRESS_RE),
    ):
        if pattern.search(value):
            detected.append(label)
            value = pattern.sub(MASKS[label], value)
    return RedactionResult(value, detected)


def redact_candidate(candidate: dict) -> tuple[dict, list[str]]:
    """清洗候选记忆的 content/example/source_ticket，避免敏感信息进入长期记忆。"""
    cleaned = dict(candidate)
    found: list[str] = []
    for field in ("content", "example", "source_ticket"):
        result = redact_text(cleaned.get(field, ""))
        cleaned[field] = result.text
        found.extend(result.detected)
    return cleaned, sorted(set(found))
