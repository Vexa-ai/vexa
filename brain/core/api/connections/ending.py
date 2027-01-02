"""What was ended here, and the Broker has not said yes to yet.

Each is a line in one value of the core's table of places, written before the Broker is asked: a process that stops then loses nothing. The line goes when the
Broker has said yes, or when the same Connection is connected again: then the old one ends first, or its line would end the new one later.

    {account, connection, name, opens, had, provider, since, left?}        left: its person is erased meanwhile
"""

import json

from core.api.connections.broker import ask_as, silent, there_is_one
from core.api.connections.described import all_declared
from core.api.nodes.settings import value_of
from core.api.request.forms import THE_WORKER, WORKER
from core.api.request.outside import outside
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller

ALL_OF_THEM = "/api/connections/erase"      # at the Broker: all it has of a person
OVER = ("disconnected", "deleted")          # an account that the Broker lists and has no key of
LOCK = 7120300                              # of this value alone, among the locks of the database


def still_ending() -> list:
    with as_caller(THE_WORKER) as base: return _read(base)


def _change(do):
    """do(lines) gives the lines as they are from now on. Under a lock, so that nothing is lost when two change them at once."""
    with as_caller(THE_WORKER) as base:
        base.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK,))
        base.execute("SELECT core_save_place(%s, 'outside', NULL, NULL, %s::jsonb)", (WORKER, json.dumps({"ending": do(_read(base))})))


def _read(base):
    rows = base.execute("SELECT value FROM core_place_of(%s, 'outside')", (WORKER,))
    return rows[0].value["ending"] if rows else []


def a_line(owner, connection, had) -> dict:
    """had: something was connected, so that without a Broker nobody can say that its key is gone."""
    provider = (connection.body.get("credential") or {}).get("provider") if connection.opens == "sign_in" else None
    return {"account": owner, "connection": connection.id, "name": connection.name, "opens": connection.opens, "had": had,
            "provider": provider, "since": outside().clock()}


def line_of(owner, connection) -> dict | None:
    """connection: an id."""
    return next((line for line in still_ending() if (line["account"], line["connection"]) == (owner, connection)), None)


def put(line): _change(lambda lines: [*_others(lines, line), line])


def take_out(line): _change(lambda lines: _others(lines, line))


def to_the_end(line):
    """So that one that never answers holds up no other. One that was taken out meanwhile does not come back."""
    def move(lines):
        others = _others(lines, line)
        return [*others, line] if len(others) < len(lines) else lines
    _change(move)


def leave_to_the_brain(account):
    """* Its person is erased, so nobody but the Brain asks for it from now on: each line of theirs, and one for all that the Broker may have beside these."""
    rest = {"account": account, "connection": ALL_OF_THEM, "name": "all of a person", "opens": "all", "had": True, "provider": None, "since": outside().clock()}
    def leave(lines):
        # What somebody called their own Connection may name them: the Keepers hear how it is opened
        for line in lines:
            if line["account"] == account: line |= {"left": True, "name": line["name"] if line["opens"] == "sign_in" else line["opens"]}
        return [*_others(lines, rest), {**rest, "left": True}]
    _change(leave)


def ask_to_end(line) -> str:
    """Asks the Broker once. -> "ended"; "ending", it did not say yes; "not_confirmed", it counts as over though nobody could say so."""
    if not there_is_one(): return "ending" if line["had"] else "ended"
    if not _gone(line): return "ending"
    if line["opens"] != "sign_in" or line["provider"] or not line["had"]: return "ended"
    # The Broker drops the key of a Grant within a minute after its end, and says so to nobody. So here only the clock tells.
    return "not_confirmed" if outside().clock() - line["since"] >= 60 * value_of("key_gone_minutes") else "ending"


def finish_first(owner, connection):
    """Before the same Connection is connected again. The Broker is needed for that anyway, so when it is silent both wait."""
    line = line_of(owner, connection)
    if not line: return
    if not there_is_one() or not _gone(line): raise silent()
    take_out(line)


def said_yes(account, path) -> bool:
    """Done, or not there any more."""
    try: status, _ = ask_as(account, path, {})
    except Refusal: return False
    return status in (200, 404)


def _others(lines, line): return [other for other in lines if (other["account"], other["connection"]) != (line["account"], line["connection"])]


def _gone(line) -> bool:
    """The Broker said yes to all that can be asked of it. The address at which it took events for a Connection it ends by itself, with the key."""
    if line["opens"] == "all": return said_yes(line["account"], ALL_OF_THEM)
    if line["opens"] in ("key", "app"): return said_yes(line["account"], "/api/own/%s/disconnect" % line["connection"])
    return not line["provider"] or _accounts_off(line)


def _accounts_off(line) -> bool:
    """The accounts at the service that the Broker keeps for the person. Two Connections may keep theirs under one provider: that of another one, known by its
    label, stays."""
    try: status, answer = ask_as(line["account"], "/api/connections")
    except Refusal: return False
    if status != 200 or not isinstance(answer.get("connections"), list): return False
    others = {declared.connection for declared in all_declared()} - {line["name"]}
    kept = [one["id"] for one in answer["connections"] if one["provider"] == line["provider"] and one["status"] not in OVER and one.get("label") not in others]
    return all([said_yes(line["account"], "/api/connections/%s/disconnect" % id) for id in kept])
