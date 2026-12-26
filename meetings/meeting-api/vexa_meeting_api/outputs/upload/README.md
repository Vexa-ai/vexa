# upload — a recording becomes a meeting

_meeting-api · module · `POST /meetings/upload` (ADR-0051)._

User and operator page, with every refusal and limit: `shared/docs/docs/api/meetings.mdx#upload-a-recording`.

The route refuses what it cannot do before it stores a byte, then probes the file and creates the
row (`platform: upload`, status `idle`, `data.upload.deadline`) and answers `202`. After the
response the job decodes the file to 16 kHz mono (`audio.decode`, audio containers only) and sends
it to this deployment's STT backend in 30-second windows (`audio.transcribe`, `audio.asker`). The
segments land through `TranscriptStore.complete_transcript_import` (source `upload`); a failure ends
the row through `TranscriptStore.fail_upload` with a typed fault. A row whose job died with its
process is failed by the `upload-deadline` loop (`boot/loops_transcript.py`) once its deadline has passed.

## Front door (`__init__.py`)

- `build_router(store, backend, publish, authority_configured=, client=)` — mounted by
  `vexa_meeting_api.app.create_app`.

## Depends on

`outputs/transcripts` (the import write, the upload failure writes, the status publish), `bot_accounts.feature`
(the switch), `stt_client` (the service's one speech client), ffmpeg and ffprobe in the image.

## Verify

`uv run pytest vexa_meeting_api/outputs/upload/tests/test_upload.py`, from the service root (the ffmpeg test needs ffmpeg; the SQL test needs
`MEETING_API_TEST_DATABASE_URL`).
