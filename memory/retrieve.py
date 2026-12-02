"""Hybrid retrieval: BM25 over the memory text and slot, embedding similarity, fused with reciprocal rank fusion.

Keyword search catches exact names ("Bill Evans", "Hollow Creek"); embeddings catch paraphrase
("something calm to listen to" -> "late-night jazz piano"). Fusion keeps both without tuning weights.
"""

from __future__ import annotations

import re

from rank_bm25 import BM25Okapi

from .embed import cosine

STOP = set("a an the i im i'm me my you your to of and or for in on at is it this that do does what should something some".split())


def _stem(w: str) -> str:
    """Just enough stemming that 'walks' finds 'walk' and 'prints' finds 'print'."""
    for suf in ("ing", "es", "s"):
        if len(w) > len(suf) + 3 and w.endswith(suf) and not w.endswith("ss"):
            return w[: -len(suf)]
    return w


def tokens(text: str) -> list[str]:
    return [_stem(w) for w in re.findall(r"[a-z0-9']+", text.lower()) if w not in STOP]


def rrf(rankings: list[list[int]], k: int = 60) -> dict[int, float]:
    score: dict[int, float] = {}
    for ranking in rankings:
        for rank, idx in enumerate(ranking):
            score[idx] = score.get(idx, 0.0) + 1.0 / (k + rank + 1)
    return score


def search(query: str, docs: list[str], embed, top_k: int = 5, pinned: list[int] | None = None) -> list[int]:
    """Return indexes of the top_k docs. pinned docs (like the user's name) always come first."""
    if not docs:
        return []
    pinned = [i for i in (pinned or []) if i < len(docs)]
    bm = BM25Okapi([tokens(d) or ["_"] for d in docs])
    scores = bm.get_scores(tokens(query) or ["_"])
    by_kw = [i for i in sorted(range(len(docs)), key=lambda i: -scores[i]) if scores[i] > 0]
    vecs = embed([query] + docs)
    sims = [cosine(vecs[0], v) for v in vecs[1:]]
    by_vec = sorted(range(len(docs)), key=lambda i: -sims[i])
    fused = rrf([by_kw, by_vec])
    order = pinned + [i for i in sorted(fused, key=lambda i: -fused[i]) if i not in pinned]
    return order[:top_k]
