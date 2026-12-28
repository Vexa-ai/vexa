"""A Connection: an outside service a package declares, reached only through the broker.

A Connection class holds literal lines. Its body is broker.v1's `connection` (shared/contracts/broker.v1): name, host, auth,
key_header, headers, grant_days, credential, sign_in, hook and calls, and it is checked at build against that sealed schema and the two
rules of credential.oauth2 that the broker holds beyond it (the contract's README), so a package cannot ship a Connection the broker
refuses. A Connection the broker runs from the brain (its own key, no key, or a person's grant under `credential`) is filed where the
broker reads; it still runs only once the broker's pin list names its body. Two lines are Base's and never go into that body, whose
every object is closed:

    interval   seconds: how often it is expected to answer (health); kept on the package's Installed record
    events     the event kinds its webhooks keep, read at fact.body.event_type; each needs an Automation that maps it
    tier       public or private: who may see what is read from it (source tiers); undeclared, it is private

    class Feed(Connection):
        '''An example feed.'''
        name = "example-feed"
        host = "api.example.com"
        auth = "person"
        hook = {"path": "/hooks/example-feed", "signature": "webhook.v1", "keep": ["event_type", "data.id"]}
        calls = {"items.list": {"method": "GET", "path": "/items", "args": ["offset"], "money": False}}
        interval = 3600
        events = ["item.created"]
"""
import ast
import functools
import json
import re
from dataclasses import dataclass, field

from pkg import contract_path
from pkg.read import Refused, is_docstring, literal
from .automation import leaves
from .names import collection_ref, connection_key
from .part import BROKER, add, seed


def read_connection_class(classdef, word, package, where):
    package.connections[classdef.name] = read_connection(classdef, where)


BROKER_READS = "@seed:operator:connections"        # the running brain's collection, made by hand: the broker runs a Connection only from it
BROKER_RUNS = ("service", "none")                  # the auth kinds the broker runs from BROKER_READS: its own key, and no key (a public pin)
NO_COOKIE = re.compile(r"(?i)cookie|session")     # an oauth2 authorize parameter never names one
NOTIFY = re.compile(r"(?i)send(updates|notifications)")
PLACE = re.compile(r"\{[A-Za-z_][A-Za-z0-9_.-]{0,63}\}")
BODY = ("name", "host", "auth", "key_header", "headers", "grant_days", "credential", "sign_in", "hook", "calls")
BASE_LINES = ("interval", "events", "tier")
TIERS = ("public", "private")
DEFAULT_TIER = "private"           # a source with no declared tier is private
EVENT_PATH = "fact.body.event_type"        # where an event kind is read, as the broker's own connect event carries it
SCHEMA = contract_path("broker.v1", "broker.schema.json")   # brain/core when materialised, else the repo's core/


@dataclass
class ConnectionSpec:
    class_name: str
    doc: str = ""
    body: dict = field(default_factory=dict)
    interval: int = None
    events: list = field(default_factory=list)
    tier: str = DEFAULT_TIER


def read_connection(classdef, where):
    spec = ConnectionSpec(classdef.name)
    for line in classdef.body:
        line_where = "%s line %d" % (where, line.lineno)
        if is_docstring(line):
            spec.doc = " ".join(line.value.value.split())
            continue
        if not (isinstance(line, ast.Assign) and len(line.targets) == 1 and isinstance(line.targets[0], ast.Name)):
            raise Refused(line_where + ": a Connection holds a docstring and `name = literal` lines")
        name = line.targets[0].id
        value = literal(line.value, line_where)
        if name in BODY:
            spec.body[name] = value
        elif name == "interval":
            if not (isinstance(value, int) and not isinstance(value, bool) and 60 <= value <= 31622400):
                raise Refused(line_where + ": interval is whole seconds, 60 to 366 days")
            spec.interval = value
        elif name == "tier":
            if value not in TIERS:
                raise Refused(line_where + ": tier is public or private")
            spec.tier = value
        elif name == "events":
            if not (isinstance(value, list) and all(isinstance(e, str) and 1 <= len(e) <= 120 for e in value)
                    and len(set(value)) == len(value)):
                raise Refused(line_where + ": events is a list of distinct event kinds")
            spec.events = value
        else:
            raise Refused("%s: a Connection holds %s" % (line_where, ", ".join(BODY + BASE_LINES)))
    if not spec.doc:
        raise Refused(where + ": a Connection needs a docstring")
    if spec.interval is None:
        raise Refused(where + ": a Connection declares its expected interval (health)")
    if spec.events and "hook" not in spec.body:
        raise Refused(where + ": events come in through a hook: declare it")
    return spec


def connection_body(spec, where):
    """the Connection node's body, checked against broker.v1's sealed schema"""
    body = dict({"kind": "Connection"}, **spec.body)
    why = check_connection(body)
    if why:
        raise Refused("%s: broker.v1 refuses this Connection: %s" % (where, why))
    return body


