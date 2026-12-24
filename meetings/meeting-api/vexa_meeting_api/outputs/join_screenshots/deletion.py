"""Erasing a meeting erases every attempt's screenshot of it. Nothing else ever removes one."""
from __future__ import annotations

from vexa_meeting_api.outputs.join_screenshots.keys import meeting_prefix
from vexa_meeting_api.outputs.recordings.deletion import erase_prefix
from vexa_meeting_api.outputs.recordings.ports import Storage


async def delete_meeting_screenshots(storage: Storage, *, meeting_id: int) -> list[str]:
    """Delete the meeting's screenshots and return their keys."""
    return await erase_prefix(storage, meeting_prefix(meeting_id))
