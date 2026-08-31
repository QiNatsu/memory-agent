"""预置工具注册表：订单 / 物流 / 产品 / 政策 / 顾客历史，以及意图识别。"""

from __future__ import annotations

import json
import re
from pathlib import Path


ORDER_RE = re.compile(r"(ORD-\d+)")

POLICY_TYPES_BY_INTENT = {
    "logistics": ("shipping",),
    "refund": ("refund", "exchange"),
    "complaint": ("after_sales", "refund", "exchange"),
    "product": (),
    "price": (),
    "general": (),
}


def classify_intent(text: str) -> str:
    t = text or ""
    if any(k in t for k in ("投诉", "太差", "生气", "怎么回事", "差评", "欺诈", "诈骗", "货不对板", "假货", "骗人", "不符", "不一样")):
        return "complaint"
    if any(k in t for k in ("退", "换货", "退款", "退货")):
        return "refund"
    if any(k in t for k in ("快递", "物流", "发货", "到哪", "多久", "什么时候到", "运单")):
        return "logistics"
    if re.search(r"\bP\d+\b", t) or any(k in t for k in ("有货", "颜色", "库存", "规格", "尺寸", "型号")):
        return "product"
    if any(k in t for k in ("优惠", "便宜", "打折", "优惠券", "价格", "降价")):
        return "price"
    return "general"


def extract_order_id(text: str | None) -> str:
    match = ORDER_RE.search(text or "")
    return match.group(1) if match else ""


def policy_types_for_intent(intent: str) -> tuple[str, ...]:
    return POLICY_TYPES_BY_INTENT.get(intent, ())


DEFAULT_DATA = {
    "orders.json": [
        {
            "order_id": "ORD-20260801",
            "customer_id": "C001",
            "product_id": "P001",
            "status": "已发货",
            "created_at": "2026-08-20",
            "amount": 199.0,
            "tracking_no": "SF1001",
            "logistics": [
                {"time": "2026-08-21 09:00", "node": "已揽收"},
                {"time": "2026-08-21 18:30", "node": "运输中"},
            ],
        },
        {
            "order_id": "ORD-20260802",
            "customer_id": "C002",
            "product_id": "P002",
            "status": "已发货",
            "created_at": "2026-08-20",
            "amount": 329.0,
            "tracking_no": "SF1002",
            "logistics": [
                {"time": "2026-08-21 10:00", "node": "已揽收"},
                {"time": "2026-08-21 20:00", "node": "运输中"},
            ],
        },
        {
            "order_id": "ORD-20260803",
            "customer_id": "C003",
            "product_id": "P003",
            "status": "待发货",
            "created_at": "2026-08-21",
            "amount": 89.0,
            "tracking_no": "",
            "logistics": [],
        },
    ],
    "products.json": [
        {"product_id": "P001", "name": "便携榨汁杯", "colors": ["白色", "蓝色"], "price": 199, "stock": 120, "refundable": True},
        {"product_id": "P002", "name": "无线降噪耳机", "colors": ["黑色", "白色"], "price": 329, "stock": 80, "refundable": True},
        {"product_id": "P003", "name": "智能保温杯", "colors": ["银色", "黑色"], "price": 89, "stock": 200, "refundable": True},
    ],
    "policies.json": {
        "shipping": "默认48小时内发出，偏远地区顺延",
        "refund": "签收后7天内支持七天无理由退货（不影响二次销售）",
        "exchange": "商品质量问题支持15天内换货",
        "after_sales": "1年质保，非人为损坏免费维修",
    },
    "customers.json": [
        {
            "customer_id": "C001",
            "name": "王女士",
            "history": [
                {"time": "2026-08-19", "question": "这个杯子可以进洗碗机吗？", "answer": "可以的亲，杯身可以进洗碗机，盖子建议手洗。"}
            ],
        },
        {
            "customer_id": "C002",
            "name": "李先生",
            "history": [{"time": "2026-08-18", "question": "耳机有保修吗？", "answer": "有的，支持一年质保。"}],
        },
        {
            "customer_id": "C003",
            "name": "张女士",
            "history": [{"time": "2026-08-17", "question": "什么时候发货？", "answer": "48小时内发出哦。"}],
        },
    ],
}


class ToolRegistry:
    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self.orders = self._load("orders.json")
        self.products = self._load("products.json")
        self.policies = self._load("policies.json")
        self.customers = self._load("customers.json")
        self.tools = {
            "get_order": self.get_order,
            "get_logistics": self.get_logistics,
            "get_product": self.get_product,
            "check_policy": self.check_policy,
            "search_customer_history": self.search_customer_history,
        }

    def _load(self, name: str):
        path = self.data_dir / name
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
        self.data_dir.mkdir(parents=True, exist_ok=True)
        data = DEFAULT_DATA[name]
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return data

    # ------------------------------------------------------------- 工具
    def get_order(self, order_id: str | None):
        if not order_id:
            return None
        for o in self.orders:
            if o["order_id"] == order_id:
                return o
        return None

    def get_logistics(self, tracking_no: str | None):
        if not tracking_no:
            return None
        for o in self.orders:
            if o.get("tracking_no") == tracking_no:
                return o.get("logistics", [])
        return None

    def get_product(self, product_id: str | None):
        if not product_id:
            return None
        for p in self.products:
            if p["product_id"] == product_id:
                return p
        return None

    def check_policy(self, policy_type: str | None):
        if not policy_type:
            return None
        return self.policies.get(policy_type)

    def search_customer_history(self, customer_id: str | None):
        if not customer_id:
            return None
        for c in self.customers:
            if c["customer_id"] == customer_id:
                return c
        return None

    # ------------------------------------------------------------- 上下文
    def fetch_context(self, text: str, order_id: str | None = None, intent: str = "") -> dict:
        if not order_id:
            order_id = extract_order_id(text) or None
        ctx = {
            "intent": intent,
            "order": None,
            "logistics": None,
            "product": None,
            "policy": {},
            "customer": None,
            "tool_calls": [],
        }
        order = self.get_order(order_id)
        if order:
            ctx["tool_calls"].append("get_order")
            ctx["order"] = order
            if intent in ("logistics", "complaint", "general"):
                ctx["tool_calls"].append("get_logistics")
                ctx["logistics"] = order.get("logistics", [])
            ctx["product"] = self.get_product(order.get("product_id"))
            if ctx["product"]:
                ctx["tool_calls"].append("get_product")
            if intent in ("complaint", "refund"):
                ctx["customer"] = self.search_customer_history(order.get("customer_id"))
                if ctx["customer"]:
                    ctx["tool_calls"].append("search_customer_history")
        elif intent == "product":
            m = re.search(r"(P\d+)", text or "")
            if m:
                ctx["product"] = self.get_product(m.group(1))
                if ctx["product"]:
                    ctx["tool_calls"].append("get_product")
        for policy_type in policy_types_for_intent(intent):
            policy = self.check_policy(policy_type)
            if policy:
                ctx["policy"][policy_type] = policy
                ctx["tool_calls"].append(f"check_policy:{policy_type}")
        return ctx
