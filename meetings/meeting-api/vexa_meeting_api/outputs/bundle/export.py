"""Export one meeting its owner holds as a meeting-bundle.v1 archive.

An export reads the whole meeting, so only its owner may make one. Someone who sees the meeting
through a share or a workspace is refused; a meeting the caller cannot see at all is answered
exactly like one that does not exist.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from vexa_meeting_api.meeting.tables.statuses import BOT_RUNNING_STATUSES
from vexa_meeting_api.outputs.bundle.archive import MediaBlob, write_bundle
from vexa_meeting_api.outputs.bundle.deployment import deployment_id
from vexa_meeting_api.outputs.bundle.errors import (
    MasterUnreadable, MediaNotCarried, MeetingNotFound, MeetingStillLive, NoPlayableMaster,
    NotTheOwner,
)
from vexa_meeting_api.outputs.bundle.meeting_part import annotations_part, meeting_part, title_of
from vexa_meeting_api.outputs.bundle.ports import BundleMeetings, Finalize
from vexa_meeting_api.outputs.bundle.transcript_part import iso, parse_time, transcript_segments
from vexa_meeting_api.outputs.recordings.ports import RecordingRepo, Storage

FILENAME_SUFFIX = ".meeting-bundle.zip"

#: What the contract's media part may be.
MEDIA_TYPES = ("audio", "video")
MEDIA_FORMATS = ("webm", "wav", "mkv", "mp4")


async def export_meeting(
    store: BundleMeetings, recording_repo: RecordingRepo, storage: Storage, *,
    user_id: int, meeting_id: int, secret: Optional[str], include_media: bool = True,
    member_workspaces: "Optional[set]" = None,
    parts: "Optional[tuple]" = None,
    finalize: Finalize, now: Optional[datetime] = None, bundle_id: Optional[str] = None,
) -> "tuple[bytes, str]":
    """``(archive bytes, suggested filename)`` for one meeting the caller owns. Raises an
    ``ExportError``.

    ``parts`` is ``(workspace [(path, bytes)], notes_page bytes | None)`` from a parts archive:
    the meeting's workspace files and its page, which the person's client hands over. They are
    placed in the bundle as given; this service keeps neither."""
    row = await _owned_ended_meeting(store, user_id, meeting_id, member_workspaces)
    doc = await store.get_transcript_by_id(user_id, meeting_id)
    if doc is None:
        raise MeetingNotFound()

    segments = transcript_segments(doc.get("segments") or [], parse_time(row.get("start_time")))
    media = await _masters(recording_repo, storage, meeting_id, finalize) if include_media else []

    archive = write_bundle(
        meeting=meeting_part(row, segments, media),
        transcript={"segments": segments},
        annotations=annotations_part(row),
        media=media,
        bundle_id=bundle_id or str(uuid.uuid4()),
        exported_at=iso(now or datetime.now(timezone.utc)),
        deployment_id=deployment_id(secret),
        source_meeting_id=meeting_id,
        workspace=(parts[0] if parts else ()),
        notes_page=(parts[1] if parts else None),
    )
    return archive, _filename(title_of(row), meeting_id)


async def _owned_ended_meeting(store: BundleMeetings, user_id: int, meeting_id: int,
                               member_workspaces: "Optional[set]") -> dict:
    """The meeting row, through the same access the meeting list applies. Raises
    ``MeetingNotFound``, ``NotTheOwner`` for a shared or workspace view, and ``MeetingStillLive``
    while a bot is in the meeting."""
    rows = await store.list_meetings(user_id, meeting_id=meeting_id,
                                     member_workspaces=set(member_workspaces or ()))
    row = next((r for r in rows if r.get("id") == meeting_id), None)
    if row is None:
        raise MeetingNotFound()
    if row.get("shared") is not False:
        raise NotTheOwner("Only the meeting's owner can export it: a shared or workspace view "
                          "is not the whole meeting")
    if row.get("status") in BOT_RUNNING_STATUSES:
        raise MeetingStillLive(f"Meeting {meeting_id} is {row.get('status')} — export it after it ends")
    return row


async def _masters(recording_repo: RecordingRepo, storage: Storage, meeting_id: int,
                   finalize: Finalize) -> "list[MediaBlob]":
    """Every media file of every recording, oldest recording first, as
    ``media/recording-{n}-{type}.{format}``. Each master is finalized, then read. Raises
    ``MediaNotCarried``, ``NoPlayableMaster`` and ``MasterUnreadable``: a bundle is never
    written with a recording missing. A screen recording's playlist is left out only when the same
    recording has the picture as one file."""
    media: list = []
    recordings = await recording_repo.get_recordings(meeting_id)
    for rec in sorted(recordings, key=lambda r: str(r.get("created_at") or "")):
        files = sorted(rec.get("media_files") or [], key=lambda m: str(m.get("type")))
        in_one_file = any(mf.get("type") == "video" for mf in files)
        for mf in files:
            mtype, fmt = mf.get("type"), mf.get("format")
            if mtype == "hls" and in_one_file:
                continue
            if mtype not in MEDIA_TYPES or fmt not in MEDIA_FORMATS:
                raise MediaNotCarried(f"recording {rec.get('id')} holds a {mtype}/{fmt} media file a bundle "
                                      "cannot carry. Export with media=false and download the recording by itself")
            key = await finalize(recording_repo, storage, meeting_id=meeting_id,
                                 recording_id=rec["id"], media_type=mtype)
            if not key:
                raise NoPlayableMaster(f"recording {rec.get('id')} {mtype} has no playable master to export")
            try:
                blob = await storage.get(key)
            except Exception as e:  # noqa: BLE001 — named, then refused: never a bundle missing a part
                raise MasterUnreadable(f"recording {rec.get('id')} {mtype} could not be read from storage: "
                                       f"{type(e).__name__}")
            media.append(MediaBlob(path=f"media/recording-{len(media) + 1}-{mtype}.{fmt}", type=mtype, format=fmt,
                                   duration_seconds=mf.get("duration_seconds"), data=blob))
    return media


def _filename(title: Optional[str], meeting_id: int) -> str:
    """The title as a lowercase ASCII slug of at most 60 characters, or ``meeting-{id}`` when the
    title has no ASCII letter or digit, with ``FILENAME_SUFFIX``. ASCII only: the name goes into
    a response header."""
    slug = "".join(c if c.isascii() and c.isalnum() else "-" for c in (title or "").lower()).strip("-")[:60]
    return f"{slug or f'meeting-{meeting_id}'}{FILENAME_SUFFIX}"
