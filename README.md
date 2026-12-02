# device-experience-layer

Demo page: https://pranavgudise.dev/device-experience-layer/

One engine, three AI devices that each sound like themselves: noise-cancelling headphones (Hush), a wearable fashion charm (Lark), and an artist's puck for the woods (Moss). Each part is held to a go-live gate on recorded Claude runs.

| Part | Where | Gate today |
|---|---|---|
| Persona kit (TypeScript): validates a partner's YAML and compiles a versioned bundle (prompts, reply schema, speech rules, actions, memory policy) | `toolkit/`, `personas/`, `bundles/` | CI tests, bundle drift check |
| Experience layer (Python): structured replies, speech guards, one repair turn, quiet hours in code | `experience/` | GO, 86 to 90 of 90 turns per run, 0 critical (generic prompt: NO-GO) |
| Memory encoder: extract with evidence, police, resolve by slot, scope by device | `memory/` | GO, 29 to 30 of 30 scenarios per run (raw transcript: NO-GO) |
| Voice loop: LiveKit Agents with Silero VAD, faster-whisper and Piper, timed by a scripted caller in a real room | `voice/` | 3.2 s median pause, stops in 0.4 to 0.8 s when talked over |

The first live run was NO-GO on both gates; what it caught and how it was fixed is on the demo page and in the git history.

## Run it

```
pip install -r requirements.txt
python -m pytest -q tests
golive run golive_persona.yml          # replays runs/persona/layer, no API key needed
golive run golive_memory.yml
cd toolkit && npm ci && npm test
```

Live runs (`.github/workflows/live.yml`, `voice.yml`) need an `ANTHROPIC_API_KEY` secret and commit their runs and logs back to `runs/`.
