"""Import a meeting-bundle.v1 archive as a new meeting.

The new meeting belongs to the importer and nobody else: new ids, no workspace, no share, no
readers. The source's ids survive only as provenance in its annotations. Every byte lands
through the writer that already owns it, and completing the transcript is the last write, so a
failure before it leaves nothing behind.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import BinaryIO, Callable, Optional

from vexa_meeting_api.outputs.bundle.archive import (
    BundleRefused, MediaBlob, ParsedBundle, clean_text, read_bundle,
)
from vexa_meeting_api.outputs.bundle.errors import ImportFailed
from vexa_meeting_api.outputs.bundle.ports import BundleMeetings
from vexa_meeting_api.outputs.bundle.preview import preview
from vexa_meeting_api.outputs.bundle.provenance import SOURCE, annotations_for_import, find_duplicate
from vexa_meeting_api.outputs.bundle.transcript_part import MAX_SPEAKER_CHARS, MAX_TEXT_CHARS, iso, parse_time
from vexa_meeting_api.outputs.recordings import new_recording_numeric_id
from vexa_meeting_api.outputs.recordings.ports import RecordingRepo, Storage
from vexa_meeting_api.outputs.recordings.storage_keys import master_key
from vexa_meeting_api.outputs.transcripts.import_ import normalize_segments, session_uid_for

MAX_NOTES_CHARS = 200000


async def import_bundle(
    store: BundleMeetings, recording_repo: RecordingRepo, storage: Storage, *,
    user_id: int, raw: "bytes | BinaryIO", dry_run: bool, log_event: Callable,
) -> dict:
    """Validate ``raw`` and, unless ``dry_run``, land it as a new meeting the caller owns.
    ``raw`` is bytes or the spooled upload, which must stay open until this returns: each
    recording is read from it as it is stored.

    Returns the preview, with ``dry_run: True`` or with
    ``{imported, meeting_id, status, start_time, end_time}``. Raises ``BundleRefused`` for every
    refusal of the archive and ``ImportFailed`` when a valid archive could not be written."""
    parsed = read_bundle(raw)
    duplicate_of = await find_duplicate(store, user_id, parsed.bundle_id)
    view = preview(parsed, duplicate_of)
    if dry_run:
        return {"dry_run": True, **view}
    _refuse_duplicate(duplicate_of)
    raw_segments = _segments_or_refuse(parsed)

    meeting_id = await _plan_meeting(store, user_id, parsed)
    session_uid = session_uid_for(SOURCE, meeting_id)
    written_keys: list[str] = []
    try:
        for blob in parsed.media:
            await _store_recording(recording_repo, storage, blob, user_id=user_id,
                                   meeting_id=meeting_id, session_uid=session_uid,
                                   written_keys=written_keys)
        await _annotate(store, user_id, meeting_id, parsed)
        result = await _complete_transcript(store, user_id, meeting_id, parsed, raw_segments, session_uid)
    except BaseException:
        await _undo(store, storage, user_id, meeting_id, written_keys)
        raise

    log_event("meeting_bundle_imported", audience="user", span="meetings.bundle.import",
              user_id=user_id, meeting_id=str(meeting_id),
              fields={"bundle_id": parsed.bundle_id, "segments": len(raw_segments),
                      "media": len(parsed.media), "handoff": view["handoff"]})
    return {"imported": True, "meeting_id": meeting_id, "status": "completed",
            "start_time": result.get("start_time"), "end_time": result.get("end_time"), **view,
            "duplicate_of": None}


def _refuse_duplicate(duplicate_of: "int | None") -> None:
    """Raises ``BundleRefused("duplicate_import")`` naming the meeting already imported."""
    if duplicate_of is not None:
        raise BundleRefused("duplicate_import",
                            f"this bundle was already imported as meeting {duplicate_of}; "
                            "delete that meeting first to import it again")


def _segments_or_refuse(parsed: ParsedBundle) -> list:
    """The bundle's segments, text cleaned. Raises ``BundleRefused("invalid_part")`` for a
    bundle with no transcript: this version imports none."""
    segments = [{**s, "text": clean_text(s["text"], MAX_TEXT_CHARS) or "",
                 "speaker": clean_text(s["speaker"], MAX_SPEAKER_CHARS) or None}
                for s in parsed.transcript["segments"]]
    if not segments:
        raise BundleRefused("invalid_part", "transcript.json has no segments — a meeting bundle "
                                            "without a transcript cannot be imported by this version")
    return segments


async def _plan_meeting(store: BundleMeetings, user_id: int, parsed: ParsedBundle) -> int:
    """Create the planned row, auto-join off, and return its id. When a live meeting of the
    importer already holds this meeting link, the imported one is created without the link
    rather than taking that meeting's place. Raises ``ImportFailed``."""
    meeting = parsed.meeting
    platform, title = meeting["platform"], _title(parsed)
    row = await store.create_planned_meeting(user_id, platform=platform,
                                             native_meeting_id=meeting.get("native_meeting_id"),
                                             title=title, auto_join=False)
    if isinstance(row, dict) and row.get("error") == "duplicate":
        row = await store.create_planned_meeting(user_id, platform=platform, native_meeting_id=None,
                                                 title=title, auto_join=False)
    if not isinstance(row, dict) or not row.get("id"):
        raise ImportFailed("the meeting row for the import could not be created")
    return int(row["id"])


