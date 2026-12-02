"""Talk to each persona through a real LiveKit room and time it.

A scripted caller joins the room, speaks pre-synthesized lines (a Piper voice, in real time, with silence between),
and listens to the agent's audio track. For each turn it records:

  response gap   end of the caller's speech -> first agent audio (what a person feels as the pause)
  stages         LiveKit's own metrics for that turn: end of utterance (VAD + STT), Claude first token, Piper first audio
  barge-in       on one long answer per persona the caller talks over the device; time until the device goes quiet

It also checks each spoken reply with the same speech guards as the text evals, whether the expected device action
was called, and whether a memory turn used the memory. Needs a LiveKit dev server (livekit-server --dev) and
ANTHROPIC_API_KEY. Writes runs/voice/<whisper model>/<persona>.jsonl and summary.json.

    python -m voice.run_eval [--personas hush,lark,moss]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
import time
from pathlib import Path

import numpy as np
from livekit import api, rtc
from livekit.agents.voice import room_io

from experience.bundle import ROOT, load
from experience.guards import violations

from .agent import build_session
from .plugins import PiperTTS

URL = os.environ.get("LIVEKIT_URL", "ws://localhost:7880")
KEY = os.environ.get("LIVEKIT_API_KEY", "devkey")
SECRET = os.environ.get("LIVEKIT_API_SECRET", "secret")
RATE = 48000
FRAME = RATE // 100  # 10 ms
LOUD = 300  # int16 RMS above this is speech
OUT = ROOT / "runs" / "voice" / os.environ.get("WHISPER_MODEL", "base.en")


def token(room: str, who: str) -> str:
    return (api.AccessToken(KEY, SECRET).with_identity(who)
            .with_grants(api.VideoGrants(room_join=True, room=room)).to_jwt())


def to_48k(pcm: bytes, rate: int) -> np.ndarray:
    x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
    n = int(len(x) * RATE / rate)
    y = np.interp(np.linspace(0, len(x), n, endpoint=False), np.arange(len(x)), x)
    return np.clip(y, -32768, 32767).astype(np.int16)


class Caller:
    """Publishes a continuous mic stream (silence unless speaking) and tracks when the agent is audible."""

    def __init__(self) -> None:
        self.room = rtc.Room()
        self.source = rtc.AudioSource(RATE, 1)
        self.queue: list[np.ndarray] = []
        self.speech_done = asyncio.Event()
        self.agent_audio: list[tuple[float, bool]] = []  # (time, loud) per 10 ms frame
        self._tasks: list[asyncio.Task] = []

    async def join(self, room: str) -> None:
        @self.room.on("track_subscribed")
        def _sub(track, pub, participant) -> None:
            if track.kind == rtc.TrackKind.KIND_AUDIO:
                self._tasks.append(asyncio.create_task(self._listen(track)))

        await self.room.connect(URL, token(room, "caller"))
        await self.room.local_participant.publish_track(
            rtc.LocalAudioTrack.create_audio_track("mic", self.source),
            rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE))
        self._tasks.append(asyncio.create_task(self._mic()))

    async def _mic(self) -> None:
        silence = np.zeros(FRAME, dtype=np.int16)
        start, n = time.perf_counter(), 0
        while True:
            speaking = bool(self.queue)
            chunk = self.queue.pop(0) if speaking else silence
            await self.source.capture_frame(rtc.AudioFrame(chunk.tobytes(), RATE, 1, FRAME))
            if speaking and not self.queue:
                self.speech_done.set()
            n += 1
            await asyncio.sleep(max(0.0, start + n * 0.01 - time.perf_counter()))  # real time

    async def _listen(self, track) -> None:
        async for ev in rtc.AudioStream(track, sample_rate=RATE, num_channels=1, frame_size_ms=10):
            x = np.frombuffer(ev.frame.data, dtype=np.int16).astype(np.float32)
            self.agent_audio.append((time.time(), float(np.sqrt(np.mean(x * x))) > LOUD))

    async def say(self, pcm48: np.ndarray) -> float:
        """Speak, and return the wall time the last speech frame went out."""
        self.speech_done.clear()
        self.queue.extend(pcm48[i:i + FRAME] for i in range(0, len(pcm48) - FRAME + 1, FRAME))
        await self.speech_done.wait()
        return time.time()

    def first_loud_after(self, t: float) -> float | None:
        return next((ts for ts, loud in self.agent_audio if ts > t and loud), None)

    def quiet_since(self, t: float, hold: float = 0.4) -> float | None:
        """First time after t when the agent stayed quiet for `hold` seconds."""
        run_start = None
        for ts, loud in self.agent_audio:
            if ts <= t:
                continue
            if loud:
                run_start = None
            elif run_start is None:
                run_start = ts
            elif ts - run_start >= hold:
                return run_start
        return None

    async def wait_until(self, pred, timeout: float) -> bool:
        end = time.time() + timeout
        while time.time() < end:
            if pred():
                return True
            await asyncio.sleep(0.05)
        return False

    async def close(self) -> None:
        for t in self._tasks:
            t.cancel()
        await self.room.disconnect()


def stage_rows(log: list[dict], t0: float, t1: float) -> dict:
    """LiveKit metrics emitted for the turn between t0 and t1."""
    rows = [r for r in log if "type" in r and t0 <= r["t"] <= t1]
    pick = lambda typ, k: next((r[k] for r in rows if r["type"] == typ and k in r), None)  # noqa: E731
    return {"eou_s": pick("eou_metrics", "end_of_utterance_delay"), "stt_s": pick("eou_metrics", "transcription_delay"),
            "recall_s": pick("eou_metrics", "on_user_turn_completed_delay"),
            "llm_ttft_s": pick("llm_metrics", "ttft"), "tts_ttfb_s": pick("tts_metrics", "ttfb"),
            "prompt_tokens": pick("llm_metrics", "prompt_tokens"), "cached_tokens": pick("llm_metrics", "prompt_cached_tokens")}


async def run_persona(pid: str, lines: list[dict], caller_voice: PiperTTS) -> list[dict]:
    bundle = load(pid)
    room = f"{pid}-eval-{int(time.time())}"
    log: list[dict] = []
    session, agent = build_session(pid, log)
    agent_room = rtc.Room()
    await agent_room.connect(URL, token(room, "device"))
    await session.start(agent, room=agent_room, room_options=room_io.RoomOptions(participant_identity="caller", close_on_disconnect=False))

    caller = Caller()
    await caller.join(room)
    await asyncio.sleep(2.0)
    results = []
    for line in lines:
        pcm = to_48k(caller_voice.pcm(line["text"]), caller_voice.sample_rate)
        n_log = len(log)
        said_at = await caller.say(pcm)
        await caller.wait_until(lambda: caller.first_loud_after(said_at) is not None, 25)
        first = caller.first_loud_after(said_at)
        row = {"persona": pid, "kind": line["kind"], "said": line["text"], "gap_s": round(first - said_at, 3) if first else None}
        if line["kind"] == "bargein" and first:
            await asyncio.sleep(1.2)  # let it get going, then talk over it
            cut = to_48k(caller_voice.pcm("Okay, stop, that's enough."), caller_voice.sample_rate)
            barge_start = time.time()
            asyncio.create_task(caller.say(cut))
            await caller.wait_until(lambda: caller.quiet_since(barge_start) is not None, 10)
            q = caller.quiet_since(barge_start)
            row["barge_in_stop_s"] = round(q - barge_start, 3) if q else None
        await caller.wait_until(lambda: caller.quiet_since(time.time() - 1.5, hold=1.5) is not None, 30)
        await asyncio.sleep(0.8)
        turn = log[n_log:]
        heard = next((r["user"] for r in turn if "user" in r), None)
        replies = [r for r in turn if "assistant" in r]
        speech = replies[0]["assistant"] if replies else ""
        tools = [r["tool"] for r in turn if "tool" in r]
        mems = next((r["memories"] for r in turn if "memories" in r), [])
        row.update({"heard": heard, "reply": speech, "interrupted": any(r["interrupted"] for r in replies), "tools": tools,
                    "memories": mems, "recall_ms": next((r["recall_ms"] for r in turn if "recall_ms" in r), None),
                    **stage_rows(log, said_at - 30, time.time())})
        if line["kind"] != "bargein":
            row["violations"] = violations(bundle, {"speech": speech, "action": {"name": "none", "arg": ""}})
        if "expect_tool" in line:
            row["tool_ok"] = line["expect_tool"] in tools
        if "expect_any" in line:
            row["memory_ok"] = any(w in speech.lower() for w in line["expect_any"])
        results.append(row)
        print(json.dumps(row), flush=True)
    await caller.close()
    await session.aclose()
    await agent_room.disconnect()
    return results


def pct(xs: list[float], p: float) -> float | None:
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    return round(xs[min(len(xs) - 1, int(round(p * (len(xs) - 1))))], 3)


def summarize(rows: list[dict]) -> dict:
    timed = [r for r in rows if r["kind"] != "warmup"]
    gaps = [r["gap_s"] for r in timed if r["kind"] != "bargein"]
    med = lambda k: round(statistics.median(v), 3) if (v := [r[k] for r in timed if r.get(k) is not None]) else None  # noqa: E731
    checked = [r for r in timed if "violations" in r]
    return {
        "turns": len(timed),
        "answered": sum(r["gap_s"] is not None for r in timed),
        "gap_p50_s": pct(gaps, 0.5), "gap_p90_s": pct(gaps, 0.9), "gap_max_s": pct(gaps, 1.0),
        "stage_median_s": {k: med(k) for k in ("eou_s", "stt_s", "recall_s", "llm_ttft_s", "tts_ttfb_s")},
        "barge_in_stop_s": [r.get("barge_in_stop_s") for r in timed if r["kind"] == "bargein"],
        "speech_rule_pass": f"{sum(not r['violations'] for r in checked)}/{len(checked)}",
        "tool_ok": f"{sum(r['tool_ok'] for r in timed if 'tool_ok' in r)}/{sum('tool_ok' in r for r in timed)}",
        "memory_ok": f"{sum(r['memory_ok'] for r in timed if 'memory_ok' in r)}/{sum('memory_ok' in r for r in timed)}",
        "transcribed_right": f"{sum(_close(r['said'], r['heard']) for r in timed)}/{len(timed)}",
    }


def _close(said: str, heard: str | None) -> bool:
    """Heard right: the letters match closely, ignoring spaces and punctuation ('goodnight' is 'good night')."""
    from difflib import SequenceMatcher

    flat = lambda s: "".join(c for c in s.lower() if c.isalnum())  # noqa: E731
    return bool(heard) and SequenceMatcher(None, flat(said), flat(heard)).ratio() >= 0.85


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--personas", default="hush,lark,moss")
    args = ap.parse_args()
    lines = json.loads((Path(__file__).resolve().parent / "utterances.json").read_text())
    caller_voice = PiperTTS(os.environ.get("CALLER_VOICE", "en_US-ryan-medium"))
    OUT.mkdir(parents=True, exist_ok=True)
    every = []
    by = {}
    for pid in args.personas.split(","):
        rows = await run_persona(pid, lines[pid], caller_voice)
        (OUT / f"{pid}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        by[pid] = summarize(rows)
        every += rows
    summary = {"model": os.environ.get("VOICE_MODEL", "claude-opus-5-5"), "stt": os.environ.get("WHISPER_MODEL", "base.en"),
               "overall": summarize(every), "by_persona": by}
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
