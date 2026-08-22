"""极简 OpenAI 兼容 HTTP 客户端（标准库实现，零额外依赖）。"""

from __future__ import annotations

import json
import urllib.error
import urllib.request


class HTTPError(RuntimeError):
    pass


def request_json(method: str, url: str, headers: dict, payload: dict | None = None, timeout: int = 90):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            return json.loads(body) if body else None
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise HTTPError(f"HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise HTTPError(f"网络错误: {exc.reason}") from exc
