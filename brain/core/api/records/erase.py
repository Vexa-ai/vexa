"""Erased people: their records answer as gone, and an ended record takes no write. An erase runs in one order: stopped_first."""

import psycopg

from core.api.records import above
from core.api.request import context
from core.api.request import errors
from core.api.request import time_bound
from core.api.request import transaction

# the erase receipt: a reserved source, the test core_erase_self itself uses
ERASED = "SELECT 1 FROM fact WHERE node = %s::uuid AND source = 'erase' AND body->>'op' = 'erase' LIMIT 1"


def erased(person):
    """True when the person was erased: their node holds the erase receipt. Only core_erase_self writes it (a reserved source), so a
    person who sets their own body to {"kind":"Erased"} is not erased and keeps their account. Read as the person itself: rows are seen
    through the walls, and the tombstone keeps only its own lasting change link."""
    return person_state(person)[0]


# The erase receipt and the caller's end are read in ONE transaction and kept for the rest of the request, since several checks of one
# request ask for them (sign-in, a bearer credential and the owner it acts for, not_erased, not_ended). Kept only while
# server/caller.py decides who calls (AGENT.seen is a dict there and None everywhere else): what a door does after it (an erase, an end) is
# read fresh, and an erase or an end stops the very next request, on every replica.
# a person whose erase has begun (core_erase_stop) is refused as ended until the erase runs, the stop is taken back, or STOP_MINUTES pass:
# an erase whose process died before it told the broker anything shuts nobody out for good. An erase that lasts so long erases nothing
# (stopped_first). Once its erase is held (HELD: about to end what is the person's outside the brain) the stop no longer lapses, and the
# delete sweep (signin/own_delete.py) finishes the erase
STOP_MINUTES = 15
# the hold: the person's own delete-run fact that names the stop, written after it (signin/own_delete.py hold)
HELD = ("EXISTS (SELECT 1 FROM fact h WHERE h.node = s.node AND h.source = 'signin' AND h.by = s.node AND h.id > s.id"
        " AND h.body->>'kind' = 'delete-run' AND h.body->>'stop' = s.id::text)")
LATEST = " FROM fact s WHERE s.node = %s::uuid AND s.source = 'erase' AND s.body->>'op' IN ('begin', 'resume') ORDER BY s.id DESC LIMIT 1"
STOPPED = ("coalesce((SELECT s.body->>'op' = 'begin' AND (s.at > now() - interval '15 minutes' OR " + HELD + ")" + LATEST + "), false)")
# its 15 is STOP_MINUTES
# An erase begins only while its stop has this long to stand: its transaction gets a connection within TX_MAX_S or fails, and is cancelled
# TX_MAX_S after it asked for one, in the sweep of the deletes as in a request (request/time_bound.py). Should a cancel not get through, the
# database itself ends the one long statement after core_app's statement_timeout, 30 s; the rest is spare
ERASE_MOST_S = time_bound.TX_MAX_S + 60
# the person's latest stop: its id, whether it stands, how old it is in seconds, and how old its newest hold is (None: not held), by the
# clock: now() is when the transaction began, and it may have waited for the person's lock since
LAST_STOP = ("SELECT s.id, s.body->>'op' = 'begin', extract(epoch FROM clock_timestamp() - s.at)::float8, (SELECT extract(epoch FROM"
             " clock_timestamp() - max(h.at))::float8 FROM fact h WHERE h.node = s.node AND h.source = 'signin' AND h.by = s.node"
             " AND h.id > s.id AND h.body->>'kind' = 'delete-run' AND h.body->>'stop' = s.id::text)" + LATEST)
PERSON_STATE = "SELECT EXISTS (" + ERASED + "), core_caller_ended() OR " + STOPPED


def person_state(person):
    """(erased, ended) of a person, read as itself in one transaction; inside a request each person is read once"""
    seen = getattr(context.AGENT, "seen", None); k = str(person)
    if seen is not None and k in seen: return seen[k]
    with transaction.tx(person) as c: r = c.execute(PERSON_STATE, (person, person)).fetchone()
    r = (bool(r[0]), bool(r[1]))
    if seen is not None: seen[k] = r
    return r


def stopped(person):
    """True while the person's erase has begun and not run (core_erase_stop): read as the person, fresh"""
    with transaction.tx(person) as c: return bool(c.execute("SELECT " + STOPPED, (person,)).fetchone()[0])


