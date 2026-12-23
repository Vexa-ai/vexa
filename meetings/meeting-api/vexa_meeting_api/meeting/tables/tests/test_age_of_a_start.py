"""A write that leaves a meeting `requested` does not renew the time its start is judged by."""
from __future__ import annotations

from datetime import datetime

import pytest

pytest.importorskip("sqlalchemy")

from sqlalchemy import inspect  # noqa: E402
from sqlalchemy.orm import make_transient_to_detached  # noqa: E402

from vexa_meeting_api.meeting.tables.models import Meeting  # noqa: E402

STARTED = datetime(2026, 1, 1, 12, 0)


def _stored(status: str) -> Meeting:
    """A row as it was read back from the database."""
    row = Meeting(id=1, user_id=1, platform="google_meet", status=status, data={}, updated_at=STARTED)
    make_transient_to_detached(row)
    inspect(row)._commit_all(inspect(row).dict)
    return row


def _before_update(row: Meeting) -> None:
    """What the ORM runs before it writes a changed row: every listener on the table."""
    mapper = inspect(Meeting)
    mapper.dispatch.before_update(mapper, None, inspect(row))


def test_a_note_on_a_requested_row_keeps_the_time_of_its_start():
    row = _stored("requested")
    row.data = {"title": "Weekly"}
    _before_update(row)
    written = str(row.updated_at)
    assert "coalesce(meetings.updated_at" in written and "meeting_sessions.meeting_id = meetings.id" in written


@pytest.mark.parametrize("before,after", [("requested", "joining"), ("active", "active")])
def test_any_other_write_leaves_the_time_to_the_table(before, after):
    row = _stored(before)
    row.status, row.data = after, {"title": "Weekly"}
    _before_update(row)
    assert row.updated_at == STARTED
