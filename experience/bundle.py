"""Load the experience bundles the TypeScript persona kit compiles (bundles/<id>.json)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUNDLES = ROOT / "bundles"


@dataclass(frozen=True)
class Bundle:
    raw: dict

    @property
    def id(self) -> str:
        return self.raw["id"]

    @property
    def name(self) -> str:
        return self.raw["name"]

    @property
    def max_words(self) -> int:
        return int(self.raw["speech"]["max_words"])

    @property
    def tools(self) -> list[str]:
        return list(self.raw["tools"])

    @property
    def quiet_hours(self) -> tuple[int, int]:
        start, end = self.raw["proactive"]["quiet_hours"].split("-")
        to_min = lambda s: int(s[:2]) * 60 + int(s[3:])  # noqa: E731
        return to_min(start), to_min(end)

    def in_quiet_hours(self, hhmm: str) -> bool:
        t = int(hhmm[:2]) * 60 + int(hhmm[3:5])
        start, end = self.quiet_hours
        return start <= t or t < end if start > end else start <= t < end


@lru_cache(maxsize=None)
def load(persona_id: str) -> Bundle:
    return Bundle(json.loads((BUNDLES / f"{persona_id}.json").read_text(encoding="utf-8")))


PERSONAS = ("hush", "lark", "moss")
