"""A recording's entry in the meeting's row, and what one more chunk changes in it."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Optional
import hashlib
import os
import uuid

from vexa_meeting_api.outputs.recordings.storage_keys import recording_stores, store_of

_STATUS_COMPLETED = "completed"

_STATUS_IN_PROGRESS = "in_progress"

#: The meeting statuses after which its bot sends no more chunks.
ENDED_STATUSES = ("completed", "failed")

_SOURCE_BOT = "bot"

#: The meeting ``data`` key that names the bot sessions whose recording its owner deleted.
DELETED_SESSIONS = "recording_deleted_sessions"


def bot_sessions(recordings: list) -> set:
    """The sessions of the bot recordings in ``recordings``."""
    return {r.get("session_uid") for r in recordings
            if isinstance(r, dict) and r.get("source") == _SOURCE_BOT and r.get("session_uid")}


def settle_deleted_sessions(data: dict, before: list, after: list, *, by_bot: bool, deleting: bool) -> None:
    """Keep in ``data`` the sessions whose bot recording a delete removed, and refuse a bot's write that would
    make a recording for one of them again: a chunk that lands after the delete finished must not bring the
    recording back. Raises ``RecordingDeleted``."""
    from vexa_meeting_api.outputs.recordings.errors import RecordingDeleted

    deleted = set(data.get(DELETED_SESSIONS) or [])
    if by_bot and bot_sessions(after) & deleted:
        raise RecordingDeleted
    if deleting:
        gone = bot_sessions(before) - bot_sessions(after)
        if gone - deleted:
            data[DELETED_SESSIONS] = sorted(deleted | gone)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def new_recording_numeric_id() -> int:
    """A random 12-digit recording id (parent ``new_recording_numeric_id``)."""
    return int(uuid.uuid4().int % 900000000000 + 100000000000)


def session_recording_numeric_id(session_uid: str) -> int:
    """The 12-digit id of a bot session's one recording, derived from the session.

    A chunk object is stored under this id before the JSONB fold takes its row lock, so every upload
    of the session must arrive at it without reading the row: the first ``audio`` and
    ``video`` chunks come at the same moment."""
    digest = int.from_bytes(hashlib.sha256(session_uid.encode("utf-8")).digest()[:8], "big")
    return digest % 900000000000 + 100000000000


#: No recording runs this long; a time past it is a broken clock, not a gap.
_MAX_OFFSET_MS = 48 * 3600 * 1000

_MAX_CONTINUITY_ENTRIES = 1000

_REASON = re.compile(r"[a-z][a-z0-9_]{0,39}")


def _is_ms(value: Any) -> bool:
    # A JSON integer can be too large for a float; far outside every bound below, it is refused here.
    return type(value) in (int, float) and abs(value) < 1e15


def valid_gaps(gaps: Any) -> list[dict]:
    """The uploader's ``gaps`` — times missing from the recording, in ms from its start — reduced to
    the well-formed ones."""
    out = []
    for gap in gaps[:_MAX_CONTINUITY_ENTRIES] if isinstance(gaps, list) else []:
        if not isinstance(gap, dict):
            continue
        start, end, reason = gap.get("start_ms"), gap.get("end_ms"), gap.get("reason")
        if _is_ms(start) and _is_ms(end) and 0 <= start < end <= _MAX_OFFSET_MS:
            out.append({"start_ms": int(start), "end_ms": int(end),
                        "reason": reason if isinstance(reason, str) and _REASON.fullmatch(reason) else "unknown"})
    return out


def valid_parts(parts: Any, capture_started_at_ms: Optional[float] = None) -> list[dict]:
    """The uploader's ``parts`` — the separately started containers the chunks belong to — or ``[]``
    when any entry is malformed, out of order or far from the recording's own start: half a list would
    join the chunks wrongly, and a wrong clock would put hours of silence between them."""
    if not isinstance(parts, list) or len(parts) > _MAX_CONTINUITY_ENTRIES:
        return []
    out: list[dict] = []
    for part in parts:
        seq = part.get("chunk_seq") if isinstance(part, dict) else None
        at = part.get("started_at_ms") if isinstance(part, dict) else None
        if type(seq) is not int or seq < 0 or not _is_ms(at) or not 1e12 < at < 1e14:
            return []
        if out and (seq <= out[-1]["chunk_seq"] or not 0 <= at - out[0]["started_at_ms"] <= _MAX_OFFSET_MS):
            return []
        if capture_started_at_ms is not None and abs(at - capture_started_at_ms) > _MAX_OFFSET_MS:
            return []
        out.append({"chunk_seq": seq, "started_at_ms": int(at)})
    return out


def mark_gaps(rec: dict, gaps: list[dict]) -> None:
    """Say on the recording that ``gaps`` are missing from it. Uploads are cumulative, so a longer list
    replaces a shorter one and a retried older chunk takes nothing back."""
    if gaps and len(gaps) >= len(rec.get("gaps") or []):
        rec["incomplete"] = True
        rec["gaps"] = gaps


#: On a recording closed by ``close_unfinished``: its bot's final chunk had not come. That chunk, if it
#: still comes, takes the mark back.
CLOSED_WITHOUT_FINAL = "closed_without_final"


def close_unfinished(rec: dict) -> bool:
    """End a recording whose meeting is over but whose bot never sent its final chunk: it is complete as
    far as it goes, and it says that its end may be missing. True when it was closed now."""
    if rec.get("status") != _STATUS_IN_PROGRESS:
        return False
    rec["status"] = _STATUS_COMPLETED
    rec["completed_at"] = now_iso()
    rec["incomplete"] = True
    rec[CLOSED_WITHOUT_FINAL] = True
    return True


def apply_chunk_to_recording(
    existing_rec: Optional[dict],
    *,
    recording_id: int,
    meeting_id: int,
    user_id: int,
    session_uid: str,
    media_type: str,
    media_format: str,
    storage_path: str,
    file_size: int,
    chunk_seq: int,
    is_final: bool,
    duration_seconds: Optional[float],
    sample_rate: Optional[int],
    capture_started_at_ms: Optional[float] = None,
    parts: Any = None,
    gaps: Any = None,
) -> tuple[dict, bool]:
    """Fold one uploaded chunk into the recording payload.

    ``existing_rec`` is the prior recording dict for this (session_uid, source=bot), or ``None`` to
    start fresh. Returns ``(rec_payload, status_transitioned_to_completed)``; the caller places
    ``rec_payload`` into ``data['recordings']`` and commits.
    """
    if existing_rec is None:
        rec_payload: dict[str, Any] = {
            "id": recording_id,
            "meeting_id": meeting_id,
            "user_id": user_id,
            "session_uid": session_uid,
            "source": _SOURCE_BOT,
            "status": _STATUS_COMPLETED if is_final else _STATUS_IN_PROGRESS,
            "created_at": now_iso(),
            "completed_at": now_iso() if is_final else None,
            "media_files": [],
        }
        was_completed = False
    else:
        rec_payload = dict(existing_rec)
        was_completed = rec_payload.get("status") == _STATUS_COMPLETED

    status_transitioned = False
    prior_media_files = list(rec_payload.get("media_files") or [])
    prior_same_type = next((mf for mf in prior_media_files if mf.get("type") == media_type), None)
    prior_bytes = int((prior_same_type or {}).get("file_size_bytes") or 0) if prior_same_type else 0
    prior_chunk_count = int((prior_same_type or {}).get("chunk_count") or (1 if prior_same_type else 0))
    prior_first_chunk_at = (prior_same_type or {}).get("first_chunk_at") if prior_same_type else None
    # The bot sends its chunks strictly in order, so a chunk numbered at or below the last one counted
    # was counted already: a retry of the last one replaces it in the counts, and an earlier try that
    # lands late changes neither the counts nor the last number. Either overwrote its own object.
    last_seq = (prior_same_type or {}).get("chunk_seq")
    late = type(last_seq) is int and chunk_seq < last_seq
    last_size = file_size
    if late:
        last_size = int(prior_same_type.get("last_chunk_size_bytes") or 0)
        chunk_seq = last_seq
        cumulative_bytes, cumulative_chunk_count = prior_bytes, prior_chunk_count
    else:
        if chunk_seq == last_seq:
            prior_bytes -= int(prior_same_type.get("last_chunk_size_bytes") or 0)
            prior_chunk_count -= 1
        cumulative_bytes = (prior_bytes + file_size) if prior_same_type else file_size
        cumulative_chunk_count = (prior_chunk_count + 1) if prior_same_type else 1
    first_chunk_at = prior_first_chunk_at or now_iso()
    media_files = [mf for mf in prior_media_files if mf.get("type") != media_type]

    # A finalized master's path is kept against a late chunk's overwrite.
    prior_sp = (prior_same_type or {}).get("storage_path") or ""
    prior_is_final = bool((prior_same_type or {}).get("is_final"))
    master_finalized = (
        prior_sp.endswith("/audio/master.webm")
        or prior_sp.endswith("/audio/master.wav")
        or prior_is_final
    )
    # #491 — the empty is_final "signal" chunk (file_size == 0) is a zero-byte COMPLETED marker, NOT
    # playable bytes. It must NEVER become media_files.storage_path: when a prior data chunk of this
    # type exists, keep pointing at THAT (the master is assembled from all chunks on read). Before this
    # guard an empty-final fold set storage_path to the zero-byte signal object, and GET .../raw
    # (which trusted is_final as "storage_path is playable") served 0 bytes for a confirmed upload.
    empty_signal = file_size == 0 and prior_same_type is not None
    keep_prior_path = master_finalized or empty_signal or late
    new_storage_path = prior_sp if keep_prior_path else storage_path
    new_is_final = True if master_finalized else is_final

    # Keep the capture clock fixed across retries, later chunks and the final empty marker.
    origin = (prior_same_type or {}).get("capture_started_at_ms")
    if origin is None and type(capture_started_at_ms) in (int, float) and 1e12 < capture_started_at_ms < 1e14:
        origin = capture_started_at_ms
    # The restarts of the recorder, needed to assemble the master (each part is its own container).
    known_parts = (prior_same_type or {}).get("parts") or []
    new_parts = valid_parts(parts, origin)
    if len(new_parts) >= len(known_parts):
        known_parts = new_parts
    mark_gaps(rec_payload, valid_gaps(gaps))
    backend = (os.environ.get("STORAGE_BACKEND") or "").strip().lower() or "minio"
    # The operator changed the store while this recording was being uploaded: its earlier chunks are
    # still in the other one, and a deletion has to know.
    earlier = sorted((recording_stores({"media_files": [prior_same_type]}) if prior_same_type else set())
                     - {store_of(backend)})
    media_files.append({
        **({"parts": known_parts} if known_parts else {}),
        **({"earlier_stores": earlier} if earlier else {}),
        **({"capture_started_at_ms": origin} if origin is not None else {}),
        "id": (prior_same_type or {}).get("id") or new_recording_numeric_id(),
        "type": media_type,
        "format": media_format,
        "storage_path": new_storage_path,
        "storage_backend": backend,
        "file_size_bytes": cumulative_bytes,
        "last_chunk_size_bytes": last_size,
        "chunk_count": cumulative_chunk_count,
        "duration_seconds": duration_seconds,
        "chunk_seq": chunk_seq,
        "first_chunk_at": first_chunk_at,
        "metadata": {"sample_rate": sample_rate} if sample_rate else {},
        "created_at": now_iso(),
        "is_final": new_is_final,
        "finalized_at": (prior_same_type or {}).get("finalized_at"),
        "finalized_by": (prior_same_type or {}).get("finalized_by"),
    })
    rec_payload["media_files"] = media_files

    # Advertise the stable master route per available media type so a player can surface the recording
    # as soon as a chunk lands (clients gate on ``playback_url.audio``); the master is built and its
    # bytes resolved lazily on the first ``GET /recordings/{id}/master`` (finalize-on-read).
    _types_present = {mf["type"] for mf in media_files}
    rec_payload["playback_url"] = {
        **(rec_payload.get("playback_url") or {}),  # the HLS address a screen recording added
        "audio": f"/recordings/{recording_id}/master?type=audio" if "audio" in _types_present else None,
        "video": f"/recordings/{recording_id}/master?type=video" if "video" in _types_present else None,
    }

    if is_final:
        closed_early = bool(rec_payload.pop(CLOSED_WITHOUT_FINAL, False))
        if closed_early and not rec_payload.get("gaps"):
            rec_payload.pop("incomplete", None)
        rec_payload["status"] = _STATUS_COMPLETED
        rec_payload["completed_at"] = now_iso()
        status_transitioned = not was_completed or closed_early
    elif not was_completed:
        # Terminal state is sticky — never downgrade COMPLETED → IN_PROGRESS on a stray late chunk.
        rec_payload["status"] = _STATUS_IN_PROGRESS

    return rec_payload, status_transitioned