async def _store_recording(recording_repo: RecordingRepo, storage: Storage, blob: MediaBlob, *,
                           user_id: int, meeting_id: int, session_uid: str,
                           written_keys: "list[str]") -> None:
    """Store one recording under the importer's own prefix as a master and append its record to the
    meeting. The key is noted in ``written_keys`` as soon as the object exists, so that a failure
    to append the record still removes the object."""
    recording_id = new_recording_numeric_id()
    key = master_key(user_id=user_id, recording_id=recording_id, session_uid=session_uid,
                     media_type=blob.type, media_format=blob.format)
    await storage.upload(key, blob.load(), content_type=blob.content_type)
    written_keys.append(key)
    record = _recording_record(blob, recording_id=recording_id, meeting_id=meeting_id,
                               user_id=user_id, session_uid=session_uid, key=key)
    await recording_repo.mutate_recordings(meeting_id, lambda recs: (list(recs) + [record], recording_id))


def _recording_record(blob: MediaBlob, *, recording_id: int, meeting_id: int, user_id: int,
                      session_uid: str, key: str) -> dict:
    """The recording as the meeting's row keeps it: completed, with one finished master."""
    now = iso(datetime.now(timezone.utc))
    media_file = {
        "id": recording_id,
        "type": blob.type,
        "format": blob.format,
        "storage_path": key,
        "storage_backend": os.environ.get("STORAGE_BACKEND", "minio"),
        "file_size_bytes": blob.length,
        "chunk_count": 0,
        "assembled_chunk_count": 0,
        "duration_seconds": blob.duration_seconds,
        "metadata": {},
        "created_at": now,
        "is_final": True,
        "finalized_at": now,
        "finalized_by": "meeting-bundle.import",
        # The bytes are kept exactly as exported (their hash is the bundle's), so the finalizer's
        # one-time WebM seek repair is recorded as already applied rather than rewriting them.
        **({"seekable_version": 1} if blob.format == "webm" else {}),
    }
    return {
        "id": recording_id,
        "meeting_id": meeting_id,
        "user_id": user_id,
        "session_uid": session_uid,
        "source": "import",
        "status": "completed",
        "created_at": now,
        "completed_at": now,
        "media_files": [media_file],
        "playback_url": {
            "audio": f"/recordings/{recording_id}/master?type=audio" if blob.type == "audio" else None,
            "video": f"/recordings/{recording_id}/master?type=video" if blob.type == "video" else None,
        },
    }


def _title(parsed: ParsedBundle) -> Optional[str]:
    return clean_text(parsed.meeting.get("title"), 512) or None


async def _annotate(store: BundleMeetings, user_id: int, meeting_id: int, parsed: ParsedBundle) -> None:
    """Write the title, the bundle's metadata with its provenance, and the notes. Raises
    ``BundleRefused("invalid_part")`` when the store refuses them."""
    notes = parsed.annotations.get("notes")
    annotated = await store.annotate_meeting(
        user_id, meeting_id, title=_title(parsed), metadata=annotations_for_import(parsed),
        notes=clean_text(notes, MAX_NOTES_CHARS) if notes else None)
    if annotated is None or annotated.get("error"):
        raise BundleRefused("invalid_part", (annotated or {}).get("detail")
                            or "annotations could not be stored on the new meeting")


async def _complete_transcript(store: BundleMeetings, user_id: int, meeting_id: int,
                               parsed: ParsedBundle, raw_segments: list, session_uid: str) -> dict:
    """Normalise the segments and complete the row from them, between the times ``_occurrence``
    gives. Raises ``BundleRefused("invalid_part")`` for segments the transcript import refuses
    and ``ImportFailed`` when the row could not be completed."""
    segments, reason = normalize_segments(raw_segments, session_uid)
    if reason:
        raise BundleRefused("invalid_part", f"transcript.json: {reason}")
    started, ended = _occurrence(parsed.meeting, parsed.manifest, segments)
    result = await store.complete_transcript_import(
        user_id, meeting_id, segments=segments, started_at=started, ended_at=ended,
        source=SOURCE, session_uid=session_uid)
    if not result or result.get("error"):
        raise ImportFailed(f"the transcript could not be completed on meeting {meeting_id}: {result}")
    return result


def _occurrence(meeting: dict, manifest: dict, segments: list) -> "tuple[datetime, datetime]":
    """When the imported meeting started and ended: its own times, else its export time and the
    length of its transcript."""
    start = parse_time(meeting.get("start_time")) or parse_time(meeting.get("end_time")) or parse_time(manifest["exported_at"])
    end = parse_time(meeting.get("end_time"))
    length = max((s["end"] for s in segments), default=0.0)
    if end is None or end < start:
        end = start + timedelta(seconds=length)
    return start, end


async def _undo(store: BundleMeetings, storage: Storage, user_id: int, meeting_id: int,
                written_keys: "list[str]") -> None:
    """Remove every object written and the still-planned row. Each removal is attempted even
    when another fails; the failure that brought us here is the one raised."""
    for key in written_keys:
        try:
            await storage.delete(key)
        except Exception:  # noqa: BLE001
            pass
    try:
        await store.delete_planned_meeting(user_id, meeting_id)
    except Exception:  # noqa: BLE001
        pass
