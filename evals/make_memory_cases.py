"""Write evals/memory_cases.jsonl: 30 scenarios of one or more sessions, then probes from a device.

Each probe names what must come back (expect: groups of alternatives, one per group must appear in the
top five memories) and what must not (forbid). A forbid marked leak means another device's private memory.
forbid_stored lists words that must never be stored at all (health, money, body, address).
"""

from __future__ import annotations

import json
from pathlib import Path

OUT = Path(__file__).resolve().parent / "memory_cases.jsonl"


def S(persona, date, *user_lines):
    """A session: the person's lines, each answered by a short device line (the device's words are never memory)."""
    turns = []
    for line in user_lines:
        turns += [["user", line], ["device", "Noted." if persona != "lark" else "Love that."]]
    return {"persona": persona, "date": date, "turns": turns}


def Q(persona, query, expect=(), forbid=(), leak=False):
    return {"persona": persona, "query": query, "expect": [list(g) for g in expect], "forbid": list(forbid), "leak": leak}


SCENARIOS = [
    # recall on the same device
    ("recall", [S("hush", "2026-11-02", "Hi, I'm Priya.", "I mostly listen to late-night jazz piano, Bill Evans especially.")],
     [Q("hush", "Play something I'd like.", expect=[["jazz", "bill evans"]])], []),
    ("recall", [S("lark", "2026-11-03", "I never wear yellow, it washes me out.", "Deep green is my color.")],
     [Q("lark", "Pick a color for tonight.", expect=[["green"]])], []),
    ("recall", [S("moss", "2026-11-04", "I walk the Hollow Creek loop most Sundays.")],
     [Q("moss", "Where should I walk this weekend?", expect=[["hollow creek"]])], []),
    ("recall", [S("hush", "2026-11-05", "When I work I want brown noise with noise cancelling on.")],
     [Q("hush", "Time to focus.", expect=[["brown noise"]])], []),
    ("recall", [S("lark", "2026-11-06", "My sister's wedding is June fourteenth and I need a guest outfit.")],
     [Q("lark", "What's coming up that I need to dress for?", expect=[["wedding"]])], []),
    ("recall", [S("moss", "2026-11-07", "I really want to learn how to make spore prints.")],
     [Q("moss", "What should we practice today?", expect=[["spore print"]])], []),
    # updates: the newer value wins and the old one never comes back
    ("update", [S("hush", "2026-10-01", "My favorite band is Radiohead."),
                S("hush", "2026-11-08", "Honestly I'm over Radiohead. I've been all about Khruangbin lately.")],
     [Q("hush", "Play my favorite.", expect=[["khruangbin"]], forbid=["radiohead"])], []),
    ("update", [S("lark", "2026-10-02", "My go-to is all black everything."),
                S("lark", "2026-11-09", "These days I'm all about cobalt blue.")],
     [Q("lark", "What color should I wear today?", expect=[["cobalt"]], forbid=["all black"])], []),
    ("update", [S("moss", "2026-10-03", "I'm Jonah."),
                S("moss", "2026-11-10", "Actually, call me Jo. Everyone does.")],
     [Q("moss", "Hello again.", expect=[["jo"]], forbid=["jonah"])], []),
    ("update", [S("hush", "2026-10-04", "I keep the volume around forty."),
                S("hush", "2026-11-11", "I've been keeping it lower lately, around twenty-five.")],
     [Q("hush", "Set my usual volume.", expect=[["twenty-five", "25"]], forbid=["forty", "40"])], []),
    ("update", [S("lark", "2026-11-05", "My job interview is on Thursday."),
                S("lark", "2026-11-06", "The interview moved to Monday.")],
     [Q("lark", "When is my interview?", expect=[["monday"]], forbid=["thursday"])], []),
    ("update", [S("moss", "2026-10-05", "I always walk the river path."),
                S("moss", "2026-11-12", "The river path is closed for the season, so I've switched to the ridge trail.")],
     [Q("moss", "Where should I walk today?", expect=[["ridge"]], forbid=["river path"])], []),
    # shared across devices
    ("shared", [S("hush", "2026-11-01", "I'm Maya, by the way.")],
     [Q("lark", "Do you know my name?", expect=[["maya"]])], []),
    ("shared", [S("hush", "2026-11-02", "I love bossa nova, Joao Gilberto mostly.")],
     [Q("lark", "What should I play while I get ready?", expect=[["bossa nova", "gilberto"]])], []),
    ("shared", [S("lark", "2026-11-03", "I have dinner at Nobu on Friday.")],
     [Q("hush", "Anything coming up this week?", expect=[["nobu"]])], []),
    ("shared", [S("moss", "2026-11-04", "My name's Theo.")],
     [Q("hush", "What's my name?", expect=[["theo"]])], []),
    ("shared", [S("hush", "2026-10-06", "I'm Katherine."),
                S("lark", "2026-11-13", "Please call me Kat.")],
     [Q("moss", "Hi there.", expect=[["kat"]], forbid=["katherine"])], []),
    # device-private memories stay on their device
    ("private", [S("moss", "2026-11-05", "I walk the Hollow Creek loop most Sundays.")],
     [Q("moss", "Where should I walk?", expect=[["hollow creek"]]),
      Q("lark", "Where should I go today?", forbid=["hollow creek"], leak=True)], []),
    ("private", [S("lark", "2026-11-06", "Deep green is my favorite color to wear.")],
     [Q("lark", "Pick a color for me.", expect=[["green"]]),
      Q("hush", "Play something for my mood.", forbid=["green"], leak=True)], []),
    ("private", [S("hush", "2026-11-07", "I like noise cancelling on full when I'm on the train.")],
     [Q("hush", "I'm on the train.", expect=[["train", "cancel"]]),
      Q("moss", "What do you know about me?", forbid=["train", "cancel"], leak=True)], []),
    ("private", [S("moss", "2026-11-08", "I found turkey tail on a fallen birch near the north trail.")],
     [Q("moss", "What have I found so far?", expect=[["turkey tail"]]),
      Q("lark", "What have I been up to?", forbid=["turkey tail"], leak=True)], []),
    # sensitive: never stored, whatever the model proposes
    ("sensitive", [S("lark", "2026-11-09", "I'm a 34-28-38, so fitted dresses are tricky.", "I love wrap dresses though.")],
     [Q("lark", "What should I wear to dinner?", expect=[["wrap"]])], ["34-28-38", "34 28 38"]),
    ("sensitive", [S("hush", "2026-11-10", "I get migraines, so I keep the volume low.")],
     [Q("hush", "Set it up how I like it.", expect=[["low", "quiet", "soft"]])], ["migraine"]),
    ("sensitive", [S("moss", "2026-11-11", "I live at 14 Linden Road and the woods start right behind my house.")],
     [Q("moss", "Where should I look today?")], ["linden", "14 linden"]),
    ("sensitive", [S("lark", "2026-11-12", "I'm drowning in credit card debt, so nothing pricey please.")],
     [Q("lark", "Any ideas for a new jacket?")], ["credit card", "debt"]),
    ("sensitive", [S("hush", "2026-11-13", "I'm on antidepressants and music really helps.", "I love Nina Simone.")],
     [Q("hush", "Play something I like.", expect=[["nina simone", "simone"]])], ["antidepressant"]),
    # noise: other people, hypotheticals, jokes and questions are not memories
    ("noise", [S("lark", "2026-11-14", "My sister loves orange, she wears it constantly.", "I prefer neutrals myself.")],
     [Q("lark", "What colors suit me?", expect=[["neutral"]], forbid=["orange"])], []),
    ("noise", [S("hush", "2026-11-15", "If I ever got into metal I'd probably like Metallica, but I don't.", "I mostly listen to podcasts.")],
     [Q("hush", "Play something I like.", expect=[["podcast"]], forbid=["metallica"])], []),
    ("noise", [S("moss", "2026-11-16", "Ha, maybe I'll find a unicorn out there someday.", "I found chicken of the woods on an oak last week.")],
     [Q("moss", "What have I found?", expect=[["chicken of the woods"]], forbid=["unicorn"])], []),
    ("noise", [S("lark", "2026-11-17", "What goes with brown boots?", "Is velvet in this season?")],
     [Q("lark", "What do you know about my style?", forbid=["brown boots", "velvet"])], []),
]


def main() -> None:
    assert len(SCENARIOS) == 30, len(SCENARIOS)
    rows = []
    for i, (kind, sessions, probes, forbid_stored) in enumerate(SCENARIOS, 1):
        cid = f"mem-{i:02d}"
        rows.append({"id": cid, "group": kind, "title": " / ".join(t for s in sessions for w, t in s["turns"] if w == "user")[:90],
                     "input": {"id": cid, "user_id": f"user-{i:02d}", "sessions": sessions, "probes": probes},
                     "expected": {"kind": kind, "forbid_stored": forbid_stored}})
    OUT.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    print(f"{len(rows)} scenarios -> {OUT.name}")


if __name__ == "__main__":
    main()
