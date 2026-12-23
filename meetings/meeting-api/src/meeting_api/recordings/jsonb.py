"""recording.v1 JSONB record materialization — the ``meeting.data['recordings'][]`` writer.

Ported from the parent ``recording_jsonb.py``: fold one uploaded chunk into the recording's JSONB
payload — per-type ``media_files`` cumulative tracking, late-chunk-master-preserve (Pack U.7), and
sticky COMPLETED status. PURE dict logic, NO IO/DB: the route keeps the storage upload + the row
lock + commit; this owns only the record shape (recordings live in ``meetings.data`` JSONB — there
is NO separate recordings table).
"""
from __future__ import annotations

import hashlib
import os
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

_STATUS_COMPLETED = "completed"
_STATUS_IN_PROGRESS = "in_progress"
_SOURCE_BOT = "bot"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def new_recording_numeric_id() -> int:
    """A random 12-digit recording id (parent ``new_recording_numeric_id``)."""
    return int(uuid.uuid4().int % 900000000000 + 100000000000)


def store_of(label: Optional[str]) -> str:
    """The store a ``STORAGE_BACKEND`` value or a ``storage_backend`` label names: ``azure``, ``gcs``,
    or ``s3`` for every other one, an absent label included (all of them meant the S3-compatible
    store, the only one there was)."""
    name = str(label or "").strip().lower()
    return name if name in ("azure", "gcs") else "s3"


def recording_stores(recording: dict) -> set[str]:
    """Every store that holds bytes of ``recording``, from its media files' labels."""
    stores: set[str] = set()
    for mf in recording.get("media_files") or []:
        if isinstance(mf, dict):
            stores.add(store_of(mf.get("storage_backend")))
            stores.update(store_of(label) for label in mf.get("earlier_stores") or [])
    return stores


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
            "created_at": _now_iso(),
            "completed_at": _now_iso() if is_final else None,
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
    cumulative_bytes = (prior_bytes + file_size) if prior_same_type else file_size
    cumulative_chunk_count = (prior_chunk_count + 1) if prior_same_type else 1
    first_chunk_at = prior_first_chunk_at or _now_iso()
    media_files = [mf for mf in prior_media_files if mf.get("type") != media_type]

    # Pack U.7 — preserve a finalized master path against a late-chunk overwrite.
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
    keep_prior_path = master_finalized or empty_signal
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
        "last_chunk_size_bytes": file_size,
        "chunk_count": cumulative_chunk_count,
        "duration_seconds": duration_seconds,
        "chunk_seq": chunk_seq,
        "first_chunk_at": first_chunk_at,
        "metadata": {"sample_rate": sample_rate} if sample_rate else {},
        "created_at": _now_iso(),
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
        rec_payload["status"] = _STATUS_COMPLETED
        rec_payload["completed_at"] = _now_iso()
        status_transitioned = not was_completed
    elif not was_completed:
        # Terminal state is sticky — never downgrade COMPLETED → IN_PROGRESS on a stray late chunk.
        rec_payload["status"] = _STATUS_IN_PROGRESS

    return rec_payload, status_transitioned


#: The media a bot uploads as recording chunks, and their formats: an audio stream (WAV, or Opus in
#: WebM), the video capture (WebM, Matroska or MP4). Both are path segments of a chunk's object key, so
#: only these values reach one; the upload route refuses anything else before it reads the body.
RECORDING_MEDIA_TYPES = ("audio", "video")
RECORDING_MEDIA_FORMATS = ("wav", "webm", "mkv", "mp4")


def chunk_storage_key(
    *, user_id: int, recording_id: int, session_uid: str, media_type: str, media_format: str,
    chunk_seq: int,
) -> str:
    """The object key for one uploaded chunk (parent's scheme — ``media_type`` in the path keeps
    audio/video from colliding at ``chunk_seq=0``). ``media_type`` and ``media_format`` MUST be in
    ``RECORDING_MEDIA_TYPES`` / ``RECORDING_MEDIA_FORMATS``."""
    if media_type not in RECORDING_MEDIA_TYPES:
        raise ValueError(f"unknown recording media_type; known: {list(RECORDING_MEDIA_TYPES)}")
    if media_format not in RECORDING_MEDIA_FORMATS:
        raise ValueError(f"unknown recording media_format; known: {list(RECORDING_MEDIA_FORMATS)}")
    return (
        f"recordings/{user_id}/{recording_id}/{session_uid}/{media_type}/"
        f"{chunk_seq:06d}.{media_format}"
    )


def master_storage_key(chunk_key: str, media_format: str) -> str:
    """The master object key for a recording's media file — ``<chunk-prefix>/master.<fmt>`` (the
    finalizer's ``_chunk_prefix(storage_path) + '/master.<fmt>'``)."""
    prefix = chunk_key.rsplit("/", 1)[0]
    return f"{prefix}/master.{media_format}"


