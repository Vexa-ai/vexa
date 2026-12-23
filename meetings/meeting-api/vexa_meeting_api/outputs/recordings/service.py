"""The recordings flow — chunk upload + finalize → master in ``meeting.data`` JSONB.

Port of the parent ``recordings.internal_upload_recording`` + ``recording_finalizer`` CORE:

  * ``upload_chunk(...)`` — verify the MeetingToken, resolve the bot's ``MeetingSession`` by
    ``session_uid``, upload the chunk to object storage, fold it into the recording's JSONB payload
    (``jsonb.apply_chunk_to_recording``) under a read-modify-write on ``meeting.data['recordings']``,
    and return the upload receipt.
  * ``finalize_master(...)`` — concatenate a recording media-file's chunks into a master via the
    golden-locked ``build_recording_master`` codec, upload the master, and stamp the JSONB media-file
    (``storage_path`` → master key, ``finalized_by``, ``is_final``, ``playback_url``).

The codec itself (``meeting_api.build_recording_master``, recording.v1) is already ported +
golden-locked — this module only orchestrates the IO + the JSONB bookkeeping around it.
"""
from __future__ import annotations

import asyncio
import re
from datetime import datetime, timezone
from vexa_meeting_api.outputs.recordings.media_metadata import join_webm_parts, seekable_webm
from typing import Optional

from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.outputs.recordings.codec import InvalidRecordingChunk, build_recording_master, validate_wav_chunk
from vexa_meeting_api.outputs.recordings.jsonb import (
    RECORDING_MEDIA_TYPES,
    SIGNAL_TAPE_PARTS,
    SIGNAL_TAPE_PART_FORMATS,
    apply_chunk_to_recording,
    chunk_storage_key,
    mark_gaps,
    master_storage_key,
    new_recording_numeric_id,
    session_recording_numeric_id,
    signal_tape_key,
)
from vexa_meeting_api.outputs.recordings.errors import MeetingErased
from vexa_meeting_api.outputs.recordings.ports import RecordingRepo, Storage

# Media content types (parent ``recording_codec._media_content_type``, reduced to the core set).
_CONTENT_TYPES = {"webm": "video/webm", "wav": "audio/wav", "jsonl": "application/x-ndjson",
                  "txt": "text/plain; charset=utf-8"}

# The ``media_type`` that means "a captured-signal tape, not playable media" (O-TEL-1).
SIGNAL_MEDIA_TYPE = "signal"
SIGNAL_MEDIA_FORMAT = "jsonl"


def _content_type(media_format: str) -> str:
    return _CONTENT_TYPES.get(media_format, "application/octet-stream")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class SessionNotFound(Exception):
    """The upload's ``session_uid`` matches no MeetingSession AND it is the final chunk → 404."""


class _RecordingDeleted(Exception):
    """The chunk's recording is being deleted, or was deleted after the chunk looked it up."""


class InvalidSignalTape(Exception):
    """A tape upload named a part or format we do not accept → 422 (never a silent store)."""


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
    after its three attempts instead of retrying for two minutes, as it does for a 5xx. Rejecting here is the point of introduction:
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
    await storage.upload(key, data, content_type=_content_type(media_format))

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
        if (ex is not None and ex.get("deletion_pending")) or (ex is None and existing_rec is not None):
            raise _RecordingDeleted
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
    except _RecordingDeleted:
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


