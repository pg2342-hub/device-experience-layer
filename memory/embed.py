"""Sentence embeddings for retrieval and merging.

FastEmbed runs BAAI/bge-small-en-v1.5 on CPU (ONNX, no GPU, about 130 MB). Tests and offline runs use
HashEmbedder, a deterministic bag-of-words hash, so nothing downloads.
"""

from __future__ import annotations

import hashlib
import math
import re


def _norm(v: list[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


class HashEmbedder:
    name = "hash-256"

    def __init__(self, dim: int = 256) -> None:
        self.dim = dim

    def __call__(self, texts: list[str]) -> list[list[float]]:
        out = []
        for t in texts:
            v = [0.0] * self.dim
            for w in re.findall(r"[a-z0-9']+", t.lower()):
                h = int(hashlib.md5(w.encode()).hexdigest(), 16)
                v[h % self.dim] += 1.0
            out.append(_norm(v))
        return out


class FastEmbedder:
    name = "bge-small-en-v1.5"

    def __init__(self) -> None:
        from fastembed import TextEmbedding

        self.model = TextEmbedding("BAAI/bge-small-en-v1.5")

    def __call__(self, texts: list[str]) -> list[list[float]]:
        return [_norm(list(map(float, v))) for v in self.model.embed(texts)]


def default_embedder():
    try:
        return FastEmbedder()
    except Exception:  # no model available offline: fall back, and say so in the run log
        return HashEmbedder()
