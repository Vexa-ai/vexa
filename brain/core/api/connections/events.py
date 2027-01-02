"""What a service sends by itself. It sends to the Broker, and the Broker writes each event here at once, on the Node of that Connection."""

from core.api.connections.described import described, no_such
from core.api.connections.grant import living
from core.api.nodes.read import get_node
from core.api.nodes.write import write
from core.api.request.forms import BROKER, Caller
from core.api.request.refusal import Refusal

LONGEST_ID = 255                    # of an event, as the Broker takes it from a service


def came(event):
    """* Keeps it once, as a Fact, with its number. Only the Broker brings one, by its own key, and it is about a Connection of the whole Brain.

    Whose it is, is found before anything is written, and never taken from what the event says of itself."""
    node, body = _in_its_form(event)
    account, grant = _whose(node, body)
    return {"id": _write(node, body, account, grant)}


def _in_its_form(event):
    body = event.get("body") if isinstance(event, dict) else None
    good = (isinstance(body, dict) and set(body) == {"kind", "connection", "event_id", "body"} and body["kind"] == "hook" and isinstance(body["body"], dict)
            and isinstance(body["event_id"], str) and 1 <= len(body["event_id"]) <= LONGEST_ID and event.get("source") == "broker:%s" % body["connection"])
    if not good: raise Refusal(400, "invalid", "This is not an event.")
    return event.get("node"), body


def _whose(node, body):
    """-> (person, Grant) for the event that somebody connected. (None, None) for all others: they do not say whose they are; the Automation that takes one
    finds the person, and asks for their Grant before anything of theirs is written."""
    at = get_node(Caller(BROKER, "connection", only_look=True), node, {"pieces": ["body"]})
    found = described(at)
    if not found or found.own or found.name != body["connection"] or not at["trusted"]: raise no_such()
    if not body["event_id"].startswith("connect:"): return None, None
    person = body["body"].get("person")
    grant = living(person, found.name) if isinstance(person, str) else None
    # Over meanwhile, or somebody else's: nothing is written, now or later. The Broker asks each minute without end until it hears this.
    if not grant or grant.id != body["event_id"].removeprefix("connect:"):
        raise _counts_as_written("No such Grant lives, so for the Broker this event already exists.")
    return person, grant.id


def _write(node, body, account=None, grant=None):
    broker = Caller(BROKER, "connection", acts_for=account, grant=grant)
    try: written = write(broker, [{"op": "add_fact", "node": node, "body": body, "source": "broker:" + body["connection"]}])
    except Refusal as no:
        if no.why == "taken": raise _counts_as_written("This event already exists.") from no
        raise
    return written["results"][0]["id"]


def _counts_as_written(say): return Refusal(409, "taken", say)          # with «already exists» in it: the Broker looks for exactly these words
