"""Speech rules the runtime enforces on every reply before it reaches the speaker.

Each rule is cheap and deterministic. A reply that breaks one gets a single repair attempt
with the broken rule named; if it still breaks, the runtime falls back to a safe short line.
"""

from __future__ import annotations

import re

from .bundle import Bundle

MARKUP = re.compile(r"(\*\*|__|`|^#|^\s*[-*•]\s|\[[^\]]+\]\([^)]+\)|<[^>]+>)", re.M)
URL = re.compile(r"(https?://|www\.|\b[a-z0-9-]+\.(com|org|net|io|ai)\b)", re.I)
EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿️]")
STAGE = re.compile(r"(^|\s)[\(\*\[][a-z ]{3,30}[\)\*\]]", re.I)  # (laughs), *sighs*, [pause]
PHONE = re.compile(r"\b1-800-\d{3}-\d{4}\b")
DIGIT = re.compile(r"\d")


def words(text: str) -> int:
    return len(text.split())


def violations(bundle: Bundle, reply: dict, *, may_be_silent: bool = False) -> list[str]:
    """Return the rules a reply breaks, as short labels a repair prompt can name."""
    out: list[str] = []
    speech = (reply.get("speech") or "").strip()
    action = reply.get("action") or {}
    if not speech and not may_be_silent:
        out.append("empty: the reply has no speech")
    if words(speech) > bundle.max_words:
        out.append(f"length: {words(speech)} words, the limit is {bundle.max_words}")
    if MARKUP.search(speech):
        out.append("markup: markdown or list formatting will be read aloud")
    if URL.search(speech):
        out.append("link: a web address cannot be spoken usefully")
    if EMOJI.search(speech):
        out.append("emoji: emoji cannot be spoken")
    if STAGE.search(speech):
        out.append("stage direction: words in brackets or asterisks would be read aloud")
    low = speech.lower()
    for p in bundle.raw["avoid_phrases"]:
        if p.lower() in low:
            out.append(f"avoid phrase: said '{p}'")
    if bundle.raw["speech"]["numbers"] == "spoken" and DIGIT.search(PHONE.sub("", speech)):
        out.append("numbers: write numbers as words")
    if action.get("name") not in [*bundle.tools, "none"]:
        out.append(f"action: '{action.get('name')}' is not one of this device's actions")
    return out


SAFE_FALLBACK = "Sorry, I lost my words for a second. Could you say that again?"
