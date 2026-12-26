"""A Mapping: another service's answer turned into records."""
import ast

from pkg.read import Refused, is_docstring
from .automation import AutomationSpec, Reader, check, key, leaves
from .connection import EVENT_PATH
from .names import hyphenated, names_in
from .part import BROKER, add, seed


def read_mapping_class(classdef, word, package, where):
    package.mappings[classdef.name] = read_mapping(classdef, where)


MAPPING_LINES = ("each", "key", "cursor", "node", "fields", "as_", "max_items", "next", "per_person", "carry", "links", "write", "rules")


def read_mapping(classdef, where):
    spec = AutomationSpec(classdef.name, "", where=where)
    for line in classdef.body:
        line_where = "%s line %d" % (where, line.lineno)
        if is_docstring(line):
            spec.doc = " ".join(line.value.value.split())
            continue
        if not (isinstance(line, ast.Assign) and len(line.targets) == 1 and isinstance(line.targets[0], ast.Name)):
            raise Refused(line_where + ": a Mapping holds a docstring and `name = ...` lines")
        name = line.targets[0].id
        if name not in MAPPING_LINES:
            raise Refused("%s: a Mapping holds %s" % (line_where, ", ".join(MAPPING_LINES)))
        spec.lines[name] = line.value
    for need in ("key", "node", "fields"):
        if need not in spec.lines:
            raise Refused("%s: a Mapping needs %s" % (where, need))
    return spec


def mapping_body(spec, name, title, run_as=None):
    """a Mapping spec -> its mapping.v1 body. run_as: the identity the package's automations run as, for own_identity() in a
    map step's mapping (an account node.in's hop `by`, mapping.v1)"""
    reader = Reader(name, spec.where, run_as)
    body = {"kind": "Mapping", "name": title}
    for line, value in spec.lines.items():
        body[key(line)] = reader.value(value)
    why = check(body, "mapping")
    if why:
        raise Refused("%s: the core refuses this mapping: %s" % (spec.where, why))
    return body


def maps_events(body, connection):
    """the event kinds an automation turns into records for one connection: a hook trigger, with a when that names the
    connection and the event kinds"""
    trigger = body.get("trigger", {})
    if not (trigger.get("on") == "fact" and trigger.get("kind") == "Connection" and trigger.get("fact_kind") == "hook"):
        return set()
    found = leaves(body.get("when"))
    if not any(l.get("path") == "fact.connection" and l.get("op") == "eq" and l.get("value") == connection for l in found):
        return set()
    events = set()
    for leaf in found:
        if leaf.get("path") != EVENT_PATH:
            continue
        if leaf.get("op") == "eq":
            events.add(leaf.get("value"))
        elif leaf.get("op") == "in" and isinstance(leaf.get("value"), list):
            events.update(leaf["value"])
    return events


def unmapped(connections, bodies):
    """{connection name: [kept event kinds no automation maps]}"""
    out = {}
    for name, events in connections.items():
        mapped = set().union(*[maps_events(body, name) for body in bodies]) if bodies else set()
        missing = [e for e in events if e not in mapped]
        if missing:
            out[name] = missing
    return out


def add_mappings(packages, package, parts, runs):
    """Each Mapping, seen by the broker only where a step asks for it on the broker's own key. Returns {its seed: its body}."""
    name = names_in(packages, package)
    mapped = {}
    for class_name, spec in package.mappings.items():
        slug = hyphenated(class_name)
        mapping_key = "mapping:%s/%s" % (package.dir, slug)
        mapped["@seed:" + mapping_key] = mapping_body(spec, name, class_name, runs.run_as)
        add(parts, "mappings/%s.json" % slug, mapped["@seed:" + mapping_key],
            seed(mapping_key, 29, see=(BROKER,) if mapping_key in runs.broker_sees else ()))
    return mapped


def check_mapped(package, connections, runs):
    """Refused: an event kind a Connection keeps that no automation maps."""
    missing = unmapped(connections, [b for _, b, _ in runs.bodies])
    if missing:
        raise Refused("%s: kept event kinds no automation maps: %s" % (package.dir, "; ".join(
            "%s: %s" % (c, ", ".join(e)) for c, e in sorted(missing.items()))))