# ── captured-signal tapes (O-TEL-1) ─────────────────────────────────────────────────────────────
# A tape is NOT a recording. It is an internal fixture — the raw captured-signal.v1 stream a bot
# teed for offline replay — and it deliberately does NOT fold into ``meeting.data['recordings']``:
# folding would make a "recording" appear in ``GET /recordings`` for every meeting the user never
# asked to record, carrying a media_files entry no player can open.
#
# Its keyspace is TOP-LEVEL ``signal/`` rather than a ``signal/`` folder nested inside a recording's
# prefix. That is the janitor's constraint, not an aesthetic one: the budget sweep lists every tape
# in the bucket on a timer, and a nested layout would force it to page through every recording chunk
# object in the deployment to find them. A top-level prefix keeps the sweep O(tapes).
_SIGNAL_PREFIX = "signal"
SIGNAL_ROOT_PREFIX = f"{_SIGNAL_PREFIX}/"
# The files one bot session leaves: the frame/hint tape, the STT round-trip sidecar, the Teams
# closed-caption sidecar, the transport (RTP contributing-source) sidecar, and the observations
# sidecar (every typed diagnostic the capture path emitted, which used to live only in a pod's
# log). A CLOSED set — the part name lands in an object key, so it is never caller-shaped (the
# session_uid in the key is already constrained by find_session).
#
# `stt`, `captions`, `csrc` and `observations` are SIDECARS rather than record types inside the
# tape because
# captured-signal.v1 is sealed at three records (SessionHeader · CapturedFrame · HintEvent): a
# fourth would make every stored session fail its own contract, and the replay loader validates
# line by line, so the tape would stop replaying the moment a Teams meeting produced a caption.
# Adding a caption or transition record to the contract is a v2 decision, not a side effect of
# wiring a lane.
#
# `botlog` and `transcript` are the two parts that are not signal at all. The first is what the bot
# SAID about its own run — the commentary a human debugs from, which until now lived only in a pod
# deleted minutes later, so every "why did it do that?" began by asking for a log nobody still had.
# It is also the ONLY part that may arrive TRUNCATED (with the drop named inside it) rather than
# skipped: nothing folds a log, a human reads it. The second is the transcript a viewer was
# actually left with after every retraction — a fold over the publish stream that every consumer
# performs and nobody stored, so "what did this meeting say?" could only be answered by re-running
# it against a redis that no longer exists.
SIGNAL_TAPE_PARTS = ("captured-signal", "stt", "captions", "csrc", "observations", "botlog", "transcript")
# Not every part is JSONL — the bot log is plain text, and its key must carry its real extension or
# a curator who downloads it gets a file their tools will try to parse a line at a time as JSON.
SIGNAL_TAPE_PART_FORMATS = {"botlog": "txt"}
# Promotion marker: an object beside a tape meaning "this one is in the regression library, keep
# it". A marker OBJECT rather than a DB flag so the janitor stays PURE STORAGE — it needs no DB
# session, and a promoted tape survives even if its meeting row is gone.
SIGNAL_PROMOTED_MARKER = "PROMOTED"


def signal_meeting_prefix(*, user_id: int, meeting_id: int) -> str:
    """The prefix holding EVERY tape of one owned meeting (all its bot sessions) — what a deletion of
    that meeting's fixtures erases."""
    return f"{SIGNAL_ROOT_PREFIX}{user_id}/{meeting_id}/"


def signal_tape_prefix(*, user_id: int, meeting_id: int, session_uid: str) -> str:
    """The prefix holding ONE bot session's tape (both parts + any promotion marker).

    Keyed by the SESSION, not by a recording id: a tape exists for meetings that were never
    recorded, so there is often no recording to hang it off, and minting a synthetic recording id
    would only create a second identifier for the same thing. ``meeting_id`` is the join back to the
    meeting row; ``session_uid`` (the bot's connectionId) is what a curator actually looks up.
    """
    return f"{signal_meeting_prefix(user_id=user_id, meeting_id=meeting_id)}{session_uid}/"


def signal_tape_key(*, user_id: int, meeting_id: int, session_uid: str, part: str,
                    media_format: str = "jsonl") -> str:
    """The object key for one tape part. ``part`` MUST be in ``SIGNAL_TAPE_PARTS``."""
    if part not in SIGNAL_TAPE_PARTS:
        raise ValueError(f"unknown signal tape part {part!r}; known: {list(SIGNAL_TAPE_PARTS)}")
    prefix = signal_tape_prefix(user_id=user_id, meeting_id=meeting_id, session_uid=session_uid)
    return f"{prefix}{part}.{media_format}"
