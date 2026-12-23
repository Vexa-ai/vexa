"""pkg.connections · a Connection: an outside service a package declares, reached only through the broker.

A Connection class holds literal lines. Its body is broker.v1's `connection` (core/contracts/broker.v1): name, host, auth,
key_header, headers, grant_days, sign_in, hook and calls, and it is checked against that sealed schema at build, so a package cannot ship
a Connection the broker refuses. Two lines are Base's and never go into that body, whose every object is closed:

    interval   seconds: how often it is expected to answer (health); kept on the package's Installed record
    events     the event kinds its webhooks keep, read at fact.body.event_type; each needs an Automation that maps it
    tier       public or private: who may see what is read from it (spec §3, source tiers); undeclared, it is private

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
import json
import os
from dataclasses import dataclass, field

from .load import Refused, is_docstring, literal
from .corepath import core_path

BODY = ("name", "host", "auth", "key_header", "headers", "grant_days", "sign_in", "hook", "calls")
BASE_LINES = ("interval", "events", "tier")
TIERS = ("public", "private")
DEFAULT_TIER = "private"           # a source with no declared tier is private
EVENT_PATH = "fact.body.event_type"        # where an event kind is read, as the broker's own connect event carries it
SCHEMA = core_path("contracts", "broker.v1", "broker.schema.json")   # brain/core when materialised, else the repo's core/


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


def check_connection(body):
    """None when body fits broker.v1 $defs/connection, else why. The core has no checker of its own for it (automations.py: the
    connection declarations live in the broker), so the sealed schema is read as it is."""
    try:
        import jsonschema
    except ImportError:
        return "jsonschema is not installed here, so the Connection cannot be checked"
    schema = json.load(open(SCHEMA))
    validator = jsonschema.Draft202012Validator({"$defs": schema["$defs"], "$ref": "#/$defs/connection"})
    errors = sorted(validator.iter_errors(body), key=lambda e: list(e.absolute_path))
    if not errors:
        return None
    first = errors[0]
    return "%s: %s" % ("/".join(map(str, first.absolute_path)) or "body", first.message[:200])