@functools.cache
def connection_validator(jsonschema):
    """broker.v1's check of a Connection, read once a run"""
    with open(SCHEMA, encoding="utf-8") as f:
        schema = json.load(f)
    return jsonschema.Draft202012Validator({"$defs": schema["$defs"], "$ref": "#/$defs/connection"})


def check_connection(body):
    """None when body fits broker.v1 $defs/connection and the broker's two further rules of oauth2, else why. The core has no checker
    of its own for it (automations.py: the connection declarations live in the broker), so the sealed schema is read as it is."""
    try:
        import jsonschema
    except ImportError:
        return "jsonschema is not installed here, so the Connection cannot be checked: python3 -m pip install jsonschema==4.26.0"
    validator = connection_validator(jsonschema)
    errors = sorted(validator.iter_errors(body), key=lambda e: list(e.absolute_path))
    if errors:
        first = errors[0]
        return "%s: %s" % ("/".join(map(str, first.absolute_path)) or "body", first.message[:200])
    return oauth2_why(body)


def oauth2_why(body):
    """None, or what breaks the two rules of credential.oauth2 the broker holds beyond the schema (broker.v1 README): an authorize
    parameter is no cookie or session name, and the call that names the grant's owner is one of the same body's GET calls, a plain
    answer, with no {name} in its path"""
    o = (body.get("credential") or {}).get("oauth2")
    if not isinstance(o, dict):
        return None
    for name in o.get("params") or {}:
        if NO_COOKIE.search(name) or NOTIFY.fullmatch(name):
            return "credential/oauth2/params/%s: no cookie or session name, and none that sends a notice" % name
    call = (body.get("calls") or {}).get((o.get("account") or {}).get("call"))
    if not (isinstance(call, dict) and call.get("method") == "GET" and not call.get("stream") and call.get("answer") != "bytes"
            and not PLACE.search(call.get("path") or "")):
        return "credential/oauth2/account/call: one of this Connection's GET calls, a plain answer, with no {name} in its path"
    return None


def hook_connection(body):
    """(is it set off by a fact of a Connection, its hook or another, and the Connection its when pins by name or None)"""
    trigger = body.get("trigger", {})
    if not (trigger.get("on") == "fact" and trigger.get("kind") == "Connection"):
        return False, None                             # any fact of a Connection sets it off, so the core files the Connection in its scope
    pinned = [l.get("value") for l in leaves(body.get("when")) if l.get("path") == "fact.connection" and l.get("op") == "eq"]
    return True, (pinned[0] if len(pinned) == 1 and isinstance(pinned[0], str) else None)


def add_connections(packages, package, parts, runs):
    """Each Connection, filed in the package's own collections its hook feeds. Returns {its name: the event kinds it keeps}, and what
    each is expected to do, for health."""
    connections, expects, providers = {}, [], {}
    own_collections = {collection_ref(packages, package, n) for n, (word, _) in package.vocab.items() if word == "Collection"}
    for class_name, spec in package.connections.items():
        body = connection_body(spec, "%s.%s" % (package.dir, class_name))
        provider = (body.get("credential") or {}).get("provider")
        if provider in providers:
            raise Refused("%s.%s: credential provider %r is %s's already: the broker runs one Connection a provider"
                          % (package.dir, class_name, provider, providers[provider]))
        if provider:
            providers[provider] = class_name
        filed = sorted({b["scope"] for _, b, _ in runs.bodies if isinstance(b["scope"], str) and hook_connection(b) == (True, body["name"])
                        and (b["scope"].startswith("@seed:collection:%s/" % package.dir) or b["scope"] in own_collections)})
        # filed in the own scopes it triggers: the package's own collections, or one it adopts at the running brain's key.
        # Seen by no one else: the events the broker takes land as facts on this record, and whoever sees a record reads its facts
        if body.get("auth") in BROKER_RUNS or provider:   # and, run on the broker's own key, on none (a keyless, "public" pin) or on
            filed.append(BROKER_READS)                    # a person's grant it keeps (credential): where the broker reads what it runs
        # a Connection with a hook: the broker writes each kept event as a fact on it, and the core adds a fact only for whoever may
        # change the record, so the broker holds change there; with none, every event is refused and goes stuck
        change = ("@seed:operator:group", BROKER) if isinstance(body.get("hook"), dict) else ("@seed:operator:group",)
        add(parts, "connections/%s.json" % body["name"], body, seed(connection_key(body["name"]), 30, see=(), change=change, inside=filed))
        connections[body["name"]] = spec.events
        expects.append({"what": "connection", "name": body["name"], "every": spec.interval, "tier": spec.tier})
    return connections, expects
