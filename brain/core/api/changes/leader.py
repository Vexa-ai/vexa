"""Which of the copies leads. The one that does gives the changes their numbers, and its Worker works.

The lead is a lock that belongs to a connection, the listener's own: with the process or the connection it is gone, and another copy gets it.
Where a pooler stands between, one connection is lent to many, and several copies could hold the lock at once. So the connection is marked, and
the mark is read with each question: once it is not ours, this process never leads again and says so.
"""

import time
import uuid

from core.api.changes import listener
from core.api.request import fault
from core.api.request.forms import THE_WORKER
from core.api.request.refusal import Refusal
from core.api.request.transaction import on_connection

LEADER_LOCK = 0x62726e776b  # one number for one Brain; the same in every version, or two of them would lead
TRY_EVERY = 5.0             # seconds: so long nobody leads, at most, after the one that did is gone
SURE_FOR = 1.0              # seconds: so long the last answer counts. The database gives the lock away only when the connection is gone
NUMBERED = 5000             # changes that get their number in one write: more would hold it open past SURE_FOR
DISK_FULL = "53100"         # of PostgreSQL

MARK = uuid.uuid4().hex     # of this process. Nobody has to guess it, nor to make the same one twice
STATE = {"marked": None, "leads": False, "sure": 0.0, "tried": 0.0, "lent": False, "no_room": 0.0}


class ConnectionIsLent(Exception):
    """A pooler stands before the listener's connection and lends it to others, so this copy never leads. Give it a direct one."""


def lead() -> bool:
    """* Says whether this process leads. The first call begins to try for it."""
    if _hold not in listener.AT_EACH_LOOK: listener.AT_EACH_LOOK.append(_hold)
    listener.listen()
    return STATE["leads"] and time.monotonic() - STATE["sure"] < SURE_FOR


def _hold(connection):
    """At each look of the listener, on its connection. None: it broke, and the lock went with it."""
    if connection is None or STATE["lent"]:
        STATE.update(marked=None, leads=False)
        return
    if STATE["marked"] is not connection:
        connection.execute("SELECT set_config('brain.leader', %s, false)", (MARK,))
        STATE.update(marked=connection, leads=False, tried=0.0)
    if STATE["leads"]:
        if _asked(connection, "true"): STATE["sure"] = time.monotonic()
        while STATE["leads"] and _numbered(connection) == NUMBERED: STATE["sure"] = time.monotonic()
    elif time.monotonic() - STATE["tried"] >= TRY_EVERY:
        STATE["tried"] = time.monotonic()
        if _asked(connection, "pg_try_advisory_lock(%d)" % LEADER_LOCK): STATE.update(leads=True, sure=time.monotonic())


def _asked(connection, question):
    """The answer, when it came from our own connection: the lock is only asked for there, in the same statement that looks at the mark."""
    [(ours, answer)] = connection.execute("SELECT m.ours, CASE WHEN m.ours THEN %s END FROM (SELECT current_setting('brain.leader', true)"
                                          " IS NOT DISTINCT FROM %%s) AS m(ours)" % question, (MARK,)).fetchall()
    if not ours:
        STATE.update(leads=False, lent=True)
        fault.say_fault("leader", ConnectionIsLent(), None)
    return ours and answer


def _numbered(connection):
    """How many got their number. A disk that is full takes no number, but it is still read: so the listener goes on, and with it whoever only reads."""
    if time.monotonic() < STATE["no_room"]: return 0
    try:
        with on_connection(connection, THE_WORKER) as base: return base.execute("SELECT core_number_changes(%s)", (NUMBERED,))[0][0]
    except Refusal as no:
        if getattr(no.__cause__, "sqlstate", None) != DISK_FULL: raise
        fault.say_fault("leader", no.__cause__, None)
        STATE["no_room"] = time.monotonic() + TRY_EVERY
        return 0
