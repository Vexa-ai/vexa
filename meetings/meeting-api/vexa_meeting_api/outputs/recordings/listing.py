"""A recording as a row of a list: which fields it keeps and the order of the page."""
from __future__ import annotations


#: Default page size for ``GET /recordings``. The route used to have none: it answered with every
#: recording the account had ever made, full detail, oldest first — 201 rows and 1.6 MB for one
#: dogfooding account, straight into a calling model's context through the MCP's `list_recordings`
#: (fr_db203061a7a1d953). A default is what makes the first call cheap for a caller who did not
#: know to ask; the cap is what keeps it cheap for one who asks for too much.
DEFAULT_LIST_LIMIT = 50

MAX_LIST_LIMIT = 200

#: Per-media-file keys the LIST row keeps. Everything else on a media file describes HOW the bytes
#: were assembled — `chunk_seq`, `chunk_count`, `last_chunk_size_bytes`, `first_chunk_at`,
#: `storage_path`, `storage_backend`, `is_final`, `finalized_at/by`, `metadata` — which is upload
#: bookkeeping no list renders and no caller can act on. It stays whole on
#: ``GET /recordings/{id}``, which is where a caller goes when they want one recording.
LIST_MEDIA_FILE_KEYS = ("id", "type", "format", "duration_seconds", "file_size_bytes", "capture_started_at_ms")

#: Top-level keys the LIST row keeps. `playback_url` is the one a client actually follows, so it
#: stays; `user_id`/`session_uid`/`source` identify the producer, not the recording, and the
#: caller already knows they are themselves.
LIST_RECORDING_KEYS = (
    "id", "meeting_id", "status", "created_at", "completed_at", "playback_url",
    "deletion_pending", "incomplete", "gaps",
)


def list_sort_key(rec: dict) -> tuple:
    """NEWEST FIRST, deterministically.

    There is no recordings table — recordings live inside ``meeting.data`` JSONB (see
    ``recordings/record.py``), so this cannot be an ``ORDER BY`` and the stored order is worse than
    arbitrary: an upload appends the freshest recording to the TAIL of its meeting's list, so
    the natural order is oldest-first. `created_at` is a UTC ISO-8601 string from ``now_iso()``, so
    lexicographic ordering IS chronological ordering; the id breaks ties so a page boundary does not
    move between two calls.
    """
    return (str(rec.get("created_at") or ""), rec.get("id") or 0)


def project_list_recording(rec: dict) -> dict:
    """One recording, shaped for a LIST row.

    ``duration_seconds`` is lifted to the top level as the longest of the recording's media files —
    a list wants "how long is this", and the answer otherwise only exists per media file. The audio
    and video tracks of one recording are the same take, so the longest is the recording's length.
    """
    out = {k: rec[k] for k in LIST_RECORDING_KEYS if k in rec}
    media = rec.get("media_files")
    media = media if isinstance(media, list) else []
    out["media_files"] = [
        {k: m[k] for k in LIST_MEDIA_FILE_KEYS if k in m}
        for m in media if isinstance(m, dict)
    ]
    durations = [m.get("duration_seconds") for m in media
                 if isinstance(m, dict) and isinstance(m.get("duration_seconds"), (int, float))]
    out["duration_seconds"] = max(durations) if durations else None
    return out
