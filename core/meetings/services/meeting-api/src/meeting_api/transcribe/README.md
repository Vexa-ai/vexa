# transcribe: deferred transcription from the recording (#525)

Serves the sealed `POST /meetings/{meeting_id}/transcribe`: a completed meeting with a master
recording gains transcript rows on demand. Composes the recordings seam (finalize-on-read →
master bytes) and the collector's durable-write seam (`upsert_segments`); the STT hop is the
service's one speech client, `stt_client`, on the deferred tier; a busy backend (503) is waited for within
the caller's own request. The language is stored as a code of the sealed transcription-language catalog, and
a segment that cannot be placed in time is left out; every refusal is a typed `TranscribeFault` the
router maps to an HTTP status: never a silent `[]`.

Off unless `VEXA_FEATURES` switches on `recording_transcribe`. The audio goes only to a backend this
deployment operates, with the credential the caller's bots would use; a caller whose bots use their own
endpoint is refused (`own_backend`), and so is every caller where a service authority admits bots.

## Front door
- `build_router(store, stt_for, resolve_master)`: the mountable route (the unified app mounts it).
- `transcribe_meeting(...)`: the flow core (callable directly in tests): owner-only,
  only after the meeting ended, a second run refused, per-process in-flight guard.
- `TranscribeFault`: the typed refusal (`kind` + optional provider status/code).
- `normalize_language`: provider language value → catalog code (or None).
- `adapters.HttpSttTranscriber`: a recording sent over `stt_client`; `transcriber_for(url, token, model, owned)` makes
  one from the caller's bot settings.
- `adapters.master_audio_resolver(repo, storage)`: recordings seam → `MasterResolver` port.
- `fakes.FakeSttTranscriber`: offline driver for tests.

## Tests
`tests/test_transcribe_deferred.py`: real backends' answers and what must come of each.
