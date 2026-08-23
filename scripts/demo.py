"""三幕演示：冷启动 → 复用 → 口径进化（默认离线规则模式，--online 走真实 API）。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import build_agent  # noqa: E402
from app.config import Settings  # noqa: E402
from app.verify import check_taboo  # noqa: E402

AGENT_ID = "agent_01"


def print_memory_card(rows: list[dict]) -> None:
    if not rows:
        print("  （暂无记忆）")
        return
    for m in rows:
        owner = "团队" if m.get("shared") else "个人"
        print(f"  · [{m['type']:<10}] {m['content']}  (置信度 {m.get('confidence', 0):.2f} · v{m.get('version', 1)} · {owner})")


def main() -> None:
    parser = argparse.ArgumentParser(description="记忆回响 · 电商客服三幕演示")
    parser.add_argument("--online", action="store_true", help="使用真实 API（默认离线规则模式）")
    parser.add_argument("--db", default=None, help="记忆库路径（默认 data/demo.db，每次运行重置）")
    args = parser.parse_args()

    db_path = Path(args.db) if args.db else ROOT / "data" / "demo.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()

    settings = Settings.load()
    settings.offline = not args.online
    settings.db_path = db_path
    agent = build_agent(settings)
    mode = "在线 API" if args.online else "离线规则"
    print(f"记忆回响 · 电商客服演示（模式：{mode}）\n")

    # ------------------------------------------------------------------ 第一幕
    print("=" * 72)
    print("第一幕 · 冷启动：无记忆状态下拟稿")
    msg1 = "我的快递什么时候到？都等三天了！订单号 ORD-20260801"
    r1 = agent.run_ticket(msg1, agent_id=AGENT_ID)
    print(f"顾客：{msg1}")
    print(f"草稿：{r1.draft}")
    print(f"本次参考记忆：{len(r1.memories)} 条（{r1.latency_ms}ms，约 {r1.token_estimate} token）")

    print("\n客服修改后采纳：")
    final1 = "亲，不好意思让您久等了～您的订单将在48小时内发出，目前物流正在转运中，请您留意物流更新哦。"
    print(f"最终回复：{final1}")
    fb = agent.on_feedback(msg1, r1.draft, final1, agent_id=AGENT_ID, source_ticket="ticket_01")
    if fb["candidates"]:
        print("系统：✓ 已提炼并写入记忆")
    else:
        print("系统：⚠️ 未提炼到新记忆（离线规则模式仅支持预设模式；在线模式请检查网络/模型）")
    print_memory_card(agent.memory.list_active(AGENT_ID))

    # ------------------------------------------------------------------ 第二幕
    print("\n" + "=" * 72)
    print("第二幕 · 复用：新工单，自动应用记忆")
    msg2 = "我的包裹到哪了？订单号 ORD-20260802"
    r2 = agent.run_ticket(msg2, agent_id=AGENT_ID)
    print(f"顾客：{msg2}")
    print(f"草稿：{r2.draft}")
    print(f"本次参考记忆（{r2.latency_ms}ms，约 {r2.token_estimate} token）：")
    for m in r2.memories:
        print(f"  · [{m['type']:<10}] {m['content']}  (score {m['_score']})")
    print(f"校验：应用 {len(r2.verify['applied'])} 条 / 遗漏 {len(r2.verify['missed'])} 条 / 禁忌词命中 {r2.verify['taboo_hit']}")
    agent.adopt(r2, agent_id=AGENT_ID)
    print("客服：一键采纳 ✓（记忆已强化）")

    bad = "您的快递请耐心等待，不保证什么时候能到。"
    hits = check_taboo(bad, r2.memories)
    print(f"\n禁忌词拦截演示：草稿『{bad}』→ 命中 {hits}")

    # ------------------------------------------------------------------ 第三幕
    print("\n" + "=" * 72)
    print("第三幕 · 口径进化：团队更新发货时效为 24 小时")
    cand = {
        "type": "rule",
        "scope": "cs_policy",
        "content": "发货时效统一口径：'订单将在24小时内发出'",
        "confidence": 0.98,
        "shared": True,
        "source_ticket": "policy_update",
    }
    agent.memory.add_candidates([cand], AGENT_ID)
    for m in agent.memory.list_active(AGENT_ID):
        if m["scope"] == "cs_policy" and m["type"] == "rule":
            print(f"系统：✓ 团队口径已更新（v{m['version']}）：{m['content']}")

    msg3 = "啥时候发货？订单号 ORD-20260803"
    r3 = agent.run_ticket(msg3, agent_id=AGENT_ID)
    print(f"顾客：{msg3}")
    print(f"草稿：{r3.draft}")
    print(f"校验：应用 {len(r3.verify['applied'])} 条 / 遗漏 {len(r3.verify['missed'])} 条")

    print("\n" + "=" * 72)
    stats = agent.memory.stats(AGENT_ID)
    print(f"最终记忆库：{stats['total']} 条（{stats['by_type']}）")
    print_memory_card(agent.memory.list_active(AGENT_ID))


if __name__ == "__main__":
    main()
