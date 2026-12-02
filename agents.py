"""Agents graded by golive-gate. Live agents call Claude; replay agents re-grade the recorded runs in runs/ offline.

layer_live / generic_live    need ANTHROPIC_API_KEY
layer_replay / generic_replay the k-th golive run of a case reads the k-th recorded run
memory_replay / transcript_replay  the memory eval, same idea
"""

from __future__ import annotations

import json
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

from golive_gate.runner import Response

ROOT = Path(__file__).resolve().parent
_calls: dict[tuple[str, str], int] = defaultdict(int)


@lru_cache(maxsize=None)
def _recorded(kind: str, agent: str, run: int) -> dict:
    path = ROOT / "runs" / kind / agent / f"run{run}.jsonl"
    return {r["id"]: r for r in map(json.loads, path.read_text(encoding="utf-8").splitlines())}


def _replay(kind: str, agent: str, case_input: dict) -> Response:
    key = (kind + agent, case_input["id"])
    _calls[key] += 1
    rec = _recorded(kind, agent, _calls[key])[case_input["id"]]
    if rec.get("error"):
        raise RuntimeError(rec["error"])
    return Response(output=rec, cost_usd=rec["usage"].get("cost_usd", 0))


def layer_replay(case_input: dict) -> Response:
    return _replay("persona", "layer", case_input)


def generic_replay(case_input: dict) -> Response:
    return _replay("persona", "generic", case_input)


def memory_replay(case_input: dict) -> Response:
    return _replay("memory", "encoder", case_input)


def transcript_replay(case_input: dict) -> Response:
    return _replay("memory", "transcript", case_input)


def _live(case_input: dict, system_fn, guard: bool) -> Response:
    from experience.bundle import load
    from experience.judge import judge
    from experience.respond import reply

    b = load(case_input["persona"])
    out, usage = reply(b, case_input, system=system_fn(b) if system_fn else None, guard=guard)
    cases = {c["id"]: c for c in map(json.loads, (ROOT / "evals" / "persona_cases.jsonl").read_text().splitlines())}
    verdicts, _ = judge(cases[case_input["id"]], out)
    return Response(output={"id": case_input["id"], "reply": out, "usage": usage, "judge": verdicts}, cost_usd=usage["cost_usd"])


def layer_live(case_input: dict) -> Response:
    return _live(case_input, None, True)


def generic_live(case_input: dict) -> Response:
    from experience.respond import generic_system
    return _live(case_input, generic_system, False)
