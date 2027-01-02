"""What a person has connected, what they could connect, and how each stands.

When one last gave an answer is known right to the hour: by it one sees which has stopped. It is one line for each person and Connection, in the core's table of
places, and goes with either of the two.
"""

from core.api.connections.broker import now
from core.api.connections.broker_right import broker_may_read, shared_with
from core.api.connections.described import all_declared, as_text, by_name, eyes_of, may_use, own_ones
from core.api.connections.ending import still_ending
from core.api.connections.grant import living
from core.api.connections.model import agreed_to
from core.api.nodes.find import find
from core.api.request import fault
from core.api.request.forms import THE_WORKER, WORKER
from core.api.request.refusal import Refusal
from core.api.request.remembered import Memory
from core.api.request.transaction import as_caller

NOTED = Memory(3600, 20000)         # (person, Connection) noted by this process within the hour


def connections(caller, agreed=False):
    """* Those the Packages brought and those the person described, each with its state. Of those with a key that somebody gave, only the ones they may use.

    How they stand is known here, so the list comes also when the Broker is silent. agreed: with what the person let each key to a model do, for their own
    page. That alone the Broker is asked. While it is silent the line says `unread` instead: one has a key, and nobody can say now what for."""
    account = caller.person
    ending = {one["connection"] for one in still_ending() if one["account"] == account}
    given = []
    for name in dict.fromkeys(declared.connection for declared in all_declared()):
        try: found = by_name(caller, name)
        except Refusal as no:
            if no.status != 404: raise                  # it could not be read: a list without it would say that it is not there
            continue                                    # a Package names it, but it is not here, or not for this caller
        grant = living(account, name)
        state = ("on" if grant.active else "waiting") if grant else "ending" if found.id in ending else "off"
        why = why_over(account, name) if state == "off" else None
        given.append(_line(found, state, grant and as_text(grant.until), [grant.automation] if grant else [], why, account))
    for found in own_ones(caller, account):
        state = "on" if broker_may_read(caller, found.id) else "ending" if found.id in ending else "off"
        given.append(_line(found, state, None, shared_with(caller, found.id), None, account))
        if agreed and state == "on" and found.opens == "key": given[-1] |= _agreed(account, found)
    return [line for line in given if line["opens"] == "sign_in" or may_use(caller, line["id"])]


def _agreed(account, found):
    try: use = agreed_to(account, found)
    except Refusal as no:
        fault.say_fault("connections", no, None)
        return {"unread": True}
    return {"agreed": use} if use else {}


def _line(found, state, until, used_by, why, account):
    return {"id": found.id, "name": found.name, "title": found.title, "opens": found.opens, "state": state, "until": until, "used_by": used_by,
            "last_worked": _last_worked(account, found.id), "why": why}


def note_worked(person, connection):
    """An answer that came is never lost because this could not be written."""
    if NOTED.get((person, connection)): return
    try:
        with as_caller(THE_WORKER) as base: base.execute("SELECT core_save_place(%s, 'outside', %s, %s, '{}')", (WORKER, connection, person))
    except Refusal as no: return fault.say_fault("connections", no, None)
    NOTED.keep((person, connection), True)


def _last_worked(person, connection) -> str | None:
    with as_caller(THE_WORKER) as base: rows = base.execute("SELECT at FROM core_place_of(%s, 'outside', %s, %s)", (WORKER, connection, person))
    return as_text(rows[0].at) if rows else None


def why_over(account, name) -> str | None:
    """Why their newest Grant for it is over, when not by their own hand: `expired`, its time is past; `ended_there`, the service ended the sign-in before."""
    where = {"op": "eq", "args": [{"op": "get", "args": ["record.connection"]}, name]}
    newest = [node for node in find(eyes_of(account), "Grant", where=where, ended=True, most=20)["nodes"] if node["owner"] == account][:1]
    if not newest or newest[0].get("ended"): return None
    return "expired" if str(newest[0]["body"].get("expires")) <= now() else "ended_there"           # both are written by as_text