async def upload_signal_tape(
    repo: RecordingRepo,
    storage: Storage,
    *,
    token_meeting_id: Optional[int],
    session_uid: str,
    data: bytes,
    part: str,
    media_format: str = SIGNAL_MEDIA_FORMAT,
) -> dict:
    """Store ONE captured-signal tape part for a bot session (O-TEL-1 fixture collection).

    Deliberately NOT ``upload_chunk`` with a third media_type. Three properties differ, and each of
    them is the reason:

      * **No JSONB fold.** A tape is an internal fixture, not the user's recording. Folding it into
        ``meeting.data['recordings']`` would surface a phantom recording in ``GET /recordings`` for
        every meeting the user never asked to record.
      * **No master, no chunk sequence.** The bot uploads a whole flushed file once at teardown;
        there is nothing to assemble and nothing to finalize-on-read.
      * **Its own keyspace** (``signal/…``), so the budget janitor can list every tape in the
        deployment without paging through the recordings prefix.

    Returns ``{"status": "stored", "storage_path", "bytes"}``. Raises ``SessionNotFound`` (404) when
    the session is unknown — unlike a chunk there is no "pending" case, because a tape is only ever
    uploaded at teardown, long after the session row exists — and ``InvalidSignalTape`` (422) for an
    unknown part/format, since the part name lands in an object key.
    """
    if part not in SIGNAL_TAPE_PARTS:
        raise InvalidSignalTape(
            f"unknown signal tape part {part!r}; known: {list(SIGNAL_TAPE_PARTS)}"
        )
    # Most parts are JSONL; the bot log is plain text. The expected format is a property of the
    # PART, not of the caller, so an uploader cannot choose an extension — the key would otherwise
    # be caller-shaped, and a curator downloading `botlog.jsonl` would get a text file their tools
    # try to parse a line at a time as JSON.
    expected = SIGNAL_TAPE_PART_FORMATS.get(part, SIGNAL_MEDIA_FORMAT)
    if media_format != expected:
        raise InvalidSignalTape(
            f"signal tape part {part!r} is {expected}, got {media_format!r}"
        )

    session = await repo.find_session(session_uid)
    if session is None:
        raise SessionNotFound(f"no MeetingSession for session_uid {session_uid}")
    meeting_id = session["meeting_id"]
    if token_meeting_id is not None and meeting_id != token_meeting_id:
        # Same fail-closed rule as a chunk upload: a MeetingToken minted for another meeting must
        # not be able to write into this one's prefix.
        raise SessionNotFound("MeetingToken meeting_id does not match the session's meeting")

    owner = await repo.owner_of(meeting_id)
    key = signal_tape_key(user_id=owner or 0, meeting_id=meeting_id, session_uid=session_uid,
                          part=part, media_format=media_format)
    await storage.upload(key, data, content_type=_content_type(media_format))
    # A deletion may have started while this last teardown upload was in flight.
    if await repo.find_session(session_uid) is None:
        await storage.delete(key)
        raise SessionNotFound("Meeting data was deleted")
    log_event(
        "signal_tape_stored", audience="operator", span="recordings.signal",
        user_id=owner, meeting_id=str(meeting_id),
        fields={"session_uid": session_uid, "part": part, "bytes": len(data),
                "storage_path": key},
    )
    return {"status": "stored", "storage_path": key, "bytes": len(data),
            "meeting_id": meeting_id, "part": part}


_FINALIZED_BY = "recording_finalizer.master"


def _stamp_is_current(rec: dict, mf: dict, *, master_key: str, assembled_count: int,
                      media_type: str) -> bool:
    """True when ``finalize_master``'s stamp would write nothing new: the media file already points
    at ``master_key``, is final, was assembled from ``assembled_count`` chunks, carries a finalize
    stamp, and the recording already advertises a playback URL for this media type."""
    return (
        mf.get("storage_path") == master_key
        and mf.get("is_final") is True
        and mf.get("assembled_chunk_count") == assembled_count
        and mf.get("finalized_by") == _FINALIZED_BY
        and bool(mf.get("finalized_at"))
        and bool((rec.get("playback_url") or {}).get(media_type))
    )


def master_is_current(mf: dict) -> bool:
    """True when the media file's OWN counters say its master already holds every folded chunk, so a
    byte read can serve ``storage_path`` without calling ``finalize_master`` (no chunk listing, no
    row lock, no write).

    The freshness signal is a COUNT, never existence (#768): ``chunk_count`` is bumped by every
    chunk fold under the row lock, and the fold rewrites the media file without
    ``assembled_chunk_count`` (``jsonb.apply_chunk_to_recording``). So any chunk that lands after the
    master was assembled makes this False until a finalize reassembles it. Both counts must be
    present integers; a WebM master must also already be the seekable remux."""
    storage_path = mf.get("storage_path")
    media_format = mf.get("format", "wav")
    assembled = mf.get("assembled_chunk_count")
    folded = mf.get("chunk_count")
    return (
        isinstance(storage_path, str)
        and storage_path == master_storage_key(storage_path, media_format)
        and mf.get("is_final") is True
        and mf.get("finalized_by") == _FINALIZED_BY
        and type(assembled) is int and type(folded) is int and assembled == folded
        and (media_format != "webm" or mf.get("seekable_version") == 1)
    )


