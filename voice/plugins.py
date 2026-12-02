"""Open speech models as LiveKit Agents plugins, so the loop runs on a CPU with no speech API keys.

WhisperSTT  faster-whisper (CTranslate2). Batch recognition; LiveKit pairs it with Silero VAD to cut turns.
PiperTTS    Piper voices (ONNX). Synthesizes a sentence at a time; LiveKit streams sentences as they arrive.
ClaudeLLM   the LiveKit Anthropic plugin with effort set, since voice turns want a fast first token.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import numpy as np
from livekit.agents import APIConnectOptions, stt, tts, utils
from livekit.agents.types import DEFAULT_API_CONNECT_OPTIONS, NOT_GIVEN, NotGivenOr
from livekit.plugins import anthropic as lk_anthropic

VOICES = Path(os.environ.get("PIPER_VOICES", Path(__file__).resolve().parent.parent / ".voices"))


class WhisperSTT(stt.STT):
    def __init__(self, model: str = "base.en", compute_type: str = "int8") -> None:
        super().__init__(capabilities=stt.STTCapabilities(streaming=False, interim_results=False))
        from faster_whisper import WhisperModel

        self._model_name = model
        self._model = WhisperModel(model, device="cpu", compute_type=compute_type)

    @property
    def model(self) -> str:
        return f"faster-whisper/{self._model_name}"

    @property
    def provider(self) -> str:
        return "local"

    async def _recognize_impl(self, buffer, *, language: NotGivenOr[str] = NOT_GIVEN, conn_options: APIConnectOptions) -> stt.SpeechEvent:
        frame = utils.merge_frames(buffer)
        pcm = np.frombuffer(frame.data, dtype=np.int16).astype(np.float32) / 32768.0
        if frame.num_channels > 1:
            pcm = pcm.reshape(-1, frame.num_channels).mean(axis=1)
        if frame.sample_rate != 16000:  # Whisper wants 16 kHz
            n = int(len(pcm) * 16000 / frame.sample_rate)
            pcm = np.interp(np.linspace(0, len(pcm), n, endpoint=False), np.arange(len(pcm)), pcm).astype(np.float32)

        def run() -> str:
            segments, _ = self._model.transcribe(pcm, language="en", beam_size=1, vad_filter=False)
            return " ".join(s.text.strip() for s in segments).strip()

        text = await asyncio.to_thread(run)
        return stt.SpeechEvent(
            type=stt.SpeechEventType.FINAL_TRANSCRIPT,
            alternatives=[stt.SpeechData(language="en", text=text)],
        )


class PiperTTS(tts.TTS):
    def __init__(self, voice: str, rate: float = 1.0) -> None:
        from piper import PiperVoice

        self._voice_name = voice
        self._voice = PiperVoice.load(VOICES / f"{voice}.onnx")
        self._rate = rate
        super().__init__(capabilities=tts.TTSCapabilities(streaming=False), sample_rate=self._voice.config.sample_rate, num_channels=1)

    @property
    def model(self) -> str:
        return f"piper/{self._voice_name}"

    @property
    def provider(self) -> str:
        return "local"

    def synthesize(self, text: str, *, conn_options: APIConnectOptions = DEFAULT_API_CONNECT_OPTIONS) -> tts.ChunkedStream:
        return _PiperStream(tts=self, input_text=text, conn_options=conn_options)

    def pcm(self, text: str) -> bytes:
        from piper import SynthesisConfig

        cfg = SynthesisConfig(length_scale=1.0 / self._rate)
        return b"".join(chunk.audio_int16_bytes for chunk in self._voice.synthesize(text, syn_config=cfg))


class _PiperStream(tts.ChunkedStream):
    async def _run(self, output_emitter: tts.AudioEmitter) -> None:
        t: PiperTTS = self._tts  # type: ignore[assignment]
        output_emitter.initialize(request_id=utils.shortuuid(), sample_rate=t.sample_rate, num_channels=1, mime_type="audio/pcm")
        output_emitter.push(await asyncio.to_thread(t.pcm, self._input_text))
        output_emitter.flush()


class ClaudeLLM(lk_anthropic.LLM):
    """Claude through the LiveKit Anthropic plugin, with output effort set for each request."""

    def __init__(self, *, effort: str = "low", **kw) -> None:
        super().__init__(**kw)
        self._effort = effort

    def chat(self, *, extra_kwargs: NotGivenOr[dict] = NOT_GIVEN, **kw):
        extra = dict(extra_kwargs) if extra_kwargs else {}
        extra.setdefault("output_config", {"effort": self._effort})
        return super().chat(extra_kwargs=extra, **kw)
