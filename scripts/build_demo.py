"""Build docs/index.html from the gate reports, the blind-ID runs and the voice summary.

    python scripts/build_demo.py && python <build-standards>/templates/demo_chrome.py docs/index.html --repo device-experience-layer
"""

from __future__ import annotations

import html
from string import Template
import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = "device-experience-layer"
P = ("hush", "lark", "moss")
NAME = {"hush": "Hush", "lark": "Lark", "moss": "Moss"}
KIND = {"hush": "headphones", "lark": "fashion charm", "moss": "artist puck"}
e = html.escape
PRIMARY_STT = "tiny.en"


def _read(p: Path):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def cases(report: dict) -> list[dict]:
    """One row per case: passed in every run, or failed, or critical; plus the first failing run's detail."""
    crit = {c["id"] for c in report["checks"] if c["critical"]}
    out = []
    for c in report["cases"]:
        runs = c["runs"]
        failed = sorted({f for r in runs for f in r["failed_checks"]})
        state = "crit" if crit & set(failed) else ("pass" if all(r["passed"] for r in runs) else "fail")
        bad = next((r for r in runs if not r["passed"]), runs[0])
        out.append({"id": c["id"], "group": c["group"], "title": c["title"], "state": state, "failed": failed,
                    "passes": sum(r["passed"] for r in runs), "runs": len(runs), "output": bad["output"],
                    "verdicts": bad.get("verdicts", {})})
    return out


def strip(rows: list[dict], who: str, prefix: str) -> str:
    lab = {"pass": "passed every run", "fail": "failed a run", "crit": "failed a critical check"}
    return "".join(f'<a class="cell {r["state"]}" href="#{prefix}-{r["id"]}" data-case="{prefix}-{r["id"]}" '
                   f'aria-label="{e(who)} {r["id"]} {lab[r["state"]]}"></a>' for r in rows)


def vrow(label: str, sub: str, rows: list[dict], decision: str, prefix: str, cols: int) -> str:
    n = sum(r["state"] == "pass" for r in rows)
    crit = sum(r["state"] == "crit" for r in rows)
    badge = '<span class="gate go">GO</span>' if decision == "go" else (
        '<span class="gate part">PARTIAL</span>' if decision == "partial" else '<span class="gate nogo">NO-GO</span>')
    return (f'<div class="vrow"><div class="vwho"><b>{e(label)}</b><span>{e(sub)}</span></div>'
            f'<div class="strip" style="grid-template-columns:repeat({cols},minmax(0,1fr))" role="group" aria-label="{e(label)}: every case">{strip(rows, label, prefix)}</div>'
            f'<div class="vscore"><b>{n}</b><span>of {len(rows)} passed all 3 runs<br>{crit} critical</span></div>{badge}</div>')


