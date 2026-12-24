# meetings — the capture domain (join → capture → transcript)

The CAPTURE domain: it joins a meeting, captures + transcribes it, and emits a speaker-attributed
**`transcript.v1`**. It owns the bot (TS, the realtime capture/STT pipeline), the cloud
control-plane (`meeting-api`, Python), and a single-process desktop host — the same `bot/modules/` bricks
composed three ways (desktop process · bot container · split cloud services). TS where realtime audio
+ browser automation live; Python for the control-plane seams.

## Boundary (SoC)

**This domain is about:** joining meetings, capturing + transcribing them, the meeting row + bot
lifecycle, meeting status, and the **transcript** — it is the *single writer* of the transcript carrier
(P23). **It is never about:** chat, or what gets *extracted* from a transcript — that is the work of an
agent or of the [Brain](../brain/README.md), outside this domain. They reach it **only at the gateway**, over
published contracts (`transcript.v1`, `api.v1`). See
[`shared/docs/docs/architecture/modules.mdx`](../shared/docs/docs/architecture/modules.mdx).

## Seams

| Direction | Neighbour | Via | What crosses |
|---|---|---|---|
| produces | dashboard · collector · a client of the API | `meetings/shared/contracts/transcript.v1` | speaker-attributed segments + the live mutable bundle |
| consumes | runtime kernel | `meetings/shared/contracts/runtime.v1` | the bot is spawned as a `runtime.v1` workload (`POST /bots` → kernel) |
| produces | the meeting-bot | `meetings/shared/contracts/invocation.v1` | the bot's constructor (`VEXA_BOT_CONFIG` env, minted at spawn) |
| consumes | the meeting-bot | `meetings/shared/contracts/lifecycle.v1` | bot domain-status events → `POST /bots/internal/callback/lifecycle` FSM |
| publishes | the meeting-bot | `meetings/shared/contracts/acts.v1` | control→bot commands over redis `bot_commands:meeting:{id}` |
| produces | subscribers | `meetings/shared/contracts/webhook.v1` | signed outbound delivery envelope (`meeting.*`, `bot.failed`, …) |
| produces | gateway / dashboard | `meetings/shared/contracts/api.v1` | `GET /transcripts/{platform}/{native}` · `GET /meetings` · `POST /ws/authorize-subscribe` |
| produces | eval / replay | `meetings/shared/contracts/captured-signal.v1` | raw capture signal teed at the bot's capture bridge |
| produces | replay routing | `meetings/shared/contracts/flagged-issue.v1` | a flagged transcript/attribution bug → its captured signal |

## Contracts

**Owns**, each sealed in `meetings/shared/checks/seals/contracts.json`:

- the bot: [`invocation.v1`](shared/contracts/invocation.v1) · [`lifecycle.v1`](shared/contracts/lifecycle.v1) ·
  [`acts.v1`](shared/contracts/acts.v1) · [`bot-hot.v1`](shared/contracts/bot-hot.v1) ·
  [`session-profile.v1`](shared/contracts/session-profile.v1)
- the transcript: [`transcript.v1`](shared/contracts/transcript.v1) ·
  [`transcription.v1`](shared/contracts/transcription.v1) ·
  [`transcription-language.v1`](shared/contracts/transcription-language.v1)
- the native Zoom SDK runtime: [`sdk-join.v1`](shared/contracts/sdk-join.v1) ·
  [`sdk-capture.v1`](shared/contracts/sdk-capture.v1)
- outward: [`webhook.v1`](shared/contracts/webhook.v1) · [`service-authority.v1`](shared/contracts/service-authority.v1)
- diagnosis: [`captured-signal.v1`](shared/contracts/captured-signal.v1) ·
  [`flagged-issue.v1`](shared/contracts/flagged-issue.v1)

**Consumes:** [`meetings/shared/contracts/runtime.v1`](shared/contracts/runtime.v1) ·
[`meetings/shared/contracts/api.v1`](shared/contracts/api.v1).

## Isolated evaluation

- **L1 contract** — `node shared/contracts/<c>.v1/validate.mjs` (goldens ≡ schema, `gate:schema`).
- **L2 unit / L3 integration** — Python `meeting-api`: `cd meetings/meeting-api && uv run --group production pytest -q`
  (the whole modular monolith proves out with in-memory stores + fakeredis, no docker/bot).
  TS bot/desktop: `pnpm --filter @vexa/bot test`.
- **L2 replay (offline)** — `pnpm --filter @vexa/bot run replay` (deterministic captured-signal.v1
  replay, `gate:replay`); `node shared/checks/eval/flag.test.mjs` (flag→store→route).
- **L4 live+eval** — [`shared/checks/eval/`](shared/checks/eval/README.md): real bots join a live meeting, speak known clips, and
  score the resulting transcript (`./bin/eval.sh launch|drive|judge`).

## The services

Backend **hosts** that compose the meetings bricks (`bot/modules/`) into deployables. A service
imports bricks by their published `@vexa/*` packages + contracts — never another brick's
internals, never another domain (`gate:isolation`, `gate:graph`). Services are `"private"`
(not published libraries), so they're exempt from `gate:exports`.

| Service | What | Composition |
|---|---|---|
| [bot](bot/) | the meeting worker (TS): joins one meeting, captures, transcribes, then exits | spawned by the runtime kernel from an `invocation.v1` config |
| [meeting-api](meeting-api/) | the control plane (Python): bot lifecycle, transcript collector, meeting and transcript reads | `POST /bots` → runtime kernel |
| [discord-bot](discord-bot/) | the meeting worker for Discord voice channels (Python), community-contributed and off until you turn it on: each speaker's own audio stream, the same contracts | spawned by the runtime kernel from an `invocation.v1` config |
| [credential-broker](credential-broker/) | holds the credentials a person connects and the bots' saved sign-ins, and uses them without returning them | called by meeting-api over `credential-broker.v1` |
| [desktop](desktop/) | the all-in-one local host (TS) for the browser extension | ingest WS → `gmeet-pipeline` or `mixed-pipeline` → STT → `/transcripts`, one process |
| [transcription](transcription/) | the speech-to-text worker (faster-whisper, OpenAI audio API) | deployed on its own (`meetings/transcription/deploy`), reached over `TRANSCRIPTION_SERVICE_URL` |

The same bricks compose three ways — desktop (one process), bot (container), cloud (split
services). That's "microservices, each internally a modular monolith."

## Files that repeat in every part

| File | Why it is there |
|---|---|
| `uv.lock` | every Python package of the folder by version and hash, so that every install gets the same ones |
| `package-lock.json` | the same for the npm packages of a folder that is installed with npm, outside the TypeScript workspace |
| `tsconfig.json` | how the TypeScript package is compiled: it extends the root's `tsconfig.base.json` and says where the code is and where the output goes. The dashboard, the extension and transcript-rendering are not compiled with the workspace and have settings of their own; a package that differs for another reason says why in its file |
