"""向量化：API embedding 优先；离线用字符 bigram 局部向量兜底。"""

from __future__ import annotations

import re
import zlib

import numpy as np

from .config import Settings
from .httpclient import HTTPError, request_json

LOCAL_DIM = 256


class Embedder:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._headers = {"Content-Type": "application/json"}
        self._api_failed = False
        if settings.api_key:
            self._headers["Authorization"] = f"Bearer {settings.api_key}"

    @property
    def offline(self) -> bool:
        return self.settings.offline or not self.settings.api_key

    def embed(self, texts: list[str]) -> np.ndarray:
        if not self.offline and not self._api_failed:
            url = self.settings.api_base_url.rstrip("/") + "/embeddings"
            try:
                data = request_json(
                    "POST", url, self._headers, {"model": self.settings.embedding_model, "input": texts}
                )
                return np.asarray([d["embedding"] for d in data["data"]], dtype=np.float32)
            except (HTTPError, KeyError, IndexError, TypeError):
                self._api_failed = True
        return self._local_embed(texts)

    def embed_one(self, text: str) -> np.ndarray:
        return self.embed([text])[0]

    def _local_embed(self, texts: list[str]) -> np.ndarray:
        out = []
        for t in texts:
            vec = np.zeros(LOCAL_DIM, dtype=np.float32)
            norm = re.sub(r"\s+", "", t or "")
            grams = [norm[i : i + 2] for i in range(max(0, len(norm) - 1))]
            if not grams:
                grams = [norm]
            for g in grams:
                vec[zlib.crc32(g.encode("utf-8")) % LOCAL_DIM] += 1.0
            n = float(np.linalg.norm(vec))
            out.append(vec / n if n > 0 else vec)
        return np.stack(out)
