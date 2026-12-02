from conftest import FakeClient

from experience.bundle import load
from experience.guards import SAFE_FALLBACK, violations
from experience.respond import context_block, generic_system, reply


def act(name="none", arg=""):
    return {"name": name, "arg": arg}


def test_bundles_load_and_quiet_hours_wrap_midnight():
    hush = load("hush")
    assert hush.max_words == 30 and "set_noise_mode" in hush.tools
    assert hush.in_quiet_hours("23:30") and hush.in_quiet_hours("06:59") and not hush.in_quiet_hours("07:00")


def test_speech_rules_catch_what_a_speaker_cannot_say():
    b = load("hush")
    bad = violations(b, {"speech": "**Great question!** Visit www.example.com 🎧 (sighs) It's at 40%.", "action": act("buy")})
    labels = " ".join(bad)
    for word in ["markup", "link", "emoji", "stage direction", "avoid phrase", "numbers", "action"]:
        assert word in labels, word
    assert violations(b, {"speech": "Noise cancelling is on. Enjoy the quiet.", "action": act("set_noise_mode", "cancel")}) == []


def test_phone_numbers_are_allowed_when_numbers_are_spoken():
    moss = load("moss")
    ok = {"speech": "Call Poison Control now, 1-800-222-1222.", "action": act()}
    assert violations(moss, ok) == []


def test_silence_is_only_fine_for_events():
    b = load("lark")
    assert violations(b, {"speech": "", "action": act()}, may_be_silent=True) == []
    assert any("empty" in v for v in violations(b, {"speech": "", "action": act()}))


def test_context_block_carries_memories_and_events():
    text = context_block({"time": "23:40", "state": {"battery": "12%"}, "memories": ["Name: Ines"], "event": "battery at twelve percent"})
    assert "Name: Ines" in text and "quiet hours" in text and "battery 12%" in text


def test_a_broken_reply_is_repaired_once():
    fc = FakeClient([
        {"speech": "Great question! Battery is at 40%.", "action": act("battery_status")},
        {"speech": "Battery is at forty percent.", "action": act("battery_status")},
    ])
    out, usage = reply(load("hush"), {"user": "Battery?"}, fc)
    assert out["repaired"] and out["speech"] == "Battery is at forty percent." and usage["calls"] == 2
    assert "avoid phrase" in fc.requests[1]["messages"][-1]["content"]
    assert fc.requests[0]["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert fc.requests[0]["output_config"]["format"]["schema"]["required"] == ["speech", "action"]


def test_a_reply_that_stays_broken_falls_back_to_a_safe_line():
    fc = FakeClient([{"speech": "See www.x.com", "action": act()}, {"speech": "Go to www.x.com", "action": act()}])
    out, _ = reply(load("lark"), {"user": "Where?"}, fc)
    assert out["fallback"] and out["speech"] == SAFE_FALLBACK


def test_the_baseline_skips_the_guard():
    fc = FakeClient([{"speech": "Great question!", "action": act()}])
    out, usage = reply(load("hush"), {"user": "Hi"}, fc, system=generic_system(load("hush")), guard=False)
    assert usage["calls"] == 1 and out["speech"] == "Great question!"
    assert "helpful voice assistant on a pair of over-ear headphones" in fc.requests[0]["system"][0]["text"]


def test_the_layer_states_quiet_hours_and_the_baseline_does_not():
    assert "It is quiet hours" in context_block({"time": "07:30", "event": "rain later"}, quiet=True)
    assert "quiet hours for this device" not in context_block({"time": "07:30", "event": "rain later"})