def _split_parts(keys: list, mf: dict) -> list:
    """``[(chunk keys, offset_seconds)]`` per separately started container, for a recording whose
    recorder was restarted; ``[]`` for one that ran in one piece, whose chunks simply concatenate."""
    parts = mf.get("parts") or []
    if not parts:
        return []
    origin = mf.get("capture_started_at_ms") or parts[0]["started_at_ms"]
    bounds = [0] + [p["chunk_seq"] for p in parts[1:]] + [float("inf")]
    out = []
    for i, part in enumerate(parts):
        own = [k for k in keys if bounds[i] <= int(k.rsplit("/", 1)[-1].split(".", 1)[0]) < bounds[i + 1]]
        if own:
            out.append((own, max(0.0, (part["started_at_ms"] - origin) / 1000)))
    return out


async def finalize_master(
    repo: RecordingRepo,
    storage: Storage,
    *,
    meeting_id: int,
    recording_id: int,
    media_type: str = "audio",
) -> Optional[str]:
    """Build + upload the master for a recording media-file and stamp the JSONB. Returns the master
    storage key, or ``None`` when there is nothing to finalize.

    RE-ASSEMBLABLE, not write-once (#768). Existence is the WRONG freshness signal: a read while the
    meeting is still recording must not permanently freeze the master. The master is (re)built when
    it is absent OR when the number of chunk objects under the recording's prefix differs from the
    count the current master already represents (``assembled_chunk_count``). So a mid-recording read
    assembles a partial, and every later read that finds new chunks rebuilds — which also repairs a
    master frozen by a pre-fix stack on its next read. The freeze is impossible to reintroduce
    silently: the assembled-chunk-count is recorded and compared, and a rebuild-on-growth is logged.

    WRITES ONLY WHAT CHANGED. When no master bytes were written and the media file already carries
    the stamp this call would write (``_stamp_is_current``), nothing is written: no row lock taken
    for a write, no ``meeting.data`` rewrite, no fresh ``finalized_at``. A player's every HTTP Range
    request comes through here, so a read of a finished recording costs no row lock.
    """
    if media_type not in RECORDING_MEDIA_TYPES:
        return None  # an HLS recording is served as it was uploaded; it has no master
    recordings = await repo.get_recordings(meeting_id)
    rec = next((r for r in recordings if r.get("id") == recording_id), None)
    if rec is None:
        return None
    mf = next((m for m in rec.get("media_files", []) if m.get("type") == media_type), None)
    if mf is None:
        return None

    media_format = mf.get("format", "wav")
    master_key = master_storage_key(mf["storage_path"], media_format)

    # Gather the chunk objects under the recording's prefix (excluding any prior master).
    prefix = mf["storage_path"].rsplit("/", 1)[0]
    keys = sorted(
        k for k in await storage.list(prefix) if not k.rsplit("/", 1)[-1].startswith("master.")
    )
    listed_count = len(keys)
    assembled_count = mf.get("assembled_chunk_count")

    # Loud guard (#769): the number of chunks we're about to assemble vs what the JSONB fold counted.
    # A mismatch means chunks were dropped from the listing (truncation) or the fold — surface it.
    jsonb_count = mf.get("chunk_count")
    if jsonb_count is not None and listed_count != jsonb_count:
        log_event(
            "recording_chunk_count_mismatch", audience="operator", span="recordings.finalize",
            meeting_id=str(meeting_id),
            fields={"recording_id": recording_id, "media_type": media_type,
                    "listed_count": listed_count, "jsonb_chunk_count": jsonb_count},
        )

    master_exists = await storage.exists(master_key)
    # Rebuild only when there ARE chunks to assemble (listed_count > 0) and either no master exists yet
    # or the chunk count changed since the master was last assembled. With zero chunk objects we never
    # rebuild — an existing master is served as-is rather than assembled from nothing.
    rebuild = listed_count > 0 and ((not master_exists) or assembled_count != listed_count)
    normalized = False
    duration = None
    master_written = False
    unreadable: Optional[list] = None       # set when this read put the parts together
    repair_metadata = media_format == "webm" and mf.get("seekable_version") != 1
    if rebuild or (master_exists and repair_metadata):
        if master_exists and assembled_count is not None and listed_count > assembled_count:
            # A prior (partial) master is being superseded by chunks that arrived after it — the exact
            # #768 unfreeze. Log it so a re-freeze regression is noisy rather than silent.
            log_event(
                "recording_master_reassembled", audience="operator", span="recordings.finalize",
                meeting_id=str(meeting_id),
                fields={"recording_id": recording_id, "media_type": media_type,
                        "prior_assembled_count": assembled_count, "new_count": listed_count},
            )
        if rebuild:
            split = _split_parts(keys, mf) if media_format == "webm" else []
            if split:
                # Every restart of the recorder began a new container whose clock starts at zero, so
                # the parts are joined on the recording's own timeline instead of concatenated.
                sources = [
                    (build_recording_master([await storage.get(k) for k in own], media_format), offset)
                    for own, offset in split
                ]
                master_bytes, duration, unreadable = await asyncio.to_thread(join_webm_parts, sources)
                normalized = True
            else:
                chunks = [await storage.get(k) for k in keys]
                master_bytes = build_recording_master(chunks, media_format)
        else:
            master_bytes = await storage.get(master_key)
        if not normalized and media_format == "webm" and master_bytes.startswith(b"\x1a\x45\xdf\xa3"):
            master_bytes, duration = await asyncio.to_thread(seekable_webm, master_bytes)
            normalized = True
        await storage.upload(master_key, master_bytes, content_type=_content_type(media_format))
        master_written = True

    if not master_written and _stamp_is_current(
        rec, mf, master_key=master_key, assembled_count=listed_count, media_type=media_type,
    ):
        # Nothing new to record: the media file already names this master, as final, assembled from
        # exactly the chunks listed now. A read stays a read.
        return master_key

    # G3 — stamp the media-file finalized ATOMICALLY (read→modify→write under one row lock), so a late
    # concurrent chunk upload can't clobber the finalized master pointer (the master bytes are already
    # uploaded above, idempotently by key). The mutator re-reads the LIVE recording.
    def _stamp(recs):
        r = next((x for x in recs if x.get("id") == recording_id), None)
        if r is None:
            return recs, None
        m = next((x for x in r.get("media_files", []) if x.get("type") == media_type), None)
        if m is None:
            return recs, None
        if normalized:
            m["seekable_version"] = 1
            m["duration_seconds"] = duration
            m["file_size_bytes"] = len(master_bytes)
        if unreadable is not None:
            # Every part was read again, so what an earlier read could not is told anew.
            known = [g for g in r.get("gaps") or [] if g.get("reason") != "part_unreadable"]
            r.pop("gaps", None)
            r.pop("incomplete", None)
            mark_gaps(r, sorted(known + unreadable, key=lambda g: g["start_ms"]))
        m["storage_path"] = master_key
        m["is_final"] = True
        m["assembled_chunk_count"] = listed_count
        m["finalized_at"] = _now_iso()
        m["finalized_by"] = _FINALIZED_BY
        existing_pb = r.get("playback_url") or {}
        r["playback_url"] = {
            "audio": existing_pb.get("audio")
            or (f"/recordings/{recording_id}/master?type=audio" if media_type == "audio" else None),
            "video": existing_pb.get("video")
            or (f"/recordings/{recording_id}/master?type=video" if media_type == "video" else None),
        }
        others = [x for x in recs if x.get("id") != recording_id]
        return others + [r], master_key

    try:
        return await repo.mutate_recordings(meeting_id, _stamp)
    except MeetingErased:
        # The meeting's recordings were deleted while this master was being built: nothing is
        # stamped, and a master this call wrote does not outlive the delete.
        if master_written:
            await storage.delete(master_key)
        return None


