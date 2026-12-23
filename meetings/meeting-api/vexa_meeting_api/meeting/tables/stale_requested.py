"""A ``requested`` meeting with no session and no change for an hour has no bot.

A launch stores its session with its row, so nothing on its way has this shape. Such a row holds no
seat of its account. A stored sign-in it names stays taken: its workload may still run.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import and_, case, event, exists, func, inspect, true

from vexa_meeting_api.meeting.tables.models import Meeting, MeetingSession


REQUESTED_STALE_S = 3600.0


def stale_requested(*, aged: bool = True) -> Any:
    """The SQL condition on ``Meeting`` for such a row (``aged=False``: of any age). Never NULL, so it can
    be negated."""
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=REQUESTED_STALE_S)
    return and_(
        func.coalesce(Meeting.status, "") == "requested",
        func.coalesce(Meeting.updated_at, func.timezone("UTC", func.now())) < cutoff if aged else true(),
        ~exists().where(MeetingSession.meeting_id == Meeting.id),
    )


@event.listens_for(Meeting, "before_update")
def _keep_the_age_of_a_start(mapper, connection, m) -> None:
    """The row's age is judged by ``updated_at``, the time of its start. A write that leaves it
    ``requested`` (a title, a calendar's event, a sweep's mark) does not renew that time."""
    columns = inspect(m).attrs
    if m.status != "requested" or columns.status.history.has_changes() or columns.updated_at.history.added:
        return
    m.updated_at = case(
        (exists().where(MeetingSession.meeting_id == Meeting.id), func.now()),
        else_=func.coalesce(Meeting.updated_at, func.now()))
