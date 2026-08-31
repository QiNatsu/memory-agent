"""评测案例集：保留旧 5 轮基线，并提供更贴近客服现场的多场景案例。"""

from __future__ import annotations

LEGACY_ROUNDS = [
    {
        "name": "R1 冷启动",
        "msg": "我的快递什么时候到？都等三天了！订单号 ORD-20260801",
        "order": "ORD-20260801",
    },
    {
        "name": "R2 用户纠正",
        "msg": "我的包裹到哪了？订单号 ORD-20260802",
        "order": "ORD-20260802",
        "edit": "亲，不好意思让您久等了～您的订单将在48小时内发出，目前物流正在转运中，请您留意物流更新哦。",
    },
    {
        "name": "R3 同类复用",
        "msg": "快递到哪了？订单号 ORD-20260804",
        "order": "ORD-20260804",
        "expect_policy": True,
    },
    {
        "name": "R4 变体投诉",
        "msg": "太慢了！都三天了还没到，我要投诉！订单号 ORD-20260805",
        "order": "ORD-20260805",
        "complaint": True,
    },
    {
        "name": "R5 再复用",
        "msg": "我的包裹什么时候到？订单号 ORD-20260806",
        "order": "ORD-20260806",
        "expect_policy": True,
    },
]


REALISTIC_CASES = [
    {
        "name": "M1 多轮物流催单",
        "scenario": "logistics",
        "turns": [
            {
                "msg": "我的快递什么时候到？都等三天了！",
                "expect_order_request": True,
            },
            {
                "msg": "订单号 ORD-20260801",
                "order": "ORD-20260801",
                "expect_policy": True,
            },
        ],
    },
    {
        "name": "M2 客服纠正后沉淀物流口径",
        "scenario": "logistics",
        "msg": "我的包裹到哪了？订单号 ORD-20260802",
        "order": "ORD-20260802",
        "edit": "亲，不好意思让您久等了～您的订单将在48小时内发出，目前物流正在转运中，请您留意物流更新哦。",
    },
    {
        "name": "M3 退款政策咨询",
        "scenario": "refund",
        "msg": "这个杯子可以退货吗？订单号 ORD-20260803",
        "order": "ORD-20260803",
        "expect_refund_policy": True,
    },
    {
        "name": "M4 售后投诉升级",
        "scenario": "complaint",
        "msg": "质量太差了我要投诉！订单号 ORD-20260801",
        "order": "ORD-20260801",
        "complaint": True,
        "expect_after_sales": True,
        "edit": "亲，非常抱歉给您带来不好的体验。我已经为您核实订单和售后政策，会优先跟进处理，并根据情况提供补偿方案。",
    },
    {
        "name": "M5 商品规格咨询",
        "scenario": "product",
        "msg": "P001 还有什么颜色？价格多少？",
        "expect_product_info": True,
    },
    {
        "name": "M6 价格优惠咨询",
        "scenario": "price",
        "msg": "这个耳机最近会降价吗？有没有优惠券？",
        "expect_price_answer": True,
    },
    {
        "name": "M7 复用物流口径",
        "scenario": "logistics",
        "msg": "快递到哪了？订单号 ORD-20260801",
        "order": "ORD-20260801",
        "expect_policy": True,
        "expect_memory_reuse": True,
    },
]


CASE_SETS = {
    "legacy": LEGACY_ROUNDS,
    "realistic": REALISTIC_CASES,
}

DEFAULT_CASE_SET = "realistic"


def get_case_set(name: str | None = None) -> list[dict]:
    key = name or DEFAULT_CASE_SET
    if key not in CASE_SETS:
        allowed = ", ".join(sorted(CASE_SETS))
        raise ValueError(f"unknown case set: {key}. allowed: {allowed}")
    return [dict(case) for case in CASE_SETS[key]]


def flatten_cases(cases: list[dict]) -> list[dict]:
    """把单轮/多轮案例统一展开为逐轮记录定义，供指标函数复用。"""
    rounds: list[dict] = []
    for case in cases:
        turns = case.get("turns") or [case]
        multi = len(turns) > 1
        for idx, turn in enumerate(turns, start=1):
            item = {k: v for k, v in case.items() if k != "turns"}
            item.update(turn)
            item["case"] = case["name"]
            item["turn_index"] = idx
            item["is_multi_turn"] = multi
            if multi:
                item["name"] = f"{case['name']} T{idx}"
            rounds.append(item)
    return rounds
