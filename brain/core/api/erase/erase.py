"""An Account goes, with all that is its own, once its day has come.

    shut ──> what is outside is closed ──> it is seen to be gone ──> it begins ──> piece by piece their Nodes go ──> all is erased

Each step may be done twice. Broken off anywhere, it goes on from there at the next turn. An Account that is shut can do nothing any more, so nothing new
is opened behind our back; and no text goes before the key of an outside service has, or nobody would know that it is still there. An outside that does not
answer holds it up for an hour and a half: then the key is noted as left open, and the texts go. When it cannot begin because something of ours is broken,
the Account is opened again after some ten tries: nobody stays shut out for that. Once it has begun, it is tried until it is done. While a Group needs another
Keeper first it does not begin, and is looked at again each hour.
"""

import time

from core.api.connections import disconnect
from core.api.connections.ending import leave_to_the_brain
from core.api.request import fault, time_limit
from core.api.request.forms import THE_WORKER, Caller
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller

LOOKED_AT, AT_ONCE = 100, 10            # Accounts in one turn: so many are asked for beside those that wait for their next try, and so many of them done
FIRST_WAIT, LONGEST_WAIT = 10, 3600     # seconds until one that was not done is tried again, each time twice as late
LAST_TRY = 10                           # in a row, about an hour and a half after the first
CLOSING_SECONDS = 5000                  # so long after the Account was shut what is outside may hold up the erase: until the last try
LATE_SECONDS = 24 * 3600                # one that began so long ago and is not done: the Keepers hear of it
TURN_SECONDS = 30                       # for the Nodes of all of them in one turn: what else time brings waits meanwhile
PIECE, SMALLEST = 160, 10               # Nodes in one write. Nobody files anything while it is written: about a second. Fewer, when the database cut it off
LAST_SECONDS = 240                      # for the last write, which takes what is not cut into pieces. The database ends any write at 300

TRIED: dict[str, tuple] = {}            # Account -> (how often it was tried in vain, when it is tried again). Forgotten at a restart: then each is tried at once


def erase_when_due() -> int:
    """* A few of those whose day has come. runs/upkeep.py calls it in the process that leads.

    -> of how many the Keepers must hear: tried in vain to the last, begun a day ago and not done, or erased though nobody could say that a key outside is gone."""
    try:
        with as_caller(THE_WORKER) as base: due = base.execute("SELECT account, begun, seconds FROM core_erases_due(%s)", (LOOKED_AT + len(TRIED),))
    except Refusal as no:                                       # the database cannot be asked now; the next turn asks again
        fault.say_fault("erase", no, None)
        return 0
    for account in set(TRIED) - {one.account for one in due}: del TRIED[account]   # it was taken back, or another process did it
    now = [one for one in due if one.account not in TRIED or TRIED[one.account][1] <= time.monotonic()][:AT_ONCE]
    return sum([_turn(one, TURN_SECONDS / len(now)) for one in now])


def waiting_for_a_keeper() -> int:
    """Of how many the day has come, and a Group of theirs needs another Keeper first. They are told which; the Keepers of the Brain, only how many."""
    return sum(not times for times, _ in TRIED.values())


def _turn(one, seconds) -> bool:
    """One Account, as far as it gets. That it is not done keeps up nobody else. True: the Keepers must hear of it."""
    time_limit.begin()
    late, me = one.begun and one.seconds >= LATE_SECONDS, Caller(one.account, "erase")
    try:
        outside = "ended" if one.begun else _begin(me, one)
        if outside == "ending": return _not_done(one)
        TRIED.pop(one.account, None)
        if _go_on(me, time.monotonic() + seconds): late = False
    except Exception as error:
        if getattr(error, "why", None) == "last_keeper":                # one of their Groups needs another Keeper first. Nothing is broken: waiting_for_a_keeper
            TRIED[one.account] = 0, time.monotonic() + LONGEST_WAIT
            return late
        fault.say_fault("erase", error, None)
        return _not_done(one) or late
    return outside == "not_confirmed" or late


def _not_done(one) -> bool:
    """After the last try in a row the person is let in again, unless it has begun; once it is due anew, it begins anew. True: that was the last."""
    times = TRIED.get(one.account, (0, 0))[0] + 1
    if times >= LAST_TRY and not one.begun and _open_again(one.account): TRIED.pop(one.account, None)
    else: TRIED[one.account] = times, time.monotonic() + min(LONGEST_WAIT, FIRST_WAIT * 2 ** min(times - 1, 20))
    return times >= LAST_TRY and not one.begun


def _open_again(account) -> bool:
    """False: it could not be done now, or it has begun meanwhile. Then it is tried again, after one more try to erase."""
    time_limit.begin()                                          # what failed before may have taken all the time there was
    try:
        with as_caller(Caller(account, "erase")) as base: base.execute("SELECT core_stop_first(false)")
    except Exception as error:
        fault.say_fault("erase", error, None)
        return False
    return True


def _begin(me, one) -> str:
    """-> how it stands outside. While it is "ending" nothing is erased, and it has not begun."""
    connected = disconnect.all_connected(me)
    with as_caller(me) as base: base.execute("SELECT core_stop_first(true)")
    outside = disconnect.close_all(me, connected)                          # what still calls us from outside too: it would call a Node that is empty
    if outside == "ending":
        if (one.seconds or 0) < CLOSING_SECONDS: return outside
        leave_to_the_brain(me.account)                          # upkeep.py goes on asking for it, and tells the Keepers which one it is
        outside = "left_open"
    time_limit.begin()
    with as_caller(me) as base: base.execute("SELECT core_erase_begin()")
    return outside


def _go_on(me, until) -> bool:
    """What they said and their Nodes, for so long. True: all is done."""
    if not all(_by_pieces(me, door, until) for door in ("core_erase_words", "core_erase_piece")): return False
    # What is left is little: their Groups and programs, and what others may not see half done
    time_limit.begin(LAST_SECONDS)
    with as_caller(me) as base:
        base.execute("SELECT set_config('statement_timeout', %s, true)", ("%ds" % LAST_SECONDS,))
        base.execute("SELECT core_erase_self()")
    return True


def _by_pieces(me, door, until) -> bool:
    """False: the time is over, and there is more."""
    most, more = PIECE, True
    while more:
        time_limit.begin()
        try:
            with as_caller(me) as base: [(more,)] = base.execute("SELECT %s(%%s)" % door, (most,))
        except Refusal as no:
            if no.status != 503 or most // 4 < SMALLEST: raise
            most //= 4                                          # cut off, all of the piece was undone. A smaller one gets on
        if more and time.monotonic() >= until: return False
    return True
