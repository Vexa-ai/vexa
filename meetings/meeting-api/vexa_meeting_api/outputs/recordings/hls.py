"""A screen recording as the bot writes it: a playlist and its parts, stored one file at a time."""
from __future__ import annotations

import re
from typing import Optional

from vexa_meeting_api.outputs.recordings.record import new_recording_numeric_id, now_iso
from vexa_meeting_api.outputs.recordings.errors import (
    MeetingErased, RecordingDeleted, RecordingNotStarted, SessionNotFound,
)
from vexa_meeting_api.outputs.recordings.ports import RecordingRepo, Storage


# ── screen recording: live HLS files, stored and served as the bot wrote them ────────────────────

#: The files a bot's recorder writes. Nothing else becomes part of an object key.
HLS_FILE = re.compile(r"init\.mp4|chunk-\d{5,8}\.m4s|playlist\.m3u8")

HLS_PLAYLIST = "playlist.m3u8"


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
        if live is None or live.get("deletion_pending") or live.get("silenced_at"):
            raise RecordingDeleted
        if name != HLS_PLAYLIST:
            return recs, None
        prior = next((m for m in live.get("media_files") or [] if m.get("type") == "hls"), {})
        started = prior.get("capture_started_at_ms")
        if started is None and type(capture_started_at_ms) in (int, float) and 1e12 < capture_started_at_ms < 1e14:
            started = capture_started_at_ms
        media = {
            "id": prior.get("id") or new_recording_numeric_id(), "type": "hls", "format": "m3u8",
            "storage_path": key, "is_final": bool(is_final or prior.get("is_final")),
            "created_at": prior.get("created_at") or now_iso(),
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
    except (RecordingDeleted, MeetingErased):
        # Deleted while this file was being stored: the object must not outlive the delete.
        await storage.delete(key)
        raise SessionNotFound("the recording was deleted")
    return {"recording_id": recording_id, "status": "stored"}
