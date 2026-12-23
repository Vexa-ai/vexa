"""A ``requested`` meeting with no session and no change for an hour has no bot.

A launch stores its session with its row, so nothing on its way has this shape. Such a row holds no
seat of its account. A stored sign-in it names stays taken: its workload may still run.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import and_, exists, func, true

from vexa_meeting_api.meeting.tables.models import Meeting, MeetingSession
from vexa_meeting_api.meeting.tables.statuses import REQUESTED_STALE_S


def stale_requested(*, aged: bool = True) -> Any:
    """The SQL condition on ``Meeting`` for such a row (``aged=False``: of any age). Never NULL, so it can
    be negated."""
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=REQUESTED_STALE_S)
    return and_(
        func.coalesce(Meeting.status, "") == "requested",
        func.coalesce(Meeting.updated_at, func.timezone("UTC", func.now())) < cutoff if aged else true(),
        ~exists().where(MeetingSession.meeting_id == Meeting.id),
    )
