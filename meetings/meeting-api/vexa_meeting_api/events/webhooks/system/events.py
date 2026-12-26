"""Which events an operator's target is told."""
from __future__ import annotations

from typing import Optional

TERMINAL_EVENTS = frozenset({"meeting.completed", "bot.failed"})

# The default target (VEXA_SYSTEM_WEBHOOK_URL) hears a meeting's end and nothing else.
DEFAULT_TARGET_EVENTS = TERMINAL_EVENTS
# A named target also hears the start, and every status the meeting moves to.
NAMED_TARGET_EVENTS = TERMINAL_EVENTS | {"meeting.started", "meeting.status_change"}

# The statuses a `meeting.status_change` may name; any other is not sent.
# `deleted`: the owner deleted the meeting, so a listening system takes it off its list.
STATUS_CHANGE_STATUSES = frozenset({
    "requested", "joining", "awaiting_admission", "active", "needs_help", "stopping",
    "completed", "failed", "deleted",
})
PRE_ACTIVE_STATUSES = frozenset({"requested", "joining", "awaiting_admission"})


def meeting_status(envelope: dict) -> Optional[str]:
    """The status at `data.meeting.status`, when the envelope has one."""
    data = envelope.get("data") if isinstance(envelope.get("data"), dict) else {}
    meeting = data.get("meeting") if isinstance(data.get("meeting"), dict) else {}
    status = meeting.get("status")
    return status if isinstance(status, str) else None
