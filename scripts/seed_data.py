"""生成模拟数据（订单/物流/产品/政策/顾客），写入 data/ 目录。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"

CUSTOMERS = [
    {"customer_id": f"C{i:03d}", "name": name, "history": history}
    for i, (name, history) in enumerate(
        [
            ("王女士", [{"time": "2026-08-19", "question": "这个杯子可以进洗碗机吗？", "answer": "可以的亲，杯身可以进洗碗机，盖子建议手洗。"}]),
            ("李先生", [{"time": "2026-08-18", "question": "耳机有保修吗？", "answer": "有的，支持一年质保。"}]),
            ("张女士", [{"time": "2026-08-17", "question": "什么时候发货？", "answer": "48小时内发出哦。"}]),
            ("赵先生", [{"time": "2026-08-16", "question": "能开发票吗？", "answer": "可以的，下单备注抬头即可。"}]),
            ("陈女士", [{"time": "2026-08-15", "question": "保温杯漏水吗？", "answer": "密封性很好，倒置不漏水。"}]),
        ],
        start=1,
    )
]

PRODUCTS = [
    {"product_id": "P001", "name": "便携榨汁杯", "colors": ["白色", "蓝色"], "price": 199, "stock": 120, "refundable": True},
    {"product_id": "P002", "name": "无线降噪耳机", "colors": ["黑色", "白色"], "price": 329, "stock": 80, "refundable": True},
    {"product_id": "P003", "name": "智能保温杯", "colors": ["银色", "黑色"], "price": 89, "stock": 200, "refundable": True},
    {"product_id": "P004", "name": "桌面加湿器", "colors": ["粉色", "白色"], "price": 129, "stock": 60, "refundable": True},
    {"product_id": "P005", "name": "智能台灯", "colors": ["白色", "灰色"], "price": 259, "stock": 45, "refundable": True},
    {"product_id": "P006", "name": "充电宝 20000mAh", "colors": ["黑色", "蓝色"], "price": 159, "stock": 150, "refundable": True},
]

POLICIES = {
    "shipping": "默认48小时内发出，偏远地区顺延",
    "refund": "签收后7天内支持七天无理由退货（不影响二次销售）",
    "exchange": "商品质量问题支持15天内换货",
    "after_sales": "1年质保，非人为损坏免费维修",
}

ORDERS = []
_statuses = ["已发货", "待发货", "已签收", "运输中"]
_tracking = ["SF1001", "SF1002", "SF1003", "SF1004", "SF1005", "SF1006", "SF1007", "SF1008"]
_nodes = [("已揽收", "2026-08-21 09:00"), ("运输中", "2026-08-21 18:30"), ("派送中", "2026-08-22 08:00")]

for i in range(1, 13):
    customer = CUSTOMERS[i % len(CUSTOMERS)]
    product = PRODUCTS[i % len(PRODUCTS)]
    if i == 3:
        status = "待发货"
    elif i in (1, 2):
        status = "已发货"
    else:
        status = _statuses[i % len(_statuses)]
    logistics = []
    if status in ("已发货", "运输中", "已签收"):
        node_count = 2 if i in (1, 2) else (1 if status == "已发货" else (2 if status == "运输中" else 3))
        logistics = [
            {"time": _nodes[j][1], "node": _nodes[j][0]}
            for j in range(min(node_count, len(_nodes)))
        ]
    ORDERS.append(
        {
            "order_id": f"ORD-202608{i:02d}",
            "customer_id": customer["customer_id"],
            "product_id": product["product_id"],
            "status": status,
            "created_at": f"2026-08-{10 + i % 10:02d}",
            "amount": float(product["price"]),
            "tracking_no": _tracking[i % len(_tracking)] if logistics else "",
            "logistics": logistics,
        }
    )


def main() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    for name, data in {
        "customers.json": CUSTOMERS,
        "products.json": PRODUCTS,
        "policies.json": POLICIES,
        "orders.json": ORDERS,
    }.items():
        path = DATA_DIR / name
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"已生成 {path.name}（{len(data)} 条）")


if __name__ == "__main__":
    main()
