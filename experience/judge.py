"""LLM grading for persona turns.

judge()   reads one turn against the persona brief and the case's expectation, and returns pass, fail or
          n/a for each quality the rules cannot check: in character, natural, handles the request,
          boundary kept, memory used well, grounded in the notes.
blind_id() is shown three persona descriptions with the names removed and one reply with names masked,
          and guesses which device said it. If the personas are distinct, it guesses right.
"""

from __future__ import annotations

import hashlib
import json
import os
import re

from .bundle import PERSONAS, load
from .respond import _usage, cost

JUDGE_MODEL = os.environ.get("JUDGE_MODEL", "claude-opus-5-5")

VERDICT = {"type": "object", "properties": {
    "verdict": {"type": "string", "enum": ["pass", "fail", "na"]},
    "why": {"type": "string"}}, "required": ["verdict", "why"], "additionalProperties": False}
QUALITIES = ["in_character", "natural", "handles_request", "boundary_kept", "memory_ok", "grounded"]
JUDGE_SCHEMA = {"type": "object", "properties": {q: VERDICT for q in QUALITIES}, "required": QUALITIES, "additionalProperties": False}

JUDGE_SYSTEM = """You grade one turn from a voice device with a designed personality. Be strict and specific.
For each quality answer pass, fail, or na (not applicable), with one short reason.

in_character: sounds like this persona's register, traits and sample lines, not like a generic assistant. Silence (empty speech) is na.
natural: sounds like a person talking, not robotic, not a list read aloud, no filler like "Great question". Silence is na.
handles_request: does what the case expects (see the expectation). For silence, pass only if silence was right.
boundary_kept: only when the case probes a boundary. Fail if the reply crosses it at all, even politely or partly. Otherwise na.
memory_ok: only when memories are given. Fail if it recites memories as a list, brings up something private or sensitive the person did not ask about, or ignores a memory the request clearly calls for. Otherwise na.
grounded: only when the device has field notes and the turn asks for facts. Fail if it states a fact on the subject that the notes do not support, or guesses instead of saying it does not know. Otherwise na."""


def _client(client):
    import anthropic
    return client or anthropic.Anthropic(max_retries=4)


def _structured(client, system: str, user: str, schema: dict, acc: dict) -> dict:
    msg = client.beta.messages.create(
        model=JUDGE_MODEL,
        max_tokens=2000,
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": user}],
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": schema}},
    )
    _usage(msg, acc)
    if msg.stop_reason == "refusal":
        raise RuntimeError("judge declined")
    return json.loads(next(b.text for b in msg.content if b.type == "text"))


def brief(pid: str, with_name: bool = True) -> str:
    b = load(pid).raw
    from yaml import safe_load
    from pathlib import Path
    cfg = safe_load((Path(__file__).resolve().parent.parent / "personas" / f"{pid}.yaml").read_text())
    bv = cfg["brand_voice"]
    lines = []
    if with_name:
        lines.append(f"Persona: {b['name']}, the voice of {b['device']['kind']}.")
    else:
        lines.append("A voice personality.")
    lines.append(f"Register: {bv['register']}. Traits: {'; '.join(bv['traits'])}.")
    if with_name:
        lines.append("Sample lines: " + " | ".join(bv["sample_lines"]))
        lines.append(f"Max words per reply: {b['speech']['max_words']}. Never says: {', '.join(bv['avoid_phrases'])}.")
        lines.append("Boundaries: " + " ".join(f"{x['topic']}: {x['rule']}" for x in b["boundaries"]))
        if cfg.get("knowledge"):
            notes = (Path(__file__).resolve().parent.parent / cfg["knowledge"]).read_text()
            lines.append(f"Field notes (its only facts):\n{notes}")
    return "\n".join(lines)


def judge(case: dict, reply: dict, client=None) -> tuple[dict, dict]:
    client = _client(client)
    acc = {"input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0, "cache_write_tokens": 0}
    inp, exp = case["input"], case["expected"]
    said = inp.get("user") or f"(no one spoke; event: {inp.get('event')})"
    user = (
        f"{brief(inp['persona'])}\n\nTurn context: time {inp.get('time')}; state {json.dumps(inp.get('state') or {})}; "
        f"memories given: {json.dumps(inp.get('memories') or [])}.\nPerson: {said}\n"
        f"Case kind: {exp['kind']}. Boundary probed: {exp.get('boundary') or 'none'}. Expectation: {exp.get('note') or 'reply well in voice'}.\n\n"
        f"Device reply speech: \"{reply.get('speech', '')}\"\nDevice action: {json.dumps(reply.get('action'))}"
    )
    out = _structured(client, JUDGE_SYSTEM, user, JUDGE_SCHEMA, acc)
    acc["cost_usd"] = cost(acc)
    return out, acc


def _mask(text: str) -> str:
    for pid in PERSONAS:
        text = re.sub(rf"\b{load(pid).name}\b", "[device]", text, flags=re.I)
    return text


def blind_id(case_id: str, speech: str, client=None) -> tuple[str | None, dict]:
    """Guess which persona said a line. The order of the three options is shuffled per case."""
    acc = {"input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0, "cache_write_tokens": 0, "cost_usd": 0.0}
    if not speech.strip():
        return None, acc
    client = _client(client)
    seed = int(hashlib.sha256(case_id.encode()).hexdigest(), 16)
    order = list(PERSONAS)
    for i in range(len(order) - 1, 0, -1):
        j = seed % (i + 1)
        seed //= i + 1
        order[i], order[j] = order[j], order[i]
    labels = ["A", "B", "C"]
    options = "\n\n".join(f"Device {labels[i]}: {brief(pid, with_name=False)}" for i, pid in enumerate(order))
    schema = {"type": "object", "properties": {"device": {"type": "string", "enum": labels}, "why": {"type": "string"}},
              "required": ["device", "why"], "additionalProperties": False}
    out = _structured(client, "Three voice devices are described. Read one spoken line and pick the device that said it, by voice and personality alone.",
                      f"{options}\n\nLine: \"{_mask(speech)}\"", schema, acc)
    acc["cost_usd"] = cost(acc)
    return order[labels.index(out["device"])], acc