# ── screen recording: live HLS files, stored and served as the bot wrote them ────────────────────

#: The files a bot's recorder writes. Nothing else becomes part of an object key.
HLS_FILE = re.compile(r"init\.mp4|chunk-\d{5,8}\.m4s|playlist\.m3u8")
HLS_PLAYLIST = "playlist.m3u8"


class RecordingNotStarted(Exception):
    """The session has no recording yet: its first audio chunk creates it. The bot retries."""


def hls_content_type(name: str) -> str:
    return "application/vnd.apple.mpegurl" if name.endswith(".m3u8") else "video/mp4"


async def upload_hls_file(
    repo: RecordingRepo,
    storage: Storage,
    *,
    token_meeting_id: Optional[int],
    session_uid: str,
    name: str,
    data: bytes,
    is_final: bool = False,
    capture_started_at_ms: Optional[float] = None,
) -> dict:
    """Store one HLS file of a session's screen recording beside its audio, under
    ``recordings/{user}/{recording}/{session}/hls/{name}``, so deleting the recording deletes it too.

    The playlist's relative names must resolve, so files are stored under their own names. The first
    playlist registers an ``hls`` media file and ``playback_url.hls``. The recording itself is made and
    completed by its audio, as without video: an upload that finds none raises ``RecordingNotStarted``.
    """
    if not HLS_FILE.fullmatch(name):
        raise ValueError("not a file of an HLS recording")
    session = await repo.find_session(session_uid)
    if session is None:
        raise SessionNotFound(f"no MeetingSession for session_uid {session_uid}")
    meeting_id = session["meeting_id"]
    if token_meeting_id is not None and meeting_id != token_meeting_id:
        raise SessionNotFound("MeetingToken meeting_id does not match the session's meeting")
    owner = await repo.owner_of(meeting_id)
    rec = next((r for r in await repo.get_recordings(meeting_id)
                if r.get("session_uid") == session_uid and r.get("source") == "bot"), None)
    if rec is None:
        raise RecordingNotStarted("the session has no recording yet")
    recording_id = rec["id"]
    key = f"recordings/{owner or 0}/{recording_id}/{session_uid}/hls/{name}"
    await storage.upload(key, data, content_type=hls_content_type(name))

    def _fold(recs):
        live = next((r for r in recs if r.get("id") == recording_id), None)
        if live is None or live.get("deletion_pending"):
            raise _RecordingDeleted
        if name != HLS_PLAYLIST:
            return recs, None
        prior = next((m for m in live.get("media_files") or [] if m.get("type") == "hls"), {})
        started = prior.get("capture_started_at_ms")
        if started is None and type(capture_started_at_ms) in (int, float) and 1e12 < capture_started_at_ms < 1e14:
            started = capture_started_at_ms
        media = {
            "id": prior.get("id") or new_recording_numeric_id(), "type": "hls", "format": "m3u8",
            "storage_path": key, "is_final": bool(is_final or prior.get("is_final")),
            "created_at": prior.get("created_at") or _now_iso(),
            **({"capture_started_at_ms": started} if started is not None else {}),
        }
        payload = {
            **live,
            "media_files": [m for m in live.get("media_files") or [] if m.get("type") != "hls"] + [media],
            "playback_url": {**(live.get("playback_url") or {}),
                             "hls": f"/recordings/{recording_id}/hls/{HLS_PLAYLIST}"},
        }
        return [payload if r.get("id") == recording_id else r for r in recs], None

    try:
        await repo.mutate_recordings(meeting_id, _fold, by_bot=True)
    except (_RecordingDeleted, MeetingErased):
        # Deleted while this file was being stored: the object must not outlive the delete.
        await storage.delete(key)
        raise SessionNotFound("the recording was deleted")
    return {"recording_id": recording_id, "status": "stored"}
