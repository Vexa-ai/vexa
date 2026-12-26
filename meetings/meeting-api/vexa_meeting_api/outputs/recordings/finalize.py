"""One playable file out of a recording's chunks, made again only when chunks came in since."""
from __future__ import annotations

import asyncio
from typing import Optional

from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.outputs.recordings.record import CLOSED_WITHOUT_FINAL, close_unfinished, mark_gaps, now_iso
from vexa_meeting_api.outputs.recordings.codec import build_recording_master
from vexa_meeting_api.outputs.recordings.errors import MeetingErased
from vexa_meeting_api.outputs.recordings.media import RECORDING_MEDIA_TYPES, content_type_of
from vexa_meeting_api.outputs.recordings.media_metadata import WEBM_MAGIC, join_webm_parts, seekable_webm
from vexa_meeting_api.outputs.recordings.ports import RecordingRepo, Storage
from vexa_meeting_api.outputs.recordings.storage_keys import master_storage_key

FINALIZED_BY = "recording_finalizer.master"


class _RecordingDeleted(Exception):
    """The recording was deleted, or its delete began, while its master was being built."""


def _stamp_is_current(rec: dict, mf: dict, *, master_key: str, assembled_count: int,
                      media_type: str) -> bool:
    """True when ``finalize_master``'s stamp would write nothing new: the media file already points
    at ``master_key``, is final, was assembled from ``assembled_count`` chunks, carries a finalize
    stamp, and the recording already advertises a playback URL for this media type."""
    return (
        mf.get("storage_path") == master_key
        and mf.get("is_final") is True
        and mf.get("assembled_chunk_count") == assembled_count
        and mf.get("finalized_by") == FINALIZED_BY
        and bool(mf.get("finalized_at"))
        and bool((rec.get("playback_url") or {}).get(media_type))
    )


def master_is_current(mf: dict) -> bool:
    """True when the media file's OWN counters say its master already holds every folded chunk, so a
    byte read can serve ``storage_path`` without calling ``finalize_master`` (no chunk listing, no
    row lock, no write).

    The freshness signal is a COUNT, never existence (#768): ``chunk_count`` is bumped by every
    chunk fold under the row lock, and the fold rewrites the media file without
    ``assembled_chunk_count`` (``record.apply_chunk_to_recording``). So any chunk that lands after the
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
        and mf.get("finalized_by") == FINALIZED_BY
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
    if rec is None or rec.get("deletion_pending"):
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
        if not normalized and media_format == "webm" and master_bytes.startswith(WEBM_MAGIC):
            master_bytes, duration = await asyncio.to_thread(seekable_webm, master_bytes)
            normalized = True
        await storage.upload(master_key, master_bytes, content_type=content_type_of(media_format))
        master_written = True

    # A recording still in progress after its meeting ended lost its final chunk with its bot.
    close = rec.get("status") == "in_progress" and await repo.meeting_ended(meeting_id)

    if not master_written and not close and _stamp_is_current(
        rec, mf, master_key=master_key, assembled_count=listed_count, media_type=media_type,
    ):
        # Nothing new to record: the media file already names this master, as final, assembled from
        # exactly the chunks listed now. A read stays a read.
        return master_key

    closed: list = []      # the owner, when this stamp closed a recording its bot never finished

    # G3 — stamp the media-file finalized ATOMICALLY (read→modify→write under one row lock), so a late
    # concurrent chunk upload can't clobber the finalized master pointer (the master bytes are already
    # uploaded above, idempotently by key). The mutator re-reads the LIVE recording.
    def _stamp(recs):
        r = next((x for x in recs if x.get("id") == recording_id), None)
        if r is None or r.get("deletion_pending"):
            raise _RecordingDeleted()
        m = next((x for x in r.get("media_files", []) if x.get("type") == media_type), None)
        if m is None or m["storage_path"].rsplit("/", 1)[0] != prefix:
            # The recording was put somewhere else meanwhile: its silenced file took its place. What this call
            # read has the voice.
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
            if r.get(CLOSED_WITHOUT_FINAL):
                r["incomplete"] = True
        if close and close_unfinished(r):
            closed.append(r.get("user_id"))
        m["storage_path"] = master_key
        m["is_final"] = True
        m["assembled_chunk_count"] = listed_count
        m["finalized_at"] = now_iso()
        m["finalized_by"] = FINALIZED_BY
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
        stamped = await repo.mutate_recordings(meeting_id, _stamp)
    except (MeetingErased, _RecordingDeleted):
        # The meeting's recordings, or this recording, were deleted while this master was being built:
        # nothing is stamped, and a master this call wrote does not outlive the delete.
        if master_written:
            await storage.delete(master_key)
        return None
    if stamped is None and master_written:
        # The recording was put somewhere else meanwhile (its silenced file took its place): what this call wrote
        # has the voice, and does not stay.
        await storage.delete(master_key)
    if closed:
        log_event("recording_completed", audience="user", span="recordings.finalize",
                  user_id=closed[0], meeting_id=str(meeting_id),
                  fields={"recording_id": recording_id, "media_type": media_type, "incomplete": True})
    return stamped
