# recordings — chunk upload + finalize → `meeting.data` JSONB

Ported from the parent `recordings.internal_upload_recording` + `recording_finalizer` +
`recording_jsonb`. The bot streams recording chunks (authenticated by the MeetingToken it carries);
each chunk lands in object storage and is folded into the recording's JSONB payload under
`meeting.data['recordings']` — there is **NO separate recordings table**. Finalize concatenates a
recording's chunks into a master via the golden-locked `build_recording_master` codec (recording.v1)
and stamps the JSONB media-file.

## Front door
- `build_router(repo, storage)` — the mountable routes (the unified app mounts them): POST
  `/internal/recordings/upload`, POST `/internal/recordings/signal/settle`, GET `/recordings`, GET `/recordings/{id}/master`.
- `upload_chunk(...)` / `finalize_master(...)` — the flow core (callable directly in tests).
- `apply_chunk_to_recording` / `chunk_storage_key` / `master_storage_key` /
  `new_recording_numeric_id` / `session_recording_numeric_id` — the pure JSONB record materializers (no IO/DB).
- `Storage` / `RecordingRepo` ports + `SessionNotFound` + `MeetingErased` (`mutate_recordings`
  refuses a meeting whose recordings are deleted, under its row lock; a chunk or master written
  meanwhile is removed again).
- `storage_s3.py`, `storage_azure.py`, `storage_gcs.py` (the last two share `storage_cloud.py`), `sql.py` — the
  production sides of the two ports; `storage_choice.py` picks the store from `STORAGE_BACKEND`.
- `fakes` — `InMemoryStorage` / `InMemoryRecordingRepo` (offline drivers).

## Files

| File | What it holds |
|---|---|
| `router.py` | the routes, and the HTTP status of each failure |
| `upload_request.py` | who may upload: the bot with its meeting's token, or the internal tier |
| `upload.py` | one chunk: checked, stored, folded into the meeting's row |
| `hls.py` | a screen recording, stored one file at a time |
| `finalize.py` | one playable file out of the chunks |
| `listing.py`, `download.py` | a recording as a row of a list; the range and file name of a read |
| `record.py` | the recording's entry in the row, and what a chunk changes in it |
| `storage_keys.py`, `media.py` | object keys and stores; formats and content types |
| `signal_tapes.py`, `signal_tape_budget.py` | the tapes of what a bot heard, and how much of them is kept |
| `signal_tape_marks.py` | which tapes are kept longer, why and until when, and which faults of a call the service marks by itself |
| `signal_tape_withdrawal.py` | the last word on a tape in parts: kept, taken back because the meeting said no, or never said |
| `signal_tape_doors.py` | reading a tape: an instance admin only, and only with a row in the read log; setting its mark |
| `deletion.py`, `shared_access.py` | deleting a recording; whose recordings a person may also read |
| `codec.py`, `media_metadata.py` | joining chunks; making the result seekable |

## The JSONB shape
`meeting.data['recordings']` is a list of recording dicts (`id`, `session_uid`, `source="bot"`,
`status`, `media_files[]`). Each `media_files[]` entry tracks per-type cumulative
`file_size_bytes` / `chunk_count`, the chunk/master `storage_path`, and `is_final` / `finalized_by`
(Pack U.7 master-preserve + sticky-COMPLETED status are ported verbatim).

## Reads
Finalize runs lazily on read (`GET /recordings/{id}/master`, and `.../media/{mf}/raw` when the media
file's `assembled_chunk_count` is behind its `chunk_count`). It writes `meeting.data` only when the
master or its stamp changed, so repeated reads of a finished recording write nothing.
`.../media/{mf}/raw` streams the master from storage in bounded pieces (`Storage.open_range`) for
both 200 and 206 answers. Nothing finalizes a recording at meeting end.

Tests: `tests/`.
