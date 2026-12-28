"""A record keyed by a tool call's own inputs."""

import hashlib
import json
import os
import re
import uuid

from core.api.request import errors
from core.api.request import transaction
from core.api.tools import session

# ── A create keyed by the call's inputs: key {"args": [...]} and/or {"field": {"arg": ..., "path": ...}} ─────────────────────
INPUT_KEY_FIELDS = ("args", "field")
TOOL_SCHEMA = os.path.normpath(os.path.dirname(os.path.abspath(__file__)) + "/../../../shared/contracts/language.v2/tool.schema.json")


def input_key_path_pattern():
    """a key of inputs' field path, as language.v2 writes it (its create step's key.field.path pattern): the one source"""
    with open(TOOL_SCHEMA, encoding="utf-8") as f:
        create = json.load(f)["$defs"]["create"]
    return create["then"]["properties"]["key"]["properties"]["field"]["properties"]["path"]["pattern"]


INPUT_KEY_PATH = re.compile(input_key_path_pattern())   # a field of the record, dotted; matched whole (fullmatch)
ID_TEXT = re.compile(r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}")   # a record's id as text
INPUT_KEY_WORD = "keyed by inputs"                  # in each of its problems, so own_step_problems keeps them at run time


def is_input_key(key):
    """a create's key that names inputs ({"args": ...} and/or {"field": ...}) rather than a fixed text (language.v2, tool)"""
    return isinstance(key, dict) and any(name in key for name in INPUT_KEY_FIELDS)


def input_key_problems(number, op, step):
    """the shape of an input key, as the create step of language.v2 says: only on a create (op node), with no
    id, space or existing (it is always the caller's own key space, and a repeat writes nothing); args a non-empty list of
    distinct non-empty names; field {arg, path} exactly, path a field name or a dotted path. Which names the tool declares is
    problems_in_tool's (input_key_name_problems), and the run's."""
    key, out = step["key"], []
    say = lambda why: out.append("step %d: %s: %s" % (number, INPUT_KEY_WORD, why))
    if op != "node":
        say("a key of inputs is only on a create (op node)")
    for f in ("id", "space"):
        if step.get(f) is not None:
            say("no %s: it is the caller's own key space" % f)
    if "existing" in step:
        say("no existing: a repeat answers the record and writes nothing")
    if set(key) - set(INPUT_KEY_FIELDS):
        say("a key of inputs has only args and field")
    if "args" in key and not input_key_args_fit(key["args"]):
        say("args is a list of distinct input names")
    if "field" in key and not input_key_field_fits(key["field"]):
        say("field is {arg: <an input naming a record>, path: <a field of it>}")
    return out


def input_key_args_fit(names):
    """args: a non-empty list of distinct non-empty texts"""
    return isinstance(names, list) and bool(names) and all(isinstance(n, str) and n for n in names) and len(set(names)) == len(names)


def input_key_field_fits(field):
    """field: exactly {arg, path}, arg a non-empty text, path a field name or a dotted path (INPUT_KEY_PATH)"""
    if not (isinstance(field, dict) and set(field) == {"arg", "path"}):
        return False
    return isinstance(field["arg"], str) and bool(field["arg"]) and isinstance(field["path"], str) and bool(INPUT_KEY_PATH.fullmatch(field["path"]))


def input_key_name_problems(tool):
    """each name an input key reads is an input the tool declares; field's arg is a string input (a record's id)"""
    properties = (tool.get("input_schema") or {}).get("properties") or {}
    out = []
    for number, step in enumerate(tool.get("calls") if isinstance(tool.get("calls"), list) else []):
        key = step.get("key") if isinstance(step, dict) else None
        if not is_input_key(key):
            continue
        for name in key.get("args") if isinstance(key.get("args"), list) else []:
            if name not in properties:
                out.append("step %d: %s: args names %r, which is not one of the tool's inputs" % (number, INPUT_KEY_WORD, name))
        field = key.get("field")
        arg = field.get("arg") if isinstance(field, dict) else None
        if isinstance(field, dict) and not (arg in properties and isinstance(properties[arg], dict)
                                            and properties[arg].get("type") in (None, "string")):
            out.append("step %d: %s: field's arg %r is not a string input naming a record" % (number, INPUT_KEY_WORD, arg))
    return out


def input_key_value(value):
    """an args value as it goes into the key: a record's id (8-4-4-4-12 hex, any case) as the core writes ids (lowercase), so
    the same record named in either case is one key; any other value byte for byte as sent"""
    return str(uuid.UUID(value)) if isinstance(value, str) and ID_TEXT.fullmatch(value) else value


def input_key_text(tool_id, read):
    """the key text of a create keyed by inputs: "tool:<tool id>:" + the hex sha256 of the canonical JSON (keys sorted, no spaces,
    non-ASCII as \\uXXXX escapes) of {"args": [the named inputs' values, in the order named; one not sent is null; an id lowercase
    (input_key_value)], "field": <the value read>},
    with only those of the two the key names. read: {"args": [...]} and/or {"field": value}. In the caller's own key space, so its
    id is key_id(caller, that text): another caller's is another record, and a caller's text is not the key."""
    text = json.dumps(read, sort_keys=True, separators=(",", ":"), ensure_ascii=True)   # ASCII: \uXXXX escapes, so any text the
    # caller sends (a lone surrogate too) has one stable key and always encodes
    return "tool:%s:%s" % (tool_id, hashlib.sha256(text.encode("utf-8")).hexdigest())


def _body(me, node_id):
    """the body of node_id as the caller reads it: None when the caller may not see it (or there is none), {} when it is no JSON object"""
    with transaction.tx(me) as c:
        got = c.execute(session.OPEN_NODE, (node_id,)).fetchone()
    if not got:
        return None
    if not isinstance(got[2], str):
        return got[2] if isinstance(got[2], dict) else {}
    try:
        body = json.loads(got[2]) if got[2].lstrip().startswith("{") else {}
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def field_value(me, node_id, path):
    """(visible, found, value): the field at <path> (dotted) of the record node_id, read as the caller; visible False when the caller
    may not see it (or there is none), found False when the record has no such field"""
    value = _body(me, node_id)
    if value is None:
        return False, False, None
    for name in path.split("."):
        if not (isinstance(value, dict) and name in value):
            return True, False, None
        value = value[name]
    return True, True, value


def field_of(me, node_id, field):
    """the id one field of a record names, as the caller reads it, or None (no such field, not an id, or a record it may not see)"""
    value = (_body(me, node_id) or {}).get(field)
    try:
        return str(transaction.U(value, field)) if isinstance(value, str) else None
    except errors.Fail:
        return None
