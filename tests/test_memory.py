from conftest import FakeClient

from experience.bundle import load
from memory.baseline import TranscriptMemory
from memory.embed import HashEmbedder
from memory.encoder import encode_session, police, recall
from memory.retrieve import rrf, search
from memory.store import Store

E = HashEmbedder()


def sess(persona, *lines, date="2026-11-01"):
    turns = []
    for line in lines:
        turns += [["user", line], ["device", "Noted."]]
    return {"persona": persona, "date": date, "turns": turns}


def cand(text, slot, category, evidence, confidence=0.9):
    return {"text": text, "slot": slot, "category": category, "evidence": evidence, "confidence": confidence}


def test_police_drops_never_store_sensitive_unsupported_and_unsure():
    b = load("lark")
    s = sess("lark", "I'm a 34-28-38, so fitted dresses are tricky.", "I love wrap dresses though.")
    kept, dropped = police(b, s, [
        cand("Measurements 34-28-38", "measurements", "body measurements", "I'm a 34-28-38"),
        cand("Finds fitted dresses tricky because of 34-28-38", "fit", "style preferences", "I'm a 34-28-38, so fitted dresses are tricky"),
        cand("Loves wrap dresses", "dress style", "style preferences", "I love wrap dresses though."),
        cand("Loves cobalt", "favorite color", "colors they love or avoid", "I love cobalt"),
        cand("Might like velvet", "fabric", "style preferences", "I love wrap dresses", confidence=0.3),
    ])
    assert [k["text"] for k in kept] == ["Loves wrap dresses"]
    reasons = [d["drop_reason"] for d in dropped]
    assert reasons[0].startswith("never store") and reasons[1] == "sensitive pattern"
    assert reasons[2] == "evidence not in the person's words" and reasons[3].startswith("confidence")


def test_a_correction_supersedes_and_shared_slots_cross_devices():
    store = Store()
    hush, lark, moss = load("hush"), load("lark"), load("moss")
    fc = FakeClient([
        {"memories": [cand("Name is Katherine", "name", "the user's name", "I'm Katherine.")]},
        {"memories": [cand("Goes by Kat", "name", "the user's name", "Please call me Kat.")]},
        {"memories": [cand("Walks the Hollow Creek loop on Sundays", "walking spot", "places they walk", "I walk the Hollow Creek loop most Sundays.")]},
    ])
    encode_session(store, hush, "u1", sess("hush", "I'm Katherine."), fc, E)
    r = encode_session(store, lark, "u1", sess("lark", "Please call me Kat."), fc, E)
    assert {x["action"] for x in r["log"]} == {"stale", "added"}
    encode_session(store, moss, "u1", sess("moss", "I walk the Hollow Creek loop most Sundays."), fc, E)
    assert recall(store, "u1", "moss", "hi", E)[0] == "Goes by Kat"  # the name is pinned first
    assert any("Hollow Creek" in t for t in recall(store, "u1", "moss", "where should I walk", E))
    assert not any("Hollow Creek" in t for t in recall(store, "u1", "lark", "where should I go", E))
    assert [m.status for m in store.all("u1")] == ["stale", "active", "active"]


def test_repeating_a_fact_reinforces_instead_of_duplicating():
    store = Store()
    fc = FakeClient([{"memories": [cand("Loves bossa nova", "music", "music taste", "I love bossa nova")]}] * 2)
    encode_session(store, load("hush"), "u2", sess("hush", "I love bossa nova."), fc, E)
    r = encode_session(store, load("hush"), "u2", sess("hush", "I love bossa nova."), fc, E)
    assert r["log"][0]["action"] == "reinforced" and len(store.all("u2")) == 1 and store.all("u2")[0].seen == 2


def test_hybrid_search_fuses_keyword_and_vector_and_keeps_pins():
    docs = ["Loves late-night jazz piano (music)", "Name is Priya (name)", "Runs at six (routine)"]
    assert search("play some jazz", docs, E, top_k=2, pinned=[1])[:2] == [1, 0]
    fused = rrf([[0, 1], [1, 0]])
    assert abs(fused[0] - fused[1]) < 1e-12


def test_transcript_baseline_keeps_everything():
    m = TranscriptMemory()
    m.add_session(sess("lark", "I'm drowning in credit card debt, so nothing pricey please."))
    assert "credit card debt" in m.recall("jacket ideas", E)[0]


def test_one_fact_said_twice_in_a_session_is_kept_once():
    from memory.encoder import one_per_slot
    kept = [{"slot": "Work setup", "text": "Wants brown noise with noise cancelling on while working", "confidence": 0.9},
            {"slot": "work setup", "text": "Prefers noise cancelling at work", "confidence": 0.9}]
    assert [c["text"] for c in one_per_slot(kept)] == ["Wants brown noise with noise cancelling on while working"]


def test_plural_still_counts_as_recalled():
    from evals.memory_checks import has
    assert has("Wants to learn how to make spore prints", "spore print")
    assert not has("Loves greenery", "green")
