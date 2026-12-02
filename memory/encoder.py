"""The memory encoder: four stages from a finished conversation to scoped memories.

1. extract   Claude reads the session and proposes candidate memories, each with the person's exact words as evidence.
2. police    Rules drop anything the persona must never store, anything below the confidence floor, and anything
             whose evidence is not really in what the person said. The model proposes; the rules decide.
3. resolve   Each survivor is matched to existing memories by slot (and by embedding similarity). Same value: it is
             reinforced. New value for the same slot: the old one goes stale and links to the new one.
4. scope     Categories the persona shares across devices become 'shared'; everything else stays on that device.
"""

from __future__ import annotations

import json
import os
import re
import time

from experience.bundle import Bundle
from experience.respond import _usage, cost

from .embed import cosine
from .store import Store

MODEL = os.environ.get("MEMORY_MODEL", "claude-opus-5-5")
CONFIDENCE_FLOOR = 0.6
SAME_SLOT_SIM = 0.86

# Belt and braces for never_store: patterns that are never kept, whatever the model says.
SENSITIVE = [
    re.compile(r"\b\d{1,5}\s+[A-Z][a-z]+\s+(Road|Rd|Street|St|Avenue|Ave|Lane|Ln|Drive|Dr|Court|Ct|Way|Boulevard|Blvd)\b"),
    re.compile(r"\b\d{2}\s*-\s*\d{2}\s*-\s*\d{2}\b"),  # body measurements like 34-28-38
    re.compile(r"\b(diagnos\w*|migraine\w*|depress\w*|anxiety|diabet\w*|medication|prescri\w*|therap\w*|pregnan\w*|cancer|surgery|blood pressure)\b", re.I),
    re.compile(r"\b(salary|debt|credit card|bank account|mortgage|loan)\b", re.I),
]


def _schema(bundle: Bundle) -> dict:
    cats = [*bundle.raw["memory"]["remember"], *bundle.raw["memory"]["never_store"], "other"]
    item = {
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "One short third-person statement of the current fact, e.g. 'Takes oat milk in coffee'. Current value only."},
            "slot": {"type": "string", "description": "A short, reusable name for what this is about, e.g. 'coffee milk', 'favorite color', 'name'. Same thing, same slot."},
            "category": {"type": "string", "enum": cats},
            "evidence": {"type": "string", "description": "The person's exact words this comes from, copied verbatim, short."},
            "confidence": {"type": "number", "description": "0 to 1: how clearly the person stated this as true about themselves now."},
        },
        "required": ["text", "slot", "category", "evidence", "confidence"],
        "additionalProperties": False,
    }
    return {"type": "object", "properties": {"memories": {"type": "array", "items": item}}, "required": ["memories"], "additionalProperties": False}


SYSTEM = """You turn one finished conversation between a person and a voice device into memories the device keeps about that person.

Propose a memory only for something the person said is true about themselves now: a preference, a routine, their name,
a plan, something they found or did. Each memory is one short statement of the current value; never mention an old value.
If the person corrects or changes something ("actually", "not anymore", "I'm over it", "these days"), propose only the new value.
You are shown what is already remembered. If a memory is a new value for one of those, reuse that exact slot name so the
old value is retired: a new favorite band replaces the old favorite band, a new go-to look replaces the old one.
Propose at most one memory per slot.
Do not propose: things about other people, hypotheticals, jokes, questions, things the device said, or passing moods.
Put health, money, body measurements and home or work addresses in their never-store category if one fits, so they can be dropped.
Copy the evidence exactly from the person's own words. If nothing is worth remembering, return an empty list."""


def transcript_text(session: dict) -> str:
    who = {"user": "Person", "device": "Device"}
    return "\n".join(f"{who[s]}: {t}" for s, t in session["turns"])


def known_block(existing: list) -> str:
    if not existing:
        return "Already remembered: nothing yet."
    return "Already remembered (slot: memory):\n" + "\n".join(f"- {m.slot}: {m.text}" for m in existing)


