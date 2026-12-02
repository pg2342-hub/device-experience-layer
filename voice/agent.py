"""The voice loop: one persona bundle, live in a LiveKit room.

Audio in -> Silero VAD cuts the turn -> faster-whisper transcribes -> memories are recalled for that turn and
added to the user's message -> Claude replies in the persona's voice prompt -> Piper speaks it, sentence by sentence.
Device actions (set_volume, save_look, field_note...) are LiveKit function tools built from the bundle.

Memories ride in the user message, not a system message: the Anthropic adapter folds system messages into the
system prompt, which would change it every turn and break prompt caching.

build_session() is shared by the worker below (python -m voice.agent dev) and by voice/run_eval.py, which joins
the agent to a room directly so a scripted caller can measure it.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import yaml
from livekit.agents import Agent, AgentSession, llm
from livekit.plugins import silero

from experience.bundle import ROOT, Bundle, load
from memory.encoder import recall
from memory.store import Store

from .plugins import ClaudeLLM, PiperTTS, WhisperSTT

MODEL = os.environ.get("VOICE_MODEL", "claude-opus-5-5")
EFFORT = os.environ.get("VOICE_EFFORT", "low")
FIXTURE = Path(__file__).resolve().parent / "memories.json"


def memory_fixture() -> Store:
    """A small store of what earlier sessions left behind, so the voice loop has something to remember."""
    store = Store()
    for m in json.loads(FIXTURE.read_text(encoding="utf-8")):
        store.add({"user_id": "demo", "evidence": m["text"], "session_date": "2026-11-20", **m})
    return store


def device_tools(bundle: Bundle, log: list[dict]) -> list:
    """One LiveKit tool per device capability. Calling one records the action; the device would act on it."""
    cfg = yaml.safe_load((ROOT / "personas" / f"{bundle.id}.yaml").read_text(encoding="utf-8"))
    tools = []
    for t in cfg["capabilities"]["tools"]:
        params = {"type": "object", "properties": {}, "required": []}
        if t["arg"] != "none":
            params = {"type": "object", "properties": {"arg": {"type": "string", "description": t["arg"]}}, "required": ["arg"]}

        def make(name: str):
            async def handler(raw_arguments: dict) -> str:
                log.append({"t": time.time(), "tool": name, "arg": str(raw_arguments.get("arg", ""))})
                return "done"
            return handler

        tools.append(llm.function_tool(make(t["name"]), raw_schema={"name": t["name"], "description": t["description"], "parameters": params}))
    return tools


class PersonaAgent(Agent):
    def __init__(self, bundle: Bundle, store: Store, embed, log: list[dict]) -> None:
        super().__init__(instructions=bundle.raw["voice_prompt"], tools=device_tools(bundle, log))
        self.bundle, self.store, self.embed, self.log = bundle, store, embed, log

    async def on_user_turn_completed(self, turn_ctx: llm.ChatContext, new_message: llm.ChatMessage) -> None:
        said = new_message.text_content or ""
        t0 = time.perf_counter()
        mems = recall(self.store, "demo", self.bundle.id, said, self.embed, top_k=3) if said.strip() else []
        self.log.append({"t": time.time(), "user": said, "memories": mems, "recall_ms": round((time.perf_counter() - t0) * 1000, 1)})
        if mems:
            new_message.content.append("\n(What you remember about them, use only if it helps: " + "; ".join(mems) + ")")


def build_session(persona: str, log: list[dict], embed=None) -> tuple[AgentSession, PersonaAgent]:
    from memory.embed import default_embedder

    bundle = load(persona)
    speech = bundle.raw["speech"]
    session = AgentSession(
        vad=silero.VAD.load(),
        stt=WhisperSTT(os.environ.get("WHISPER_MODEL", "base.en")),
        llm=ClaudeLLM(model=MODEL, effort=EFFORT, caching="ephemeral", max_tokens=1024),
        tts=PiperTTS(speech["tts_voice"], speech.get("rate", 1.0)),
        turn_handling={"turn_detection": "vad", "endpointing": {"min_delay": 0.5}},
    )

    @session.on("metrics_collected")
    def _metrics(ev) -> None:
        m = ev.metrics
        row = {"t": time.time(), "type": m.type}
        for k in ("end_of_utterance_delay", "transcription_delay", "on_user_turn_completed_delay", "ttft", "ttfb",
                  "duration", "audio_duration", "prompt_tokens", "prompt_cached_tokens", "completion_tokens", "speech_id"):
            v = getattr(m, k, None)
            if v is not None:
                row[k] = v
        log.append(row)

    @session.on("conversation_item_added")
    def _item(ev) -> None:
        item = ev.item
        if getattr(item, "role", None) == "assistant":
            log.append({"t": time.time(), "assistant": item.text_content or "", "interrupted": bool(item.interrupted)})

    return session, PersonaAgent(bundle, memory_fixture(), embed or default_embedder(), log)


def _worker() -> None:
    """Production shape: a LiveKit worker that serves rooms named '<persona>-...'."""
    from livekit.agents import AgentServer, JobContext, cli

    server = AgentServer()

    @server.rtc_session()
    async def entry(ctx: JobContext) -> None:
        persona = ctx.room.name.split("-")[0]
        log: list[dict] = []
        session, agent = build_session(persona if persona in ("hush", "lark", "moss") else "hush", log)
        await session.start(agent, room=ctx.room)

    cli.run_app(server)


if __name__ == "__main__":
    _worker()
