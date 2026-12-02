"""The common shortcut the encoder is measured against: keep every line the person said, and search it.

No extraction, no policy, no conflict handling, no device scopes. Same hybrid search, same top five.
"""

from __future__ import annotations

from .retrieve import search


class TranscriptMemory:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def add_session(self, session: dict) -> None:
        self.lines += [t for s, t in session["turns"] if s == "user"]

    def recall(self, query: str, embed, top_k: int = 5) -> list[str]:
        return [self.lines[i] for i in search(query, self.lines, embed, top_k)]
