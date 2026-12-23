# meetings/services — the hosts

Backend **hosts** that compose the meetings bricks (`modules/`) into deployables. A service
imports bricks by their published `@vexa/*` packages + contracts — never another brick's
internals, never another domain (`gate:isolation`, `gate:graph`). Services are `"private"`
(not published libraries), so they're exempt from `gate:exports`.

| Service | What | Composition |
|---|---|---|
| [bot](bot/) | the meeting worker (TS): joins one meeting, captures, transcribes, then exits | spawned by the runtime kernel from an `invocation.v1` config |
| [meeting-api](meeting-api/) | the control plane (Python): bot lifecycle, transcript collector, meeting and transcript reads | `POST /bots` → runtime kernel |
| [desktop](desktop/) | the all-in-one local host (TS) for the browser extension | ingest WS → `gmeet-pipeline` or `mixed-pipeline` → STT → `/transcripts`, one process |
| [transcription](transcription/) | the speech-to-text worker (faster-whisper, OpenAI audio API) | deployed on its own (`deploy/transcription`), reached over `TRANSCRIPTION_SERVICE_URL` |

The same bricks compose three ways — desktop (one process), bot (container), cloud (split
services). That's "microservices, each internally a modular monolith."
