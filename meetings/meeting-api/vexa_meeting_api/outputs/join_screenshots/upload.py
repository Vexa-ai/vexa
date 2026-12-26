"""Store the one picture of why a bot did not get in, before the bot's pod and its files are gone."""
from __future__ import annotations

import re
from typing import Optional

from vexa_meeting_api.outputs.join_screenshots.errors import (
    InvalidSessionUid,
    NotAPng,
    ScreenshotTooLarge,
    UnknownSession,
)
from vexa_meeting_api.outputs.join_screenshots.keys import screenshot_key
from vexa_meeting_api.outputs.recordings.ports import RecordingRepo, Storage

#: A full-page meeting screenshot is well under 1 MB; anything past this is not one.
JOIN_SCREENSHOT_MAX_BYTES = 2 * 1024 * 1024
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
#: The session uid becomes part of an object key, so it is held to plain segment characters before
#: any lookup is trusted.
SESSION_UID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def require_plain_session_uid(session_uid: str) -> None:
    """`InvalidSessionUid` unless it is safe in an object key. Checked before the credential."""
    if not SESSION_UID.match(session_uid or ""):
        raise InvalidSessionUid("session_uid is not a valid session id")


async def store_screenshot(repo: RecordingRepo, storage: Storage, *, session_uid: str, data: bytes,
                           token_meeting_id: Optional[int]) -> dict:
    """`{"status": "stored", "key", "bytes"}`. `token_meeting_id` is the meeting the bot's token is
    bound to, or None for the internal tier."""
    _require_png_within_limit(data)
    meeting_id = await _meeting_of(repo, session_uid, token_meeting_id)
    key = screenshot_key(meeting_id=meeting_id, session_uid=session_uid)
    await storage.upload(key, data, content_type="image/png")
    await _undo_if_meeting_erased(repo, storage, session_uid, key)
    return {"status": "stored", "key": key, "bytes": len(data)}


def _require_png_within_limit(data: bytes) -> None:
    """The bytes decide, not the declared type: the key says `.png` and a reader trusts it."""
    if len(data) > JOIN_SCREENSHOT_MAX_BYTES:
        raise ScreenshotTooLarge(f"screenshot larger than {JOIN_SCREENSHOT_MAX_BYTES} bytes")
    if not data.startswith(PNG_MAGIC):
        raise NotAPng("screenshot must be a PNG")


async def _meeting_of(repo: RecordingRepo, session_uid: str, token_meeting_id: Optional[int]) -> int:
    """The session's meeting. `UnknownSession` when there is none, or when the token is another meeting's."""
    session = await repo.find_session(session_uid)
    if session is None:
        raise UnknownSession(f"no MeetingSession for session_uid {session_uid}")
    meeting_id = int(session["meeting_id"])
    if token_meeting_id is not None and meeting_id != token_meeting_id:
        raise UnknownSession("MeetingToken meeting_id does not match the session's meeting")
    return meeting_id


async def _undo_if_meeting_erased(repo: RecordingRepo, storage: Storage, session_uid: str, key: str) -> None:
    """An erasure may start while this last upload is in flight: if the session is gone now, delete
    the object and raise `UnknownSession`."""
    if await repo.find_session(session_uid) is None:
        await storage.delete(key)
        raise UnknownSession("Meeting data was deleted")
