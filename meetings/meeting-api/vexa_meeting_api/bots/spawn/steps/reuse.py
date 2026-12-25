"""Continue the meeting already there: reopen its ended row instead of writing a new one."""
from __future__ import annotations

from typing import Optional

from vexa_meeting_api.bots.spawn.errors import MeetingStopped, stopped_reopen_detail
from vexa_meeting_api.bots.spawn.ports import MeetingRepo
from vexa_meeting_api.bots.spawn.steps.spawn_request import SpawnRequest
from vexa_meeting_api.machinery.infra.logs import log_event

ENDED_STATUSES = ("completed", "failed")


async def meeting_to_continue(repo: MeetingRepo, ask: SpawnRequest) -> Optional[dict]:
    """The ended row this request continues, or None for a new meeting.

    The row keeps its id, so its transcripts and recordings stay with it. Not reused: a row of another
    room's bot, and one whose artifacts are deleted or being deleted, or whose transcript lost one person's words
    (the request gets a new row). A row
    the user stopped is never reopened: ``MeetingStopped``.
    """
    if not (ask.continue_meeting and ask.new_meeting):
        return None
    latest = await repo.find_latest(ask.user_id, ask.platform, ask.native_meeting_id)
    if (latest is None or not _of_same_room(latest, ask)
            or latest.get("status") not in ENDED_STATUSES or _erased(latest)):
        return None
    if _data(latest).get("stop_requested"):
        log_event(
            "bot_spawn_continue_refused_stopped", audience="user", level="warning",
            span="bots.create", user_id=ask.user_id, meeting_id=str(latest["id"]),
        )
        raise MeetingStopped(stopped_reopen_detail(latest["id"]))
    return latest


def _data(row: dict) -> dict:
    return row.get("data") or {}


def _of_same_room(row: dict, ask: SpawnRequest) -> bool:
    """A room's meeting is continued only by that room; a person's only by a request with no room."""
    return ((_data(row).get("room_principal") or {}).get("principal")
            == (ask.room_principal or {}).get("principal"))


def _erased(row: dict) -> bool:
    """The transcript takes no more words (deleted, or one person's taken out), or a recording's deletion is pending."""
    from vexa_meeting_api.outputs.transcripts.ports import takes_no_more_words   # transcripts imports this package

    data = _data(row)
    return takes_no_more_words(data) or any(
        r.get("deletion_pending") for r in (data.get("recordings") or []) if isinstance(r, dict))
