"""The `meeting.status` frame a person's open pages follow, published on `u:{user_id}:meetings`.

Best effort: a frame that cannot be published never fails the work that made it.
"""
from __future__ import annotations

import json

from vexa_meeting_api.machinery.infra.logs import log_event


def status_publisher(redis):
    """Announce one planned meeting's status, given its fields."""

    async def publish_status(*, user_id, meeting_id, native_id, status, when):
        frame = {"type": "meeting.status", "meeting_id": meeting_id,
                 "native": native_id, "status": status, "when": when}
        try:
            await redis.publish(f"u:{user_id}:meetings", json.dumps(frame))
        except Exception as e:  # noqa: BLE001
            log_event("planned_status_publish_failed", audience="system", level="warning",
                      span="meetings.status_frame", meeting_id=str(meeting_id), fields={"error": str(e)})

    return publish_status


def entry_publisher(redis):
    """Announce one row a calendar sync created, updated or cancelled: the sync's `publish`."""
    publish_status = status_publisher(redis)

    async def publish_entry(user_id, entry):
        await publish_status(user_id=user_id, meeting_id=entry["id"], native_id=entry.get("native"),
                             status=entry.get("status"), when=entry.get("when"))

    return publish_entry
