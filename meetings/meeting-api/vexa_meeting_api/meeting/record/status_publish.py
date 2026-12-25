"""Tells a person's open lists that a meeting's status changed."""
from __future__ import annotations

from typing import Callable, Optional


async def publish_user_meeting_status(
    redis,
    *,
    user_id,
    meeting_id,
    native_id,
    status: str,
    when: Optional[str],
    log_event: Callable[..., dict],
    workspace_id: Optional[str] = None,
) -> None:
    """Best-effort publish of a FLAT ``meeting.status`` frame to the user-scoped channel
    ``u:{user_id}:meetings`` so the dashboard's list surface gets every status change over WS
    (the gateway forwards the redis payload verbatim). No-op if redis is down / args missing.

    A meeting BOUND TO A WORKSPACE is additionally published to ``w:{workspace_id}:meetings``. That
    is the second channel every member's socket is subscribed to at connect, and it is why a member
    watching their group's call sees the bot go joining → active in their own dashboard instead of a
    row frozen at whatever it said when the page loaded.

    The alternative — resolving the workspace's roster here and publishing once per member — was
    rejected: this service does not hold the roster (it lives in the agent's `policy/members.json`),
    it would add a membership read to a hot best-effort path, and a member added mid-meeting would
    receive nothing until the next publish. One channel per workspace has none of that: the socket
    subscribes from the member's OWN identity at connect, so the fan-out follows membership for free.
    The owner publish is unconditional and unchanged — an owner who is also a member gets the frame
    on both channels, and the dashboard keys the list by meeting id, so a duplicate is idempotent."""
    if redis is None or user_id is None or meeting_id is None:
        return
    import json as _json

    frame = {
        "type": "meeting.status",
        "meeting_id": meeting_id,
        "native": native_id,
        "status": status,
        "when": when,
    }
    channels = [f"u:{user_id}:meetings"]
    if workspace_id:
        channels.append(f"w:{workspace_id}:meetings")
    for channel in channels:
        try:
            await redis.publish(channel, _json.dumps(frame))
        except Exception as e:  # noqa: BLE001 — publish is best-effort
            log_event("user_meeting_status_publish_failed", audience="system", level="warning",
                      span="meetings.intent.publish", fields={"error": str(e), "channel": channel})
