"""Erased people: their records answer as gone, and an ended record takes no write."""

import psycopg

from core.api.request import context
from core.api.request import errors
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
# a person whose erase has begun (core_erase_stop) is refused as ended until the erase runs or the stop is taken back
STOPPED = ("(SELECT body->>'op' FROM fact WHERE node = %s::uuid AND source = 'erase' AND body->>'op' IN ('begin', 'resume')"
           " ORDER BY id DESC LIMIT 1) IS NOT DISTINCT FROM 'begin'")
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
