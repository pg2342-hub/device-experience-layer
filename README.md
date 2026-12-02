# device-experience-layer

One engine, three AI devices that each sound like themselves: noise-cancelling headphones (Hush), a wearable fashion charm (Lark), and an artist's puck for the woods (Moss).

- **Persona kit** (`toolkit/`, TypeScript): a partner writes a YAML persona; the kit validates it and compiles a versioned bundle (prompts, reply schema, speech rules, device actions, memory policy).
- **Experience layer** (`experience/`): Claude replies inside the bundle's rules, with speech guards and one repair turn.
- **Memory encoder** (`memory/`): extract, police, resolve, scope. Updates replace old values, sensitive facts are never stored, and device-private memories stay on their device.
- **Voice loop** (`voice/`): LiveKit Agents with open speech models (Silero VAD, faster-whisper, Piper), timed end to end by a scripted caller in a real room.

Results and the write-up land here after the live runs.