def not_erased(me):
    """a signed token's caller, or 401 when it is an erase tombstone, minted before or after the erase. The sign-in cookie
    (signin/session.py session) and the connector token (mcp/auth_tokens.py person_ok) refuse an erased person themselves. Only the
    request's own caller is checked, not the identities the API reads as (holds, sealed_identity)."""
    try: gone = erased(me)
    except psycopg.Error as exc: raise errors.Fail(503, "busy, retry") from exc
    if gone: raise errors.Fail(401, "this account was erased")
    return me


def not_ended(me):
    """the request's caller, or 403 caller_ended when it has an end. Only the request's own caller is checked: the API's reads as
    another identity (tx(by)) run for an ended one too"""
    try: gone = person_state(me)[1]
    except psycopg.Error as exc: raise errors.Fail(503, "busy, retry") from exc
    if gone: raise errors.Fail(403, "this identity has ended: it has no rights until its end is undone", reason="caller_ended")
    return me


class UnderWay(errors.Fail):
    """another erase of this person is under way: this one does nothing"""
    def __init__(s): super().__init__(409, "an erase of this person is under way", reason="refused")


def last_stop(c, person):
    """(id, stands, seconds old) of the person's latest stop, or None; under the person's lock, so two erases do not both make one"""
    c.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ("erase:" + person,))
    return c.execute(LAST_STOP, (person,)).fetchone()


def quiet(last):
    """seconds since the erase of this stop last did anything: its newest hold, or the stop itself when it is not held"""
    return last[2] if last[3] is None else last[3]


def stop(person):
    """stops the person for one erase -> the stop's id, by which that erase alone takes it back; None: erased already. UnderWay while
    another erase of the stop is under way; one quiet for STOP_MINUTES was left by an erase that died: a stop not held is made anew, a held
    one is taken up as it is, so the person is never let in between"""
    with transaction.tx(person) as c:
        last = last_stop(c, person)
        if last and last[1]:
            if quiet(last) < STOP_MINUTES * 60: raise UnderWay()
            if last[3] is not None:
                print("erase: stop %s is held and its erase did not end: taken up again" % last[0], flush=True)
                return last[0]
            print("erase: stop %s began and its erase did not end" % last[0], flush=True)
            c.execute("SELECT core_erase_stop(false)").fetchone()
        if not c.execute("SELECT core_erase_stop(true)").fetchone()[0]: return None
        return last_stop(c, person)[0]


def mark_holds(person, mark):
    """whether this erase's stop still stands and is this erase's, for as long as the erase itself may take (ERASE_MOST_S)"""
    with transaction.tx(person) as c: last = last_stop(c, person)
    return bool(last) and last[0] == mark and last[1] and quiet(last) < STOP_MINUTES * 60 - ERASE_MOST_S


def take_back(person, mark):
    """lets the person in again after an erase that failed before it was held, when the stop is still that erase's. Its transaction has a
    bound of its own: the request's may be what ended the erase"""
    time_bound.long_lived()
    try:
        with transaction.tx(person) as c:
            last = last_stop(c, person)
            if last and last[0] == mark and last[1] and last[3] is None: c.execute("SELECT core_erase_stop(false)").fetchone()
    except Exception as e:
        print("erase: stop %s was not taken back (%s): its person is refused until it is %d minutes old" % (mark, type(e).__name__, STOP_MINUTES), flush=True)


def stopped_first(person, run, h=None):
    """an erase of the person in its order, one at a time: the person is stopped in a transaction of its own, so every door refuses them from
    then on; given the act's hash `h`, the erase is held (the delete sweep's hold), so from then on it ends only erased; their group hooks and
    their connections are ended at the broker; then `run` erases. When any of it fails before the hold nothing is erased, the stop is taken
    back by the erase that made it, and the error goes on; after the hold the person stays stopped and the sweep runs the erase again. The
    log says that it began and how it ended: a begin with no end is an erase that died. It names the erase by its stop, the number of a fact
    on the person's own record, and never the person: the log outlives them"""
    mark = stop(person)
    if mark is None: return run()          # erased already: run refuses, or answers a repeat as it answered before
    print("erase: stop %s began" % mark, flush=True)
    held = False
    try:
        if h is not None and above.hold is not None: above.hold(person, mark, h); held = True
        above.hooks.erase_hooks(person); above.hooks.erase_connections(person)
        if not mark_holds(person, mark): raise UnderWay()
        out = run()
    except BaseException as e:
        if held:
            print("erase: stop %s failed (%s) and is held: the delete sweep ends it" % (mark, type(e).__name__), flush=True)
        else:
            print("erase: stop %s failed (%s); connections of its person may have ended" % (mark, type(e).__name__), flush=True)
            take_back(person, mark)
        raise
    print("erase: stop %s done" % mark, flush=True)
    return out
