"""Record live memory runs: every scenario through the encoder (Claude extraction + rules + store + retrieval),
and through the transcript baseline.

    ANTHROPIC_API_KEY=... python scripts/record_memory.py --runs 3

Writes runs/memory/encoder/run{k}.jsonl and runs/memory/transcript/run1.jsonl (the baseline makes no model
calls, so one run is enough; it is copied to run2 and run3 so the gate reads three runs for both).
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from experience.bundle import load  # noqa: E402
from memory.baseline import TranscriptMemory  # noqa: E402
from memory.embed import default_embedder  # noqa: E402
from memory.encoder import encode_session, recall  # noqa: E402
from memory.store import Store  # noqa: E402


def encoder_case(case: dict, client, embed) -> dict:
    inp = case["input"]
    store = Store()
    sessions, cost, latency = [], 0.0, 0.0
    try:
        for s in inp["sessions"]:
            r = encode_session(store, load(s["persona"]), inp["user_id"], s, client, embed)
            sessions.append({"dropped": r["dropped"], "log": r["log"], "candidates": r["candidates"]})
            cost += r["usage"]["cost_usd"]
            latency += r["usage"]["latency_s"]
        retrieved = [{"persona": p["persona"], "query": p["query"],
                      "items": recall(store, inp["user_id"], p["persona"], p["query"], embed)} for p in inp["probes"]]
        stored = [{"text": m.text, "slot": m.slot, "scope": m.scope, "status": m.status, "evidence": m.evidence}
                  for m in store.all(inp["user_id"])]
        return {"id": case["id"], "retrieved": retrieved, "stored": stored, "sessions": sessions,
                "usage": {"cost_usd": round(cost, 6), "latency_s": round(latency, 2)}, "embedder": embed.name}
    except Exception as exc:
        return {"id": case["id"], "error": f"{type(exc).__name__}: {exc}", "usage": {"cost_usd": cost}}


def transcript_case(case: dict, embed) -> dict:
    inp = case["input"]
    mem = TranscriptMemory()
    for s in inp["sessions"]:
        mem.add_session(s)
    retrieved = [{"persona": p["persona"], "query": p["query"], "items": mem.recall(p["query"], embed)} for p in inp["probes"]]
    stored = [{"text": t, "slot": "", "scope": "shared", "status": "active", "evidence": t} for t in mem.lines]
    return {"id": case["id"], "retrieved": retrieved, "stored": stored, "usage": {"cost_usd": 0.0}, "embedder": embed.name}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=3)
    args = ap.parse_args()
    cases = [json.loads(x) for x in (ROOT / "evals" / "memory_cases.jsonl").read_text().splitlines()]
    embed = default_embedder()
    print(f"embedder: {embed.name}")
    base = ROOT / "runs" / "memory"
    (base / "transcript").mkdir(parents=True, exist_ok=True)
    rows = [transcript_case(c, embed) for c in cases]
    (base / "transcript" / "run1.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    for k in (2, 3):
        shutil.copy(base / "transcript" / "run1.jsonl", base / "transcript" / f"run{k}.jsonl")
    import anthropic

    client = anthropic.Anthropic(max_retries=4)
    (base / "encoder").mkdir(parents=True, exist_ok=True)
    for k in range(1, args.runs + 1):
        with ThreadPoolExecutor(max_workers=6) as pool:
            rows = list(pool.map(lambda c: encoder_case(c, client, embed), cases))
        (base / "encoder" / f"run{k}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        print(f"encoder run {k}: recorded ({sum(1 for r in rows if r.get('error'))} errors)")


if __name__ == "__main__":
    main()
