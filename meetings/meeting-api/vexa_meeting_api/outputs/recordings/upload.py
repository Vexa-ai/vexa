"""One chunk of a recording: checked, stored, and folded into the meeting's row."""
from __future__ import annotations

from typing import Optional

from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.outputs.recordings.codec import validate_wav_chunk
from vexa_meeting_api.outputs.recordings.errors import MeetingErased, RecordingDeleted, SessionNotFound
from vexa_meeting_api.outputs.recordings.media import content_type_of
from vexa_meeting_api.outputs.recordings.ports import RecordingRepo, Storage
from vexa_meeting_api.outputs.recordings.record import apply_chunk_to_recording, session_recording_numeric_id
from vexa_meeting_api.outputs.recordings.storage_keys import chunk_storage_key


def _no_session(session_uid: str, is_final: bool) -> dict:
    """What a chunk gets when its session cannot take it — not known yet, or its meeting's
    recordings deleted: a non-final chunk is ``pending`` (the bot retries), a final one a 404."""
    if not is_final:
        return {"status": "pending"}
    raise SessionNotFound(f"no MeetingSession for session_uid {session_uid}")


async def upload_chunk(
    repo: RecordingRepo,
    storage: Storage,
    *,
    token_meeting_id: Optional[int],
    session_uid: str,
    data: bytes,
    media_type: str = "audio",
    media_format: str = "wav",
    chunk_seq: int = 0,
    is_final: bool = True,
    capture_started_at_ms: Optional[float] = None,
    parts: Optional[list] = None,
    gaps: Optional[list] = None,
    duration_seconds: Optional[float] = None,
    sample_rate: Optional[int] = None,
) -> dict:
    """Process ONE recording chunk upload. ``token_meeting_id`` is the verified MeetingToken's
    meeting_id (the route verifies the token before calling this).

    Returns ``{recording_id, media_file_id, storage_path, status, chunk_seq}``. When the session is
    not yet known and the chunk is non-final, returns ``{"status": "pending"}`` (the bot retries).
    A chunk whose meeting's recordings are deleted gets the same answer, whether the delete landed
    before the session lookup or while the chunk was being stored; in the second case the stored
    object is removed again.

    Raises ``InvalidRecordingChunk`` (422) for bytes the codec cannot parse — BEFORE the session
    lookup, because bad bytes are bad whatever the session state, and because on a 422 the bot gives up
    at once instead of retrying for two minutes, as it does for a 5xx. Rejecting here is the point of introduction:
    an unassemblable chunk never enters ``meeting.data`` and never poisons a later master read. The
    caller's bytes are never rewritten — an ffmpeg WAV with a ``LIST`` chunk is stored verbatim and
    parsed on assembly.
    """
    if (media_format or "").lower() == "wav":  # the codec's own dispatch rule, not an approximation
        validate_wav_chunk(data)

    session = await repo.find_session(session_uid)
    if session is None:
        return _no_session(session_uid, is_final)

    meeting_id = session["meeting_id"]
    if token_meeting_id is not None and meeting_id != token_meeting_id:
        # A MeetingToken was used and was minted for a different meeting — fail closed.
        # (token_meeting_id is None for internal-secret auth, which is already meeting-scoped by session.)
        raise SessionNotFound("MeetingToken meeting_id does not match the session's meeting")

    owner = await repo.owner_of(meeting_id)

    # Find / start the bot recording for this session.
    recordings = await repo.get_recordings(meeting_id)
    existing_rec = next(
        (r for r in recordings if r.get("session_uid") == session_uid and r.get("source") == "bot"),
        None,
    )
    recording_id = existing_rec["id"] if existing_rec else session_recording_numeric_id(session_uid)

    # Upload the chunk to object storage (idempotent by key; OUTSIDE the row lock).
    key = chunk_storage_key(
        user_id=owner or 0, recording_id=recording_id, session_uid=session_uid,
        media_type=media_type, media_format=media_format, chunk_seq=chunk_seq,
    )
    await storage.upload(key, data, content_type=content_type_of(media_format))

    # G3 — fold the chunk into the JSONB ATOMICALLY: the mutator reads the LIVE recordings under one
    # row lock and folds cumulatively, so a concurrent chunk/finalize can't clobber it (the old
    # get_recordings → apply → put_recordings were SEPARATE transactions → lost update). The mutator
    # re-resolves the recording for this session, so it reuses an id created concurrently.
    def _fold(recs):
        ex = next(
            (r for r in recs if r.get("session_uid") == session_uid and r.get("source") == "bot"), None
        )
        # A per-recording delete marks the entry (``deletion_pending``) before it erases the objects,
        # then removes it. A chunk that meets either state is not folded: the entry would come back
        # holding an object the delete has already listed past.
        # Nor is one that comes after somebody was silenced in the recording: it may have the voice.
        closed = existing_rec is not None if ex is None else ex.get("deletion_pending") or ex.get("silenced_at")
        if closed:
            raise RecordingDeleted
        rid = ex["id"] if ex else recording_id
        payload, transitioned_ = apply_chunk_to_recording(
            ex,
            recording_id=rid, meeting_id=meeting_id, user_id=owner or 0,
            session_uid=session_uid, media_type=media_type, media_format=media_format,
            storage_path=key, file_size=len(data), chunk_seq=chunk_seq, is_final=is_final,
            duration_seconds=duration_seconds, sample_rate=sample_rate,
            capture_started_at_ms=capture_started_at_ms, parts=parts, gaps=gaps,
        )
        others = [r for r in recs if r.get("id") != rid]
        return others + [payload], (payload, transitioned_)

    try:
        rec_payload, transitioned = await repo.mutate_recordings(meeting_id, _fold, by_bot=True)
    except RecordingDeleted:
        await storage.delete(key)
        return _no_session(session_uid, is_final)
    except MeetingErased:
        # The meeting's recordings were deleted after the session lookup above, while this chunk was
        # being stored. The fold was refused under the row lock; the object must not outlive the
        # delete either (the delete listed the recording's objects before this one existed).
        await storage.delete(key)
        return _no_session(session_uid, is_final)
    recording_id = rec_payload["id"]

    media_file = next((mf for mf in rec_payload["media_files"] if mf["type"] == media_type), {})
    if transitioned:
        log_event(
            "recording_completed", audience="user", span="recordings.upload",
            user_id=owner, meeting_id=str(meeting_id),
            fields={"recording_id": recording_id, "media_type": media_type},
        )
    return {
        "recording_id": recording_id,
        "media_file_id": media_file.get("id"),
        "storage_path": key,
        "status": rec_payload["status"],
        "chunk_seq": chunk_seq,
    }