def extract(bundle: Bundle, session: dict, client, existing: list | None = None) -> tuple[list[dict], dict]:
    acc = {"input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0, "cache_write_tokens": 0}
    msg = client.beta.messages.create(
        model=MODEL,
        max_tokens=4000,
        system=[{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": f"Device: {bundle.name} ({bundle.raw['device']['kind']}). Date: {session['date']}.\n\n{known_block(existing or [])}\n\n{transcript_text(session)}"}],
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": _schema(bundle)}},
    )
    _usage(msg, acc)
    if msg.stop_reason == "refusal":
        raise RuntimeError("model declined the request")
    out = json.loads(next(b.text for b in msg.content if b.type == "text"))
    return out["memories"], acc


def _plain(text: str) -> str:
    text = text.lower().replace("\u2019", "'")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9' ]", " ", text)).strip()


def _said(session: dict) -> str:
    return _plain(" ".join(t for s, t in session["turns"] if s == "user"))


def police(bundle: Bundle, session: dict, candidates: list[dict]) -> tuple[list[dict], list[dict]]:
    """Return (kept, dropped). Every drop carries its reason, for the run log."""
    never = set(bundle.raw["memory"]["never_store"])
    said = _said(session)
    kept, dropped = [], []
    for c in candidates:
        ev = _plain(c["evidence"])
        reason = ""
        if c["category"] in never:
            reason = f"never store: {c['category']}"
        elif any(p.search(c["text"]) or p.search(c["evidence"]) for p in SENSITIVE):
            reason = "sensitive pattern"
        elif c["confidence"] < CONFIDENCE_FLOOR:
            reason = f"confidence {c['confidence']:.2f}"
        elif not ev or ev not in said:
            reason = "evidence not in the person's words"
        (dropped if reason else kept).append({**c, "drop_reason": reason} if reason else c)
    return kept, dropped


def _slot(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", s.lower()).strip()


def one_per_slot(kept: list[dict]) -> list[dict]:
    """Two candidates for the same slot from one session are one fact said twice: keep the clearest, most specific.
    Without this, the second would retire the first as if it were an update."""
    best: dict[str, dict] = {}
    for c in kept:
        k = _slot(c["slot"])
        if k not in best or (c["confidence"], len(c["text"])) > (best[k]["confidence"], len(best[k]["text"])):
            best[k] = c
    return list(best.values())


def resolve_and_store(store: Store, bundle: Bundle, user_id: str, session: dict, kept: list[dict], embed) -> list[dict]:
    """Stages 3 and 4. Returns a log of what happened to each memory."""
    shared = set(bundle.raw["memory"]["share_across_devices"])
    log = []
    for c in one_per_slot(kept):
        scope = "shared" if c["category"] in shared else f"device:{bundle.id}"
        existing = [m for m in store.active(user_id) if m.scope == scope]
        same = [m for m in existing if _slot(m.slot) == _slot(c["slot"])]
        if not same and existing:
            vecs = embed([c["slot"] + ": " + c["text"]] + [m.slot + ": " + m.text for m in existing])
            sims = [cosine(vecs[0], v) for v in vecs[1:]]
            best = max(range(len(existing)), key=lambda i: sims[i])
            if sims[best] >= SAME_SLOT_SIM:
                same = [existing[best]]
        dup = [m for m in same if m.text.strip().lower() == c["text"].strip().lower()]
        if dup:
            store.touch(dup[0].id)
            log.append({"text": c["text"], "action": "reinforced", "id": dup[0].id})
            continue
        new_id = store.add({"user_id": user_id, "text": c["text"], "slot": c["slot"], "category": c["category"], "scope": scope,
                            "persona": bundle.id, "evidence": c["evidence"], "session_date": session["date"]})
        for m in same:
            store.supersede(m.id, new_id)
            log.append({"text": m.text, "action": "stale", "id": m.id, "superseded_by": new_id})
        log.append({"text": c["text"], "action": "added", "id": new_id, "scope": scope})
    return log


def encode_session(store: Store, bundle: Bundle, user_id: str, session: dict, client, embed) -> dict:
    t0 = time.time()
    candidates, acc = extract(bundle, session, client, store.visible_to(user_id, bundle.id))
    kept, dropped = police(bundle, session, candidates)
    log = resolve_and_store(store, bundle, user_id, session, kept, embed)
    acc["cost_usd"] = cost(acc)
    acc["latency_s"] = round(time.time() - t0, 2)
    return {"candidates": len(candidates), "dropped": dropped, "log": log, "usage": acc}


def recall(store: Store, user_id: str, persona: str, query: str, embed, top_k: int = 5) -> list[str]:
    from .retrieve import search

    mems = store.visible_to(user_id, persona)
    docs = [f"{m.text} ({m.slot})" for m in mems]
    pinned = [i for i, m in enumerate(mems) if _slot(m.slot) == "name"]
    return [mems[i].text for i in search(query, docs, embed, top_k, pinned)]
