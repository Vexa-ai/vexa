"""The old address of the start of a bot: the code is in ``request_bot.py``, ``steps/``, ``errors.py`` and
``request_options.py``. Kept for importers that still use it."""
from __future__ import annotations

from vexa_meeting_api.bots.spawn.errors import DuplicateMeeting, MeetingStopped
from vexa_meeting_api.bots.spawn.request_bot import admit_queued_request, request_bot
from vexa_meeting_api.bots.spawn.request_options import DEFAULT_LOBBY_BUDGET_S, LOBBY_BUDGET_MS, lobby_budget_ms
from vexa_meeting_api.bots.spawn.steps import construct_meeting_url

__all__ = [
    "DEFAULT_LOBBY_BUDGET_S", "LOBBY_BUDGET_MS", "DuplicateMeeting", "MeetingStopped", "admit_queued_request",
    "construct_meeting_url", "lobby_budget_ms", "request_bot",
]
