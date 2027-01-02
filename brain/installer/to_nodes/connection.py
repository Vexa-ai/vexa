"""A Connection: an outside service. Only the Broker speaks with it. What it may be asked is said here once, in the form of the Broker's own
contract (shared/contracts/broker), and that is what it is checked by. And a Mapping: how its answer becomes Nodes."""
import re

from installer.read.values import Path
from installer.to_nodes.check import checked, refuse_misfit
from installer.to_nodes.group import reached
from installer.to_nodes.names import SETUP, node
from installer.to_nodes.step import Language, path_of
from installer.to_nodes.trigger import triggers_of

NO_COOKIE, NO_NOTICE = re.compile(r"(?i)cookie|session"), re.compile(r"(?i)send(updates|notifications)")
PLACE = re.compile(r"\{[A-Za-z_][A-Za-z0-9_.-]{0,63}\}")
EVENT = "fact.body.event_type"
PLAIN_GET = "one of its own calls: a GET with a plain answer and no {place} in its path"


def connection_nodes(names, bodies):
    """`bodies`: [(name, body)] of the Automations. A Connection lies in the Collections in which those work that hear what it tells"""
    out = []
    for word in names.package.of("Connection"):
        body = connection_body(word)
        heard = [one for _, one in bodies if hears(one, body["name"])]
        lost = set(word.said.get("events") or []) - {event for one in heard for event in events_of(one)}
        if lost: word.refuse("nobody does anything with %s: an Automation asks fact.connection == %s and fact.body.event_type" % (", ".join(sorted(lost)), word.name))
        inside = sorted({one["scope"] for one in heard if isinstance(one["scope"], str)} & own_collections(names))
        # What it tells is written on it as Facts. Who hears that has to reach it, and so it lies where the Automations do
        out.append(node("connection:" + body["name"], body, inside=[*inside, SETUP], links=reached(names) if heard else []))
    return out


def own_collections(names): return {names.mark(names.name_of(word), word.where) for word in names.package.of("Collection")}


def connection_body(word):
    said, events = {line: value for line, value in word.said.items() if line != "events" and value is not None}, word.said.get("events") or []
    body = {"kind": "Connection", **said}
    refuse_misfit("broker", "connection", body, word)
    if events and "hook" not in body: word.refuse("events come in by a hook, and it has none")
    if not all(isinstance(one, str) and 1 <= len(one) <= 120 and events.count(one) == 1 for one in events): word.refuse("events is a list of names, each once")
    refuse_calls_that_cannot_run(body, word)
    sign_in = (body.get("credential") or {}).get("oauth2")
    if sign_in: check_sign_in(sign_in, body["calls"], word)
    elif body["auth"] == "person" and "sign_in" not in body:
        word.refuse("a person signs in for it, and it does not say where: sign_in/authorize or credential/oauth2")
    return body


def refuse_calls_that_cannot_run(body, word):
    """What the Broker would pass over in silence, the whole Connection with it (shared/contracts/broker, README)"""
    for name, call in body["calls"].items():
        if "{hook." in str(call.get("body")) and not ("scheme" in body.get("hook", {}) and "keep" in call):
            word.refuse("calls/%s: {hook.url} and {hook.token} need a hook with a scheme, and keep" % name)
    stop = body.get("hook", {}).get("stop")
    if stop and (stop["call"] not in body["calls"] or set(stop["args"]) != set(body["calls"][stop["call"]].get("args", []))
                 or not set(stop["args"].values()) <= {name.replace("-", "_") for name in body["hook"]["spec"]["keep_headers"]}):
        word.refuse("hook/stop names a call of this Connection, and fills each of its args from a header that is kept")
    own_key = (body.get("sign_in") or {}).get("own_key")
    if own_key and not is_plain_get(body["calls"].get(own_key["call"])): word.refuse("sign_in/own_key/call is " + PLAIN_GET)


def is_plain_get(call):
    call = call or {}
    return call.get("method") == "GET" and not call.get("stream") and call.get("answer") != "bytes" and not PLACE.search(call.get("path") or "")


def check_sign_in(sign_in, calls, word):
    """the two rules that no form can say (shared/contracts/broker, README)"""
    for name in sign_in.get("params") or {}:
        if NO_COOKIE.search(name) or NO_NOTICE.fullmatch(name): word.refuse("credential/oauth2/params/%s: no cookie, no session, and nothing that sends a notice" % name)
    if not is_plain_get(calls.get((sign_in.get("account") or {}).get("call"))): word.refuse("credential/oauth2/account/call is " + PLAIN_GET)


# ---- Who uses it

def hears(body, name):
    """is this Automation set off by what this Connection tells"""
    told = any(one.get("on") == "fact" and one.get("kind") == "Connection" for one in triggers_of(body))
    return told and ("fact.connection", name) in compared(body.get("when"))


def refuse_unheard(body, names, word):
    """A Connection is heard where it lies: of this Package in its own Collections, of another one in none of these"""
    if not isinstance(body["scope"], str) or not any(one.get("on") == "fact" and one.get("kind") == "Connection" for one in triggers_of(body)): return
    of = {value for path, value in compared(body.get("when")) if path == "fact.connection" and isinstance(value, str)}
    if len(of) != 1: word.refuse("a Connection sets it off, so `when` says which one: fact.connection == <a Connection>")
    if (of <= {one.said.get("name") for one in names.package.of("Connection")}) != (body["scope"] in own_collections(names)):
        word.refuse("the Connection %s does not lie in the scope, so what it tells is not heard there" % of.pop())


def events_of(body):
    for path, value in compared(body.get("when")):
        if path == EVENT: yield from value if isinstance(value, list) else [value]


def compared(said):
    """[(path, value)] for each `path == value` and `path in [values]` in a condition"""
    if isinstance(said, list): return [one for each in said for one in compared(each)]
    if not isinstance(said, dict): return []
    first = said["args"][0] if said.get("op") in ("eq", "in") else None
    if isinstance(first, dict) and first.get("op") == "get": return [(first["args"][0], said["args"][1])]
    return [one for each in said.values() for one in compared(each)]


# ---- How its answer becomes Nodes

def mapping_nodes(names):
    """The Automations of a Package write by its Mappings, so each lies where they reach it"""
    return [node(names.node_name(names.name_of(word), word.where), mapping_body(word, names), inside=[SETUP], links=reached(names)) for word in names.package.of("Mapping")]


def mapping_body(word, names):
    language, body = Language(names), {"kind": "Mapping", "name": word.name}
    for line, said in word.said.items():
        if said is None: continue
        if line == "each": body[line] = path_of(said) if isinstance(said, Path) else said       # where in the answer the list stands: a place, not a value
        else: body[line] = language.value(said, word.where)
    return checked(body, word)