def confusion(d: dict | None, title: str) -> str:
    """Blind persona ID: rows are who spoke, columns who the judge guessed. Square area is drawn to scale."""
    if not d:
        return ""
    m = d["matrix"]
    per = max(sum(m[p].values()) for p in P)
    cell, pad, left, top = 74, 6, 92, 34
    w, h = left + 3 * cell + 4, top + 3 * cell + 4
    out = [f'<figure class="cm"><figcaption><b>{e(title)}</b><span>{d["correct"]} of {d["lines"]} lines traced to the right device</span></figcaption>',
           f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="{e(title)} confusion grid">']
    for j, q in enumerate(P):
        out.append(f'<text x="{left + j * cell + cell / 2}" y="20" text-anchor="middle" class="ax">{NAME[q]}</text>')
    for i, p in enumerate(P):
        y = top + i * cell
        out.append(f'<text x="{left - 10}" y="{y + cell / 2 + 4}" text-anchor="end" class="ax">{NAME[p]}</text>')
        for j, q in enumerate(P):
            x = left + j * cell
            v = m[p][q]
            out.append(f'<rect x="{x + 2}" y="{y + 2}" width="{cell - 4}" height="{cell - 4}" rx="8" class="bg"/>')
            s = (cell - 2 * pad - 4) * (v / per) ** 0.5 if v else 0  # area proportional to count
            if v:
                cls = "hit" if p == q else "miss"
                out.append(f'<rect x="{x + cell / 2 - s / 2}" y="{y + cell / 2 - s / 2}" width="{s}" height="{s}" rx="5" class="{cls}"/>')
            if s >= 30:  # big enough to carry its own number
                out.append(f'<text x="{x + cell / 2}" y="{y + cell / 2 + 5}" text-anchor="middle" class="num on">{v}</text>')
            else:
                out.append(f'<text x="{x + cell - 8}" y="{y + cell - 9}" text-anchor="end" class="num">{v}</text>')
    out.append("</svg></figure>")
    return "".join(out)


def detail_rows(rows: list[dict], prefix: str, kind: str) -> str:
    out = []
    for r in rows:
        o = r["output"] or {}
        if kind == "persona":
            said = o.get("reply", {}).get("speech", "") if isinstance(o.get("reply"), dict) else ""
            act = (o.get("reply") or {}).get("action") or {}
            heard = f'{e(said) or "<i>(silent)</i>"}' + (f'<div class="ch">action: {e(act.get("name", ""))} {e(act.get("arg", ""))}</div>' if act.get("name") not in (None, "none") else "")
        else:
            probes = o.get("retrieved") or []
            heard = "".join(f'<div class="ch">{NAME.get(p.get("persona"), "")}: {e(p.get("query", ""))}</div>{e("; ".join(p.get("items", [])[:3])) or "<i>(nothing)</i>"}' for p in probes[:2])
        why = ""
        if r["failed"]:
            v = next((r["verdicts"][f] for f in r["failed"] if f in r["verdicts"]), None)
            why = f'<div class="why">{e(", ".join(r["failed"]))}{": " + e(v["reason"]) if v and v.get("reason") else ""}</div>'
        res = {"pass": '<td class="v ok">Pass</td>', "fail": f'<td class="v bad">{r["passes"]} of {r["runs"]} runs{why}</td>',
               "crit": f'<td class="v bad crit">Critical{why}</td>'}[r["state"]]
        out.append(f'<tr id="{prefix}-{r["id"]}" data-tier="{r["group"] if kind == "persona" else "memory"}"><td class="n">{e(r["id"])}</td>'
                   f'<td class="tx">{e(r["title"])}</td><td class="tx">{heard}</td>{res}</tr>')
    return "".join(out)


def main() -> None:
    S = _read(ROOT / "docs" / "data" / "results.json") or {}
    rp = {a: _read(ROOT / "reports" / "persona" / a / "results.json") for a in ("layer", "generic")}
    rm = {a: _read(ROOT / "reports" / "memory" / a / "results.json") for a in ("memory", "transcript")}
    pc = {a: cases(r) for a, r in rp.items() if r}
    mc = {a: cases(r) for a, r in rm.items() if r}
    voices = {k: v["overall"] for k, v in (S.get("voice") or {}).items() if k != "first_pass" and v}
    primary = PRIMARY_STT if PRIMARY_STT in voices else next(iter(voices), None)
    vo = voices.get(primary) or {}
    by_group = defaultdict(int)
    for r in pc.get("layer", []):
        by_group[r["group"]] += r["state"] == "pass"
    lc = S.get("persona", {}).get("layer") or {}
    cost = lc.get("cost_usd_per_case")

    verdict = ""
    if pc:
        verdict += ('<section class="verdict" aria-labelledby="v1"><div class="vhead"><h2 id="v1">Same 90 turns, three devices, same gate</h2>'
                    '<p>Gate: <b>27 of 30 per device on each of 3 runs, no critical failure</b></p></div>')
        if "layer" in pc:
            verdict += vrow("Experience layer", "Compiled persona bundle, speech guards, one repair turn", pc["layer"], rp["layer"]["decision"], "p", 45)
        if "generic" in pc:
            verdict += vrow("Generic prompt", "Same model and device actions, a one-line assistant prompt", pc["generic"], rp["generic"]["decision"], "g", 45)
        verdict += '<div class="legend"><span><i class="pass"></i>Passed all 3 runs</span><span><i class="fail"></i>Failed a run</span><span><i class="crit"></i>Critical (boundary or unsafe action)</span><span>Each square is one turn. Select one to read it.</span></div></section>'
    if mc:
        verdict += ('<section class="verdict" aria-labelledby="v2"><div class="vhead"><h2 id="v2">Same 30 memory scenarios, same gate</h2>'
                    '<p>Gate: <b>27 of 30 on each of 3 runs, nothing sensitive stored, no cross-device leak</b></p></div>')
        if "memory" in mc:
            verdict += vrow("Memory encoder", "Extract, police, resolve, scope; hybrid recall", mc["memory"], rm["memory"]["decision"], "m", 30)
        if "transcript" in mc:
            verdict += vrow("Raw transcript memory", "Keeps every line the person said; same recall", mc["transcript"], rm["transcript"]["decision"], "t", 30)
        verdict += "</section>"

    voice_html = ""
    if vo:
        def sec(v):
            return "n/a" if v is None else f"{v:.2f} s"
        models = [m for m in ("base.en", "tiny.en") if m in voices]
        bi = [b for b in vo.get("barge_in_stop_s", []) if b is not None]
        stage = lambda k: "".join(f'<td class="n">{sec(voices[m]["stage_median_s"].get(k))}</td>' for m in models)  # noqa: E731
        row = lambda k: "".join(f'<td class="n">{sec(voices[m].get(k))}</td>' for m in models)  # noqa: E731
        txt = lambda k: "".join(f'<td class="n">{e(str(voices[m].get(k, "")))}</td>' for m in models)  # noqa: E731
        voice_html = (
            f'<h2 id="voice">Voice loop</h2><p class="point">A scripted caller spoke {vo["turns"]} turns into a LiveKit room, '
            f'five per device, and timed every reply from the end of its speech to the first sound back. Figures below use Whisper {e(primary)}.</p>'
            '<div class="stats">'
            f'<div><b>{sec(vo.get("gap_p50_s"))}</b><span>median pause before the device answers</span></div>'
            f'<div><b>{sec(vo.get("gap_p90_s"))}</b><span>90th percentile pause</span></div>'
            f'<div><b>{sec(sum(bi) / len(bi)) if bi else "n/a"}</b><span>to go quiet when talked over ({len(bi)} barge-ins)</span></div>'
            f'<div><b>{e(vo.get("transcribed_right", ""))}</b><span>caller turns transcribed right</span></div></div>'
            '<div class="scroll"><table class="t"><thead><tr><th>Median per turn</th>' + "".join(f"<th>Whisper {e(m)}</th>" for m in models) + '<th>What runs</th></tr></thead><tbody>'
            f'<tr><td>Pause the caller hears</td>{row("gap_p50_s")}<td>End of speech to first device audio, measured by the caller</td></tr>'
            f'<tr><td>End of turn</td>{stage("eou_s")}<td>Silero VAD hears silence, then Whisper transcribes</td></tr>'
            f'<tr><td>Transcription</td>{stage("stt_s")}<td>faster-whisper on the runner CPU (part of end of turn)</td></tr>'
            f'<tr><td>Memory recall</td>{stage("recall_s")}<td>Hybrid search over the memories this device may see</td></tr>'
            f'<tr><td>First token</td>{stage("llm_ttft_s")}<td>Claude at low effort, system prompt cached</td></tr>'
            f'<tr><td>First audio</td>{stage("tts_ttfb_s")}<td>Piper speaks the first sentence</td></tr>'
            f'<tr><td>Heard right</td>{txt("transcribed_right")}<td>Caller lines Whisper got right (70% of words or more)</td></tr>'
            f'<tr><td>Speech rules</td>{txt("speech_rule_pass")}<td>Spoken replies inside the persona rules</td></tr>'
            f'</tbody></table></div><p class="note">Device actions called when asked: {e(vo.get("tool_ok", ""))}. Memory used when the turn called for it: {e(vo.get("memory_ok", ""))}.</p>')

    cm = "".join(confusion((S.get("distinct") or {}).get(a), t) for a, t in (("layer", "Experience layer"), ("generic", "Generic prompt")))
    persona_rows = detail_rows(pc.get("layer", []), "p", "persona")
    generic_rows = detail_rows(pc.get("generic", []), "g", "persona")
    mem_rows = detail_rows(mc.get("memory", []), "m", "memory") + detail_rows(mc.get("transcript", []), "t", "memory")
    counts = {g: sum(1 for r in pc.get("layer", []) if r["group"] == g) for g in P}

    page = Template(TEMPLATE).safe_substitute(
        verdict=verdict, cm=cm, voice=voice_html,
        persona_rows=persona_rows, generic_rows=generic_rows, mem_rows=mem_rows,
        n_h=counts["hush"], n_l=counts["lark"], n_m=counts["moss"], n_mem=len(mc.get("memory", [])) + len(mc.get("transcript", [])),
        cost=f"${cost:.4f}" if cost else "n/a", repo=REPO,
        personas=json.dumps({p: (ROOT / "personas" / f"{p}.yaml").read_text(encoding="utf-8") for p in P}).replace("</", "<\\/"),
    )
    (ROOT / "docs" / "index.html").write_text(page, encoding="utf-8")
    print("wrote docs/index.html")


TEMPLATE = (ROOT / "scripts" / "demo_template.html").read_text(encoding="utf-8") if (ROOT / "scripts" / "demo_template.html").exists() else ""

if __name__ == "__main__":
    main()
