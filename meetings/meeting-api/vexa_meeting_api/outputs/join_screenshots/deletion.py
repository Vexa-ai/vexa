"""Erasing a meeting erases every attempt's screenshot of it. Nothing else ever removes one."""
from __future__ import annotations

from vexa_meeting_api.outputs.join_screenshots.keys import meeting_prefix
from vexa_meeting_api.outputs.recordings.ports import Storage


async def delete_meeting_screenshots(storage: Storage, *, meeting_id: int) -> list[str]:
    """Delete the meeting's screenshots and return their keys."""
    prefix = meeting_prefix(meeting_id)
    keys = [key for key in await storage.list(prefix) if key.startswith(prefix)]
    for key in keys:
        await storage.delete(key)
    return keys
