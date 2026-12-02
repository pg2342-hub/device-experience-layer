"""Recompute runs/voice/*/summary.json from the per-turn rows, after a change to how a turn is scored."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from voice.run_eval import summarize  # noqa: E402

for d in sorted((ROOT / "runs" / "voice").iterdir()):
    if not (d / "summary.json").exists():
        continue
    old = json.loads((d / "summary.json").read_text())
    by, every = {}, []
    for f in sorted(d.glob("*.jsonl")):
        rows = [json.loads(line) for line in f.read_text().splitlines() if line.strip()]
        by[f.stem] = summarize(rows)
        every += rows
    old.update({"overall": summarize(every), "by_persona": by})
    (d / "summary.json").write_text(json.dumps(old, indent=2))
    print(d.name, old["overall"]["transcribed_right"], old["overall"]["gap_p50_s"])
