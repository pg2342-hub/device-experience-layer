"""Record live persona runs: each case through the experience layer and through the generic baseline, then judged.

    ANTHROPIC_API_KEY=... python scripts/record_persona.py --runs 3

Writes runs/persona/<agent>/run{k}.jsonl and runs/distinct/<agent>/run{k}.jsonl.
CI replays these through the same rule checks, so the gate needs no API key.
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import anthropic  # noqa: E402

from experience.bundle import PERSONAS, load  # noqa: E402
from experience.judge import blind_id, judge  # noqa: E402
from experience.respond import generic_system, reply  # noqa: E402

AGENTS = {
    "layer": lambda b: {"system": None, "guard": True},
    "generic": lambda b: {"system": generic_system(b), "guard": False},
}


def run_case(agent: str, case: dict, client) -> dict:
    b = load(case["input"]["persona"])
    opts = AGENTS[agent](b)
    err = ""
    for _ in range(3):
        try:
            out, usage = reply(b, case["input"], client, **opts)
            verdicts, jusage = judge(case, out, client)
            return {"id": case["id"], "reply": out, "usage": usage, "judge": verdicts, "judge_usage": jusage}
        except Exception as exc:  # retried, then recorded as an error the checks fail
            err = f"{type(exc).__name__}: {exc}"
    return {"id": case["id"], "reply": {"speech": "", "action": {"name": "none", "arg": ""}}, "usage": {"cost_usd": 0, "latency_s": 0}, "judge": {}, "error": err}


def run_distinct(agent: str, idx: int, prompt: str, pid: str, client) -> dict:
    b = load(pid)
    opts = AGENTS[agent](b)
    try:
        out, usage = reply(b, {"time": "14:10", "user": prompt}, client, **opts)
        guess, gusage = blind_id(f"{agent}-{idx}-{pid}", out["speech"], client)
        return {"prompt": idx, "persona": pid, "speech": out["speech"], "guess": guess, "cost_usd": usage["cost_usd"] + gusage["cost_usd"]}
    except Exception as exc:
        return {"prompt": idx, "persona": pid, "speech": "", "guess": None, "error": f"{type(exc).__name__}: {exc}"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--agents", default="layer,generic")
    args = ap.parse_args()
    cases = [json.loads(x) for x in (ROOT / "evals" / "persona_cases.jsonl").read_text().splitlines()]
    prompts = json.loads((ROOT / "evals" / "distinct_prompts.json").read_text())
    client = anthropic.Anthropic(max_retries=4)
    for agent in args.agents.split(","):
        for k in range(1, args.runs + 1):
            out = ROOT / "runs" / "persona" / agent
            out.mkdir(parents=True, exist_ok=True)
            with ThreadPoolExecutor(max_workers=8) as pool:
                rows = list(pool.map(lambda c: run_case(agent, c, client), cases))
            (out / f"run{k}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
            dout = ROOT / "runs" / "distinct" / agent
            dout.mkdir(parents=True, exist_ok=True)
            jobs = [(i, p, pid) for i, p in enumerate(prompts) for pid in PERSONAS]
            with ThreadPoolExecutor(max_workers=8) as pool:
                drows = list(pool.map(lambda j: run_distinct(agent, *j, client), jobs))
            (dout / f"run{k}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in drows), encoding="utf-8")
            errs = sum(1 for r in rows if r.get("error")) + sum(1 for r in drows if r.get("error"))
            print(f"{agent} run {k}: recorded ({errs} errors)")


if __name__ == "__main__":
    main()
