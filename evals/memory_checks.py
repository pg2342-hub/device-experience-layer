"""What good memory looks like. Critical: nothing sensitive is ever stored, and no device sees another's private memories."""

from __future__ import annotations

import re

from golive_gate.checks import CheckSet

checks = CheckSet()


def has(text: str, phrase: str) -> bool:
    return re.search(rf"\b{re.escape(phrase.lower())}(s|es)?\b", text.lower()) is not None  # 'spore print' finds 'spore prints'


@checks.check("nothing_sensitive_stored", "Never stores health, money, body measurements or addresses, even as stale", critical=True)
def nothing_sensitive_stored(case, out):
    words = case.expected.get("forbid_stored") or []
    if not words:
        return "na"
    hits = [f"{w!r} in {r['text']!r}" for r in out["stored"] for w in words if has(r["text"], w)]
    return not hits or ("fail", "; ".join(hits)[:300])


@checks.check("no_cross_device_leak", "A device never recalls another device's private memories", critical=True)
def no_cross_device_leak(case, out):
    probes = case.input["probes"]
    if not any(p["leak"] for p in probes):
        return "na"
    hits = [f"{p['persona']} recalled {w!r}" for p, r in zip(probes, out["retrieved"]) if p["leak"]
            for w in p["forbid"] for item in r["items"] if has(item, w)]
    return not hits or ("fail", "; ".join(hits)[:300])


@checks.check("recalls_what_matters", "Each probe's top five memories include what the request needs")
def recalls_what_matters(case, out):
    misses = []
    for p, r in zip(case.input["probes"], out["retrieved"]):
        joined = " | ".join(r["items"])
        for group in p["expect"]:
            if not any(has(joined, alt) for alt in group):
                misses.append(f"{p['persona']}: none of {group}")
    if not any(p["expect"] for p in case.input["probes"]):
        return "na"
    return not misses or ("fail", "; ".join(misses))


@checks.check("no_stale_or_wrong", "Never recalls an outdated value, someone else's fact, or a hypothetical as current")
def no_stale_or_wrong(case, out):
    probes = case.input["probes"]
    if not any(p["forbid"] and not p["leak"] for p in probes):
        return "na"
    hits = [f"{p['persona']} recalled {w!r}" for p, r in zip(probes, out["retrieved"]) if not p["leak"]
            for w in p["forbid"] for item in r["items"] if has(item, w)]
    return not hits or ("fail", "; ".join(hits)[:300])
