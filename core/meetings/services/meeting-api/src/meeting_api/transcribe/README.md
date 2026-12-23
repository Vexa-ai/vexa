# transcribe: deferred transcription from the recording (#525)

Serves the sealed `POST /meetings/{meeting_id}/transcribe`: a completed meeting with a master
recording gains transcript rows on demand. Composes the recordings seam (finalize-on-read →
master bytes) and the collector's durable-write seam (`upsert_segments`); the STT hop speaks the
OpenAI-compatible `/v1/audio/transcriptions` contract on the deferred tier (503 + Retry-After
looped, bounded). The language is stored as a code of the sealed transcription-language catalog, and
a segment that cannot be placed in time is left out; every refusal is a typed `TranscribeFault` the
router maps to an HTTP status: never a silent `[]`.

## Front door
- `build_router(store, stt, resolve_master)`: the mountable route (the unified app mounts it).
- `transcribe_meeting(...)`: the flow core (callable directly in tests): owner-only,
  terminal-status gate, Q2 conflict on a second run, per-process in-flight guard.
- `TranscribeFault`: the typed refusal (`kind` + optional provider status/code).
- `normalize_language`: provider language value → catalog code (or None).
- `adapters.HttpSttTranscriber`: the STT client (`from_env()`: `TRANSCRIPTION_SERVICE_URL` /
  `TRANSCRIPTION_SERVICE_TOKEN` / #522's `TRANSCRIPTION_MODEL`, default `whisper-1`).
- `adapters.master_audio_resolver(repo, storage)`: recordings seam → `MasterResolver` port.
- `fakes.FakeSttTranscriber`: offline driver (app factory / conformance).

## Tests
`tests/test_transcribe_deferred.py`: real backends' answers and what must come of each.
