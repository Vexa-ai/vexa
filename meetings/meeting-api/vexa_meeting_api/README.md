# meeting_api — the modular-monolith package (public surface = `__init__`)

The cloud control-plane, assembled as ONE uvicorn-able app. Public surface is
`meeting_api/__init__.py`: **`create_app(...)`** (the unified app factory) + `build_recording_master`
+ the front-doored sub-package modules. `create_app` composes the modules below onto one FastAPI app
(`app.py`) — the v0.12 unification (P2) of the parent `main.py`'s `include_router` list, each module
an isolated brick behind a port-seam.

| Module | Concern | HTTP surface (on the unified app) |
|---|---|---|
| `app.py` | `create_app(...)` — composes the modules onto ONE app; the shared `/health`. | `GET /health` |
| `lifecycle/` | **O-MTG-1** — the lifecycle.v1 receiver + meeting-state FSM; `lifecycle/callbacks/` mounts both callbacks on the app. | `POST /bots/internal/callback/lifecycle`, `POST /runtime/callback` |
| `bot_spawn/` | `POST /bots` — build the invocation.v1 invocation + mint the MeetingToken + spawn the meeting-bot over runtime.v1, eager-creating the MeetingSession. | `POST /bots` |
| `collector/` | the **folded-in** transcript backend (was the standalone transcription-collector): api.v1 reads + the `/ws` authorizer + the segments consumer. | `GET /transcripts/…`, `GET /meetings`, `POST /ws/authorize-subscribe` |
| `recordings/` | chunk upload + finalize → master in `meeting.data` JSONB (recording.v1). | `POST /internal/recordings/upload`, `GET /recordings`, `GET /recordings/{id}/master` |
| `bundle/` | a meeting as a portable file (meeting-bundle.v1): export the owner's meeting, import one as a new meeting the importer owns. | `GET /meetings/{meeting_id}/export`, `POST /meetings/import` |
| `transcribe/` | a recorded meeting that has no transcript gains one from its recording, on this deployment's STT backend. | `POST /meetings/{meeting_id}/transcribe` |
| `upload/` | a recording uploaded as a meeting: ffmpeg decodes it, this deployment's STT backend transcribes it in windows, the collector's import write lands it. | `POST /meetings/upload` |
| `session_profile/` | an authenticated bot's browser-session write-back (the `session-profile.v1` contract, vendored): the live authenticated bot's MeetingToken only, SESSION_PROFILE files only, stored with meeting-api's own S3 credentials (the bots' `BOT_S3_*` pair is read-only). | `PUT /internal/browser-session/{session_uid}` |
| `bot_accounts/` | bot accounts (ADR-0049): saved signed-in browser profiles kept in the credential broker (role `bots`); browser sessions a person signs one in through, live in their page (noVNC relayed from the workload); verify checks; the account a `POST /bots` joins as, its restore and write-back; `signed_out` when a bot finds it so. | `GET /bot-accounts`, `/bot-accounts/sessions…` (incl. `WS …/vnc`, `GET …/view/{path}`), `POST /bot-accounts/{id}/verify`, `DELETE /bot-accounts/{id}`, internal `/internal/bot-accounts/…`, `GET /internal/browser-session-check/{id}`, `GET /internal/browser-session/{session_uid}` |
| `meeting_token.py` | the MeetingToken, the one credential a bot holds: mint (bound to one session), verify, and `admit_session` — the one admit rule the lifecycle callback, the recording/tape upload and the authenticated session write-back all apply. | — |
| `runtime_signature.py` | verifies the runtime's `X-Runtime-Signature` on `POST /runtime/callback` (HMAC over time, URL and event, keyed from `RUNTIME_API_TOKEN`), refuses one outside the 300 s window, and refuses a replay (`ReplayGuard`, Redis-backed). | — |
| `stt_client.py` | the speech backend's client for recorded audio (`POST /v1/audio/transcriptions`, deferred tier): `transcribe/` and `upload/` send with it, each with its own `Patience` for a busy backend. | — |
| `sessions/` | the `MeetingSession` model + the shared SQLAlchemy mirror (Meeting/Transcription/MeetingSession) every module binds. | — |
| `recording_codec.py` | the pure master codec — `build_recording_master` (front door) → WebM byte-concat / WAV RIFF header-merge. The Python twin of `recording-codec.ts`, drift-locked by the recording.v1 goldens. | — |
| `webhooks/` | **O-MTG-2** — outbound delivery behind `WebhookSink`: HMAC, SSRF guard, event-filter, redis retry (webhook.v1). A library brick (lazily exposed). | — |
| `scheduling/` | **O-MTG-3** — compile a `ScheduledBot{cron\|at}` into a `POST /bots` job, Clock-gated (schedule.v1). A library brick (lazily exposed). | — |

Each module is **port-driven** (a `build_router(...)` over injected ports + in-memory `fakes` +
production `adapters`), so the SAME app runs with real adapters in prod and in-process fakes in the
gateway conformance harness — the conformance assertions therefore drive THIS shipped app.

Never imports another domain's internals: the SQLAlchemy models are a self-contained mirror
(`sessions/models.py`), and contracts (`meetings/shared/contracts/{lifecycle,webhook,invocation}.v1`,
`meetings/shared/contracts/runtime.v1`, `meetings/shared/contracts/api.v1`) are loaded **by path** (the seam). Deps
are pinned in `pyproject.toml`; `scheduling` (croniter) + `webhooks` (redis) are exposed lazily so a
consumer that only drives the REST surface needs neither.

## Transaction scope — a session block awaits only the session (#508)

**Rule:** inside `async with session_factory() as db:`, await *only* the session (`db.execute`,
`db.commit`, …) or a helper you hand `db` to. **Never await a different backend — Redis, httpx, S3,
the runtime — while a session is live.** Finish and close the DB work first, snapshot the rows you
need to plain values, *then* do the other I/O. A backend left `idle in transaction` across a slow
Redis/HTTP wait pins its pooled connection and convoys every other handler on the DB — the shape of
the 2026-07-09 lock-convoy incident (transcript reads held a transaction open across the live-segment
`hgetall`; fixed by splitting `_transcript_doc` into a DB-only phase and a post-session merge).

This is enforced statically by **`tests/test_tx_scope.py`** (stdlib `ast`, no deps): it fails on any
`await` of non-session I/O inside a session block, and on any `async def` that receives a live
session and awaits another backend. A genuinely-legitimate case goes in that file's `ALLOWLIST` with
a one-line justification — a reviewed decision, never a silent hole.

## P3 seams (NOT built here)
continue_meeting, max-bots / join-retry (bot_spawn), the always-on segments consumer loop
(collector), the master byte-stream download (recordings), and the production composition root that
wires the real adapters. Behavioral diagnostics + fixtures are P3.
