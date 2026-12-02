"""Fold the gate reports, the blind-ID runs and the voice summary into docs/data/results.json for the demo page.

    python scripts/summarize.py
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PERSONAS = ("hush", "lark", "moss")


def _read(p: Path):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def gate(path: Path) -> dict | None:
    r = _read(path / "results.json")
    if not r:
        return None
    groups: dict[str, list[int]] = {}
    fails: Counter = Counter()
    costs, lats = [], []
    for case in r["cases"]:
        g = groups.setdefault(case["group"], [0, 0])
        for run in case["runs"]:
            g[0] += run["passed"]
            g[1] += 1
            fails.update(run["failed_checks"])
            costs.append(run["cost_usd"] + run.get("judge_cost_usd", 0.0))
            lats.append(run["latency_s"])
    return {
        "decision": r["decision"],
        "by_run": r["summary"]["by_run"],
        "groups": {k: {"passed": v[0], "total": v[1]} for k, v in groups.items()},
        "failed_checks": dict(fails.most_common()),
        "checks": r["checks"],
        "cost_usd_per_case": round(sum(costs) / max(1, len(costs)), 5),
    }


def distinct(agent: str) -> dict | None:
    rows = []
    for f in sorted((ROOT / "runs" / "distinct" / agent).glob("run*.jsonl")):
        rows += [json.loads(line) for line in f.read_text().splitlines() if line.strip()]
    if not rows:
        return None
    matrix = {p: {q: 0 for q in PERSONAS} | {"none": 0} for p in PERSONAS}
    for r in rows:
        matrix[r["persona"]][r.get("guess") or "none"] += 1
    right = sum(matrix[p][p] for p in PERSONAS)
    return {"lines": len(rows), "correct": right, "accuracy": round(right / len(rows), 3), "matrix": matrix}


def main() -> None:
    out = {
        "persona": {a: gate(ROOT / "reports" / "persona" / a) for a in ("layer", "generic")},
        "distinct": {a: distinct(a) for a in ("layer", "generic")},
        "memory": {a: gate(ROOT / "reports" / "memory" / a) for a in ("memory", "transcript")},
        "voice": {d.name: _read(d / "summary.json") for d in sorted((ROOT / "runs" / "voice").glob("*")) if (d / "summary.json").exists()},
    }
    dest = ROOT / "docs" / "data" / "results.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(out, indent=1), encoding="utf-8")
    for a, g in out["persona"].items():
        if g:
            print(f"persona/{a}: {g['decision']} {g['groups']}")
    for a, d in out["distinct"].items():
        if d:
            print(f"blind ID/{a}: {d['correct']}/{d['lines']}")
    for a, g in out["memory"].items():
        if g:
            print(f"memory/{a}: {g['decision']} {g['groups']}")


if __name__ == "__main__":
    main()
