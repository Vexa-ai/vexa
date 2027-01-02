"""How the Broker of today comes to the Brain. Not a way for anybody else.

The Broker comes with a key of its own, asks five addresses, and reads most answers by the names they had before. Here they are translated, so that no
other file knows the old names. This file goes, whole, when the Broker asks /v1/event and reads the new names.

It opens only to a key of the kind `broker`, only from inside, and to no other address. What the Broker sees is asked of the database as its own Account.
The words of the answers: shared/contracts/broker.
"""

import json
import re

from core.api.connections import events
from core.api.connections.broker import now
from core.api.language.check_value import ID
from core.api.nodes import in_force, settings
from core.api.nodes.read import get_node
from core.api.nodes.write import write
from core.api.request.forms import BROKER, THE_WORKER, WORKER, Caller
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller
from core.api.server import ready
from core.api.server.answer import said
from core.api.server.arguments import body_of, invalid, need
from core.api.signin.host import one

STATES = {"grant": ("active", "expired", "revoked"), "held_state": ("ok", "expired", "refused", "off")}      # of a Grant, as in shared/contracts/broker/broker.schema.json#grant_state/properties/state/enum; of a login kept for a program, as in shared/contracts/broker/broker.schema.json#held_state/properties/state/enum


def node_for_broker(asked):
    """* A Connection or a Grant, in the form before. The Broker drops a key when a Grant is gone, or a Connection of one's own, so it is told «not found» in these
    very words, and only when the database said so, a Connection has ended or the time of a Grant is over."""
    id, query = asked.parts["id"], asked.request.query
    page = {"most": _number(query, "facts_limit", 1000, 50), "after": one(query, "facts_before")}
    try: node = get_node(asked.caller, id, {"pieces": ["body", "facts"], "facts": page})
    except Refusal as no:
        if no.why != "not_found": raise
        hosts = _hosts_of_meetings(id)
        if hosts: return hosts
        return said({"error": "not found", "id": id}, 404)
    # One that ended meanwhile may have been let read once more by a press that was on its way, or be shared with everybody: its key goes too.
    if node["kind"] == "Connection" and node.get("ended"): return said({"error": "not found", "id": id}, 404)
    if node["kind"] == "Grant" and "body" in node and str(node["body"].get("expires")) <= now(): return said({"error": "not found", "id": id}, 404)      # written by as_text
    if "body" not in node or any(piece["name"] == "body" for piece in node.get("left_out", ())): raise Refusal(503, "busy", "The text did not come whole.")
    facts = [{name: fact[name] for name in ("id", "at", "by", "source", "body")} for fact in node["facts"]]
    return {"id": node["id"], "by": node["by"], "at": node["at"], "rev": node["rev"], "body": json.dumps(node["body"]), "vouched": node["trusted"],
            "ended": node.get("ended"), "facts": facts, "facts_next": node.get("next", {}).get("facts"), "links": []}


def may_use(asked):
    """* May this person use the key of this Connection? Of the person it is asked, and not of a caller: nobody comes by a key of theirs. Only of a Connection that the Broker
    itself reads."""
    id, person = asked.parts["id"], one(asked.request.query, "as")
    if not all(isinstance(each, str) and ID.fullmatch(each) for each in (id, person)): raise invalid("Say which Connection, and for whom, by their ids.")
    with as_caller(asked.caller) as base: [(reads, may)] = base.execute("SELECT core_may_see(%s), core_has(%s, 'use', %s)", (id, person, id))
    return {"may": may} if reads else said({"error": "not found", "id": id}, 404)


def _hosts_of_meetings(id):
    """Which hosts a link in a calendar may lead to and be a meeting. The Broker reads them under a name that stands among those of the Brain's own Account;
    now a Package declares them as `meeting.hosts`, a list."""
    with as_caller(THE_WORKER) as base: [(there,)] = base.execute("SELECT core_id_of_key(%s, 'installed:platforms')", (WORKER,))
    hosts = in_force.declared().get("meeting.hosts") if id == there else None
    return hosts and {"id": id, "by": WORKER, "rev": 1, "body": json.dumps({"kind": "Installed", "declares": {"platforms": [{"hosts": hosts}]}}), "vouched": True,
                      "ended": None, "facts": [], "facts_next": None, "links": []}


def walk_for_broker(asked):
    """* The Connections it may go out through, all at once. The Broker asks for nothing else, and names no Node: the database knows what the Packages brought.
    With them the limits that it holds to: it asks every few seconds."""
    query = asked.request.query
    if (one(query, "kind"), one(query, "dir")) != ("see", "out") or "node" in query: raise invalid("Here one asks only which Connections there are.")
    with as_caller(asked.caller) as base: there = base.execute("SELECT connection FROM core_connections()")
    return {"results": [{"id": str(id), "depth": 1} for id, in there], "cursor": None, "limits": {key: settings.value_of(key) for key in settings.FOR_THE_BROKER}}


def health_for_broker(asked):
    """* What everybody gets, and `operator`: the Brain's own Account, under which the Broker looks for the hosts of meetings."""
    return {**ready.health(asked), "operator": WORKER}


def fact_from_broker(asked):
    """* An event of a service; how a Grant stands, or the login that is kept under it. That it says nothing else, and on no other Node, the guard of the Facts sees to."""
    fields = body_of(asked, "node source body")
    node, source, body = need(fields, "node", "source", "body")
    if isinstance(body, dict) and body.get("kind") == "hook": return said(events.came(fields), 201)
    if not _says_how_it_stands(body): raise invalid("This is not how a Grant stands, or a login.")
    grant = get_node(asked.caller, node, {"pieces": ["body"]})
    of_grant = Caller(BROKER, "connection", acts_for=grant["body"].get("person"), grant=grant["id"])
    return said({"id": write(of_grant, [{"op": "add_fact", "node": grant["id"], "body": body, "source": source}])["results"][0]["id"]}, 201)


def _says_how_it_stands(body):
    if not isinstance(body, dict) or body.get("kind") not in ("grant", "held_state") or body.get("state") not in STATES[body["kind"]]: return False
    return set(body) == {"kind", "connection", "state"} if body["kind"] == "held_state" else set(body) <= {"kind", "state", "at", "reason"}


def _number(query, name, most, usual):
    text = one(query, name) or str(usual)
    if not re.fullmatch(r"[0-9]{1,4}", text) or not 1 <= int(text) <= most: raise invalid("%s is a number from 1 to %d." % (name, most))
    return int(text)
