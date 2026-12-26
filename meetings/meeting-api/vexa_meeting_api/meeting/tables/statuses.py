"""The meeting statuses in which a bot runs the meeting: from the launch's ``requested`` until it has left.

One set for every reader that asks "is a bot in this meeting": the intent route, the auto-join sweep, the
reconciliation of stale rows, the live transcript feed, the bundle export and the transcript import.
``needs_human_help`` is a status older rows still carry; a bot in it is in the meeting as in ``needs_help``.
"""
from __future__ import annotations

BOT_RUNNING_STATUSES = frozenset({
    "requested", "joining", "awaiting_admission", "needs_help", "needs_human_help", "active", "stopping",
})

#: The statuses in which a bot waits for a person.
WAITING_FOR_HELP = ("needs_help", "needs_human_help")

#: The bot has NOT yet reached the meeting. `needs_help` is one: it is an escalation on the way in
#: (`joining`/`awaiting_admission` → `needs_help` → `active`|`failed`), never a live state.
PRE_ACTIVE_STATUSES = frozenset({"requested", "joining", "awaiting_admission", "needs_help"})

#: A `requested` row with no session and no change for this many seconds has no bot (`stale_requested.py`).
REQUESTED_STALE_S = 3600.0
