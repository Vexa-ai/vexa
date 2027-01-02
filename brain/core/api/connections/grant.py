"""A person let an Automation act for them at a service.

A Grant is a Node its person wrote: which Connection, which Automation, which calls, until when. By it, and not longer, the Broker uses the person's key.
It `waits` until the Broker has that key and says so by a Fact, `active`. Nobody works out the id of a Grant: all ask here.
"""

from datetime import datetime, timedelta

from core.api.connections.broker import connect_first, in_seconds
from core.api.connections.described import as_text, connection_of, days_of, declared_for, eyes_of, may
from core.api.nodes.read import get_node
from core.api.nodes.write import write
from core.api.request.forms import SIGNING_IN
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller

LIVING = 'SELECT "grant"::text AS id, account::text, automation::text, connection, active, until FROM core_living_grants(%s)'


def give(caller, connection, until, first=None):
    """Writes that this Automation may act for me. By my own hand only. One that lives already and is just as wide and long stays; any other ends in
    the same write, one that ran out too. first(base): what must be true in that write, such as that a page was pressed only once."""
    found = connection_of(caller, connection)
    declared = declared_for(found.name)
    if found.own or not declared or not any(call in found.body.get("calls", {}) for call in declared.calls):
        raise Refusal(409, "refused", "Nothing here works with this Connection yet.")
    # A minute less than the longest: the database writes when it began, by a clock of its own, and the Broker takes no Grant that is a second too long.
    longest = in_seconds(days_of(found, declared) * 86400 - 60)
    until = as_text(min(_time(until), _time(longest)))
    body = {"kind": "Grant", "connection": found.name, "person": caller.account, "automation": declared.automation,
            "expires": until, "calls": list(declared.calls)}

    before = living(caller.account, found.name)
    as_good = before and before.automation == declared.automation and _calls_of(before) == body["calls"] and before.until >= _time(until) - timedelta(days=1)
    if as_good:
        if first:
            with as_caller(caller) as base: first(base)
        return _given(before, found.id)
    def end_before(base):
        if first: first(base)
        base.execute("SELECT core_end_grants(%s)", (found.name,))
    # The Broker reads the Grant itself before it uses a key. The Automation needs no Right: while the Grant lives it is asked as this person
    def let_broker_read(base, results): base.execute("SELECT core_let_broker_read(%s)", (results[0]["id"],))
    written = write(caller, [{"op": "make", "body": body}], first=end_before, last=let_broker_read)
    return {"id": written["results"][0]["id"], "connection": found.id, "account": caller.account, "automation": declared.automation, "calls": body["calls"],
            "until": until, "state": "waiting"}


def grant_of(caller, account, connection):
    """* Does it live and hold: the living Grant of this person for this Connection, or None. The person is told of their own, an Automation of those that name it, the
    Worker of all: the database refuses others.

    The Connection is read with the eyes of that person: who acts for them needs no Right of its own where it stands. None too while they do not see it: a Package may
    be for some only, and whoever is no longer among them is asked for no more. Given the Right again, the same Grant counts again."""
    found = _seen_by(account, connection)
    grant = found and living(account, found.name, caller)
    return _given(grant, connection) if grant else None


def next_living(caller, automation, after=None):
    """* The first living Grant past the Grant `after` by which this Automation acts for somebody: its `id` and `account`.
    None: there is no more. So the Worker goes from person to person."""
    with as_caller(caller) as base: rows = base.execute(LIVING % "automation => %s, after => %s, most => 1", (automation, after))
    return rows[0] if rows else None


# ---- for this folder

def end_grants(caller, name=None) -> bool:
    """Ends what the caller gave for the Connection of this name, or all of it, and with it what came through it; one that ran out too. -> did any still
    live. The Fact `revoked`, at which the Broker drops the key, is written in the same write. Asked by the person themselves, also on the day they are
    erased: then nobody else is told of their Grants."""
    with as_caller(caller) as base: [ended] = base.execute("SELECT core_end_grants(%s) AS lived", (name,))
    return ended.lived > 0


def connected_names(caller) -> set[str]:
    """The Connections the caller has a living Grant for. In an erase only the erase itself is told."""
    with as_caller(caller) as base: return {grant.connection for grant in base.execute(LIVING % "account => %s, most => 1000", (caller.account,))}


def living(account, name, caller=SIGNING_IN, automation=None):
    """The living Grant of this person for the Connection of this name: a row of LIVING, or None. Asked in the Brain's own name where nobody is told of it, for
    whoever reads through its owner may not hear of the Grant itself. An end, a time that is past and an erased person are all known to the database."""
    itself = caller.account if caller.through == "automation" else automation        # it asks for those that name it
    with as_caller(caller) as base: rows = base.execute(LIVING % "account => %s, connection => %s, automation => %s", (account, name, itself))
    return max(rows, key=lambda grant: (grant.active, grant.until)) if rows else None


def active(account, name, automation=None):
    """The same, but the Broker must have the key. Whether it covers the call is asked by the Broker, which reads the Grant."""
    grant = living(account, name, automation=automation)
    if not grant or not grant.active: raise connect_first()
    return grant


def active_for(caller, person, name):
    """The same, to go out by it: only for a caller who sees the Grant itself. It stands in the own Group of its person, so whoever works for Sales gets no mail of
    Anna's, though Anna connected theirs and everybody sees the Connection. An Automation goes out only by one that names it."""
    grant = active(person, name, caller.account if caller.automation else None)
    if not may(caller, "see", grant.id): raise connect_first()
    return grant


def _seen_by(account, connection):
    try: return connection_of(eyes_of(account), connection)
    except Refusal as no:
        if no.status != 404: raise
        return None


def _given(grant, connection):
    return {"id": grant.id, "connection": connection, "account": grant.account, "automation": grant.automation, "calls": _calls_of(grant),
            "until": as_text(grant.until), "state": "active" if grant.active else "waiting"}


def _calls_of(grant) -> list[str]:
    """What it covers. Read with the eyes of its person: the Automation it names does not see the Grant itself. One without a list covers nothing here,
    though the Broker would let it do everything: such a person connects again."""
    calls = get_node(eyes_of(grant.account), grant.id, {"pieces": ["body"], "fields": ["calls"]})["body"].get("calls")
    return calls if isinstance(calls, list) else []


def _time(text):
    try: time = datetime.fromisoformat(text)
    except (TypeError, ValueError): time = None
    if not time or not time.tzinfo: raise Refusal(400, "invalid", "until is a time with its zone.")
    return time
