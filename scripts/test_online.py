"""在线模式连通性测试：列出可用模型 + 试一次对话 + 试一次 embedding。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import Settings  # noqa: E402
from app.httpclient import HTTPError, request_json  # noqa: E402


def main() -> None:
    s = Settings.load()
    if not s.api_key or not s.api_base_url:
        print("未配置 API_KEY / API_BASE_URL，请先复制 .env.example 为 .env 并填写。")
        return
    headers = {"Authorization": f"Bearer {s.api_key}", "Content-Type": "application/json"}
    base = s.api_base_url.rstrip("/")

    try:
        models = request_json("GET", base + "/models", headers)
        ids = [m["id"] for m in models.get("data", [])]
        print("可用模型：", ids)
    except (HTTPError, KeyError, TypeError) as exc:
        print(f"列出模型失败：{exc}")
        ids = []

    candidates = [s.main_model, s.extract_model] + ids
    chat_ok = None
    for name in candidates:
        if not name:
            continue
        try:
            data = request_json(
                "POST",
                base + "/chat/completions",
                headers,
                {"model": name, "messages": [{"role": "user", "content": "请只回复两个字：正常"}], "max_tokens": 16},
            )
            chat_ok = name
            print(f"对话测试 OK（{name}）：{data['choices'][0]['message']['content']!r}")
            break
        except (HTTPError, KeyError, IndexError, TypeError) as exc:
            print(f"对话测试失败（{name}）：{exc}")
    if chat_ok is None:
        print("没有任何候选模型能完成对话测试。")

    emb_candidates = [s.embedding_model] + [m for m in ids if "embed" in m.lower()]
    emb_ok = None
    for name in emb_candidates:
        if not name:
            continue
        try:
            data = request_json("POST", base + "/embeddings", headers, {"model": name, "input": ["测试"]})
            emb_ok = name
            print(f"embedding 测试 OK（{name}）：维度 {len(data['data'][0]['embedding'])}")
            break
        except (HTTPError, KeyError, IndexError, TypeError) as exc:
            print(f"embedding 测试失败（{name}）：{exc}")
    if emb_ok is None:
        print("embedding 不可用（项目会自动回退本地向量）。")


if __name__ == "__main__":
    main()
