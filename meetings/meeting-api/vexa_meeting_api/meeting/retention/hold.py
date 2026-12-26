"""The legal hold as a deletion meets it: ask first, delete only when nothing holds the meeting.

What a hold covers is written once, as a Postgres function (``vexa_shared.meeting_tables.legal_hold``).
A hold that cannot be read refuses the deletion as one in force does.
"""
from __future__ import annotations

from typing import Optional

from vexa_meeting_api.machinery.infra.logs import log_event


class HoldRefusal(Exception):
    """Nothing was deleted or changed, because of a legal hold. ``status`` and ``code`` are the answer's."""

    status = 409
    code = "legal_hold"


class LegalHoldActive(HoldRefusal):
    """A hold on the meeting, on its account or on its workspace is in force."""

    def __init__(self, what: str = "This meeting"):
        super().__init__(f"{what} is under a legal hold; it cannot be deleted or changed until the hold is lifted")


class LegalHoldUnreadable(HoldRefusal):
    """Whether a hold is in force could not be read."""

    status = 503
    code = "legal_hold_unreadable"

    def __init__(self, message: str = "Whether a legal hold is in force could not be read, so this step was not "
                                       "done; try again") -> None:
        super().__init__(message)


async def assert_not_held(db, meeting) -> None:
    """Raise ``HoldRefusal`` when a hold covers this row of ``meetings``, as it is stored now. Placing a hold
    waits for the transaction of ``db``, so what this transaction does next is done before any hold."""
    from sqlalchemy import func

    data = meeting.data if isinstance(meeting.data, dict) else {}
    if await _ask(db, func.meeting_held(meeting.id, meeting.user_id, data.get("workspace_id"))):
        raise LegalHoldActive()


async def assert_nothing_held(db, user_id: int, meeting_id: Optional[int] = None) -> None:
    """``assert_not_held`` by number: one meeting, whose row may be gone already, or, without a
    ``meeting_id``, the account and every meeting of it."""
    from sqlalchemy import func, select

    from vexa_meeting_api.meeting.tables.models import Meeting

    if meeting_id is None:
        if await _ask(db, func.account_held(int(user_id))):
            raise LegalHoldActive("This account, or a meeting of it,")
        return
    of_row = lambda column: select(column).where(Meeting.id == int(meeting_id)).scalar_subquery()  # noqa: E731
    account = func.coalesce(of_row(Meeting.user_id), int(user_id))      # a room's meeting is on another account
    if await _ask(db, func.meeting_held(int(meeting_id), account, of_row(Meeting.data["workspace_id"].astext))):
        raise LegalHoldActive()


def loses(before, after) -> bool:
    """Whether ``after`` lacks or changes something ``before`` says. Adding to it loses nothing."""
    if isinstance(before, dict):
        return any(v not in (None, "") and loses(v, (after or {}).get(k)) for k, v in before.items())
    if isinstance(before, list):
        return any(item not in (after or []) for item in before)
    return before != after


def leaves_workspace(data: dict, workspace_id) -> bool:
    """Whether writing ``workspace_id`` takes the meeting out of the workspace it is in, and out of its hold."""
    return bool(data.get("workspace_id")) and data["workspace_id"] != workspace_id


#: What a planned meeting says about its subject and its people. Its time, its link and what its bot does may change
#: under a hold, or a held workspace could not move a call.
PLAN_CONTENT = ("title", "attendees", "agenda")


def plan_loses(data: dict, updates: dict) -> bool:
    """Whether these ``updates`` of a planned meeting are refused under a hold."""
    said = {key: data.get(key) for key in PLAN_CONTENT if key in updates}
    return loses(said, updates) or ("workspace_id" in updates and leaves_workspace(data, updates["workspace_id"]))


async def _ask(db, question) -> bool:
    from sqlalchemy import select
    from sqlalchemy.exc import SQLAlchemyError

    try:
        return bool((await db.execute(select(question))).scalar_one())
    except SQLAlchemyError as e:
        # Sweeps and the calendar pass over a refusal; without this line they would delete nothing, unnoticed.
        log_event("legal_hold_unreadable", audience="operator", level="error", span="meetings.legal_hold",
                  fields={"error": type(getattr(e, "orig", None) or e).__name__})
        raise LegalHoldUnreadable() from e


class HeldStorage:
    """An object store whose deletes each ask the hold first. ``deleting()`` opens the question and keeps a
    hold from being placed until the object is gone; reads go straight through."""

    def __init__(self, storage, deleting):
        self._storage, self._deleting = storage, deleting
        self.store = storage.store

    async def list(self, prefix: str) -> list:
        return await self._storage.list(prefix)

    async def list_detailed(self, prefix: str) -> list:
        return await self._storage.list_detailed(prefix)

    async def delete(self, key: str) -> None:
        async with self._deleting():
            await self._storage.delete(key)
