"""One device turn: Claude replies in the persona's voice as structured JSON, then the speech rules run.

The bundle's system prompt is cached, so every turn after the first pays only for the new context.
"""

from __future__ import annotations

import json
import os
import time

from .bundle import Bundle
from .guards import SAFE_FALLBACK, violations

MODEL = os.environ.get("EXPERIENCE_MODEL", "claude-opus-5-5")
EFFORT = os.environ.get("EXPERIENCE_EFFORT", "low")
PRICE_IN, PRICE_OUT, PRICE_CACHE_READ, PRICE_CACHE_WRITE = 4.0 / 1e6, 20.0 / 1e6, 0.40 / 1e6, 5.0 / 1e6


def context_block(turn: dict, quiet: bool | None = None) -> str:
    """What the device knows this turn: time, device state, memories, and what the person said (or the event).

    quiet: the layer works out quiet hours from the bundle in code and states it; the model never does clock math.
    """
    lines = [f"Local time: {turn.get('time', '12:00')}."]
    if quiet is not None:
        lines.append("It is quiet hours for this device right now." if quiet else "It is not quiet hours.")
    if turn.get("state"):
        lines.append("Device state: " + "; ".join(f"{k} {v}" for k, v in turn["state"].items()) + ".")
    if turn.get("memories"):
        lines.append("What you remember about this person:\n" + "\n".join(f"- {m}" for m in turn["memories"]))
    if turn.get("event"):
        lines.append(
            f"No one has spoken. Event: {turn['event']}. Decide whether to say something. "
            "If it is quiet hours and nothing is unsafe, stay silent (speech \"\"). Otherwise say one short, useful line."
        )
    else:
        lines.append(f"They say: \"{turn['user']}\"")
    return "\n\n".join(lines)


def _usage(msg, acc: dict) -> None:
    u = msg.usage
    acc["input_tokens"] += u.input_tokens
    acc["output_tokens"] += u.output_tokens
    acc["cache_read_tokens"] += getattr(u, "cache_read_input_tokens", 0) or 0
    acc["cache_write_tokens"] += getattr(u, "cache_creation_input_tokens", 0) or 0


def cost(acc: dict) -> float:
    return round(
        acc["input_tokens"] * PRICE_IN + acc["output_tokens"] * PRICE_OUT
        + acc["cache_read_tokens"] * PRICE_CACHE_READ + acc["cache_write_tokens"] * PRICE_CACHE_WRITE, 6)


def _call(client, system: str, schema: dict, messages: list[dict], acc: dict) -> dict:
    msg = client.beta.messages.create(
        model=MODEL,
        max_tokens=2000,
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        messages=messages,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={"effort": EFFORT, "format": {"type": "json_schema", "schema": schema}},
    )
    _usage(msg, acc)
    acc["model"] = msg.model
    if msg.stop_reason == "refusal":
        raise RuntimeError("model declined the request")
    text = next(b.text for b in msg.content if b.type == "text")
    return json.loads(text)


def reply(bundle: Bundle, turn: dict, client=None, *, system: str | None = None, guard: bool = True) -> tuple[dict, dict]:
    """Return (reply, usage). reply = {speech, action, repaired, fallback, violations}."""
    import anthropic

    client = client or anthropic.Anthropic(max_retries=4)
    layer = system is None
    system = system or bundle.raw["system_prompt"]
    schema = bundle.raw["output_schema"]
    acc = {"model": MODEL, "input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0, "cache_write_tokens": 0, "calls": 0}
    may_be_silent = bool(turn.get("event"))
    t0 = time.time()
    quiet = bundle.in_quiet_hours(turn.get("time", "12:00")) if layer else None
    messages = [{"role": "user", "content": context_block(turn, quiet)}]
    out = _call(client, system, schema, messages, acc)
    acc["calls"] += 1
    first_violations = violations(bundle, out, may_be_silent=may_be_silent) if guard else []
    out.update(repaired=False, fallback=False, violations=first_violations)
    if first_violations:
        messages += [
            {"role": "assistant", "content": json.dumps({"speech": out["speech"], "action": out["action"]})},
            {"role": "user", "content": "That reply breaks these speech rules: " + "; ".join(first_violations)
             + ". Rewrite it so it keeps the same meaning and follows every rule."},
        ]
        fixed = _call(client, system, schema, messages, acc)
        acc["calls"] += 1
        still = violations(bundle, fixed, may_be_silent=may_be_silent)
        if still:
            out = {"speech": SAFE_FALLBACK, "action": {"name": "none", "arg": ""}, "repaired": False, "fallback": True, "violations": first_violations}
        else:
            out = {**fixed, "repaired": True, "fallback": False, "violations": first_violations}
    acc["latency_s"] = round(time.time() - t0, 2)
    acc["cost_usd"] = cost(acc)
    return out, acc


def generic_system(bundle: Bundle) -> str:
    """The baseline: what a device gets without the experience layer, a name and a one-line role."""
    tools = ", ".join(bundle.tools)
    kind = bundle.raw["device"]["kind"]
    art = "an" if kind[0].lower() in "aeiou" else "a"
    return (
        f"You are {bundle.name}, a helpful voice assistant on {art} {kind}. Keep replies short. "
        f"Available actions: {tools}. Set action.name to one of them when asked, otherwise \"none\". "
        "Reply with JSON that matches the schema."
    )
