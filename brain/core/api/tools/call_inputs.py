"""What a declared tool's inputs become in its steps: placeholders filled ($in, $open, $own, $account, the clock), steps that
name what was not sent left out, and the inputs checked against the tool's schema."""

import re

from core.api.language import clock
from core.api.language import forms
from core.api.limits import budget
from core.api.records import keys
from core.api.request import errors
from core.api.request import transaction
from core.api.tools import needs_above
from core.api.tools import problems
from core.api.tools import reads


def is_placeholder(value):
    """{"$in": ...}, {"$open": ...}, {"$account": ...} or {"$own": ...}: a value the call fills, so it cannot be checked when the
    tool is written"""
    return isinstance(value, dict) and len(value) == 1 and next(iter(value)) in ("$in", "$open", "$account", "$own")


def leave_out_unsent(calls, args, names, required):
    """A read step's value that is only an optional input the call did not send is left out of the step, so the read uses its
    own default (find with no where, stream with no cursor). Only for read tools and only a whole step value: in a write every
    input its steps name must be sent, and a read never gets wider than the caller's own rights either way."""
    def unsent(value):
        return (isinstance(value, dict) and set(value) == {"$in"} and value["$in"] in names
                and value["$in"] not in args and value["$in"] not in required)
    return [{key: value for key, value in step.items() if not unsent(value)} if isinstance(step, dict) else step for step in calls]


def open_names_in(value):
    """The names used in {"$open": name} placeholders, at any depth."""
    if isinstance(value, dict):
        if set(value) == {"$open"}:
            return [value["$open"]]
        return [name for inner in value.values() for name in open_names_in(inner)]
    if isinstance(value, list):
        return [name for inner in value for name in open_names_in(inner)]
    return []


def uses_open(calls):
    return bool(open_names_in(calls))


def is_clock(value):
    """a clock value, exactly: an object whose now is "time" and whose other fields are only plus_minutes and
    plus_days (clock.NOW_KEYS). Any other object, one with a now field among them (a Type's field named now, an edit's
    set {"now": {"$in": ...}}), is plain data and is walked as such"""
    return isinstance(value, dict) and value.get("now") == "time" and set(value) <= set(clock.NOW_KEYS)


def nows_in(value):
    """every clock value (is_clock) in value, at any depth; not looked into further, nor into a placeholder. The one walk both the
    write check (problems.tool_step_problems) and the run (fill_now) use, so the two agree"""
    if is_clock(value):
        return [value]
    if isinstance(value, dict):
        if any(k in problems.PLACEHOLDERS for k in value):
            return []
        return [x for v in value.values() for x in nows_in(v)]
    if isinstance(value, list):
        return [x for v in value for x in nows_in(v)]
    return []


def fill_now(steps):
    """Put the time into every clock value (is_clock): {"now": "time"}, with plus_minutes or plus_days N whole minutes or days
    ahead, this server's own clock when the tool runs, RFC 3339 UTC to the second (clock.now_time), at most the Limits
    record's now_plus_minutes and now_plus_days. Runs on the tool's own steps before the caller's inputs are put in, so a
    {"now": ...} a caller sends is data, not the clock. A value that cannot be given a time (a malformed one, above a top, or
    past what now_time reaches when a top was raised that far) is 400, nothing written; it is not written as null. A tool with
    no clock value reads no limit."""
    found = nows_in(steps)
    if not found:
        return steps
    lim = {name: budget.limit(name) for name in ("now_plus_days", "now_plus_minutes")}
    for x in found:
        try:
            clock.check_now(x, "a now value")
        except forms.Bad as e:
            raise errors.Fail(400, str(e)) from e
        why = clock.now_too_far(x, lim)
        if why:
            raise errors.Fail(400, why)
        if clock.now_time(x) is None:
            raise errors.Fail(400, "a now value reaches at most 366 days ahead (plus_days 366, plus_minutes 527040)")

    def put(value):
        if is_clock(value):
            return clock.now_time(value)
        if isinstance(value, dict):
            if any(k in problems.PLACEHOLDERS for k in value):
                return value
            return {key: put(v) for key, v in value.items()}
        if isinstance(value, list):
            return [put(v) for v in value]
        return value
    return put(steps)


def fill_open(steps, open_node):
    """Put the open node's id and rev into the {"$open": "id"} and {"$open": "rev"} placeholders. Runs before the
    caller's inputs are put in, so an input can never become a placeholder."""
    if isinstance(steps, dict):
        if set(steps) == {"$open"}:
            name = steps["$open"]
            if name == "id":
                return open_node.id
            if name == "rev":
                return open_node.rev
            # problems_in_tool refuses such a tool when it is written; this is the same refusal at call time
            raise errors.Fail(400, "$open names id or rev, not %r" % (name,))
        return {key: fill_open(value, open_node) for key, value in steps.items()}
    if isinstance(steps, list):
        return [fill_open(value, open_node) for value in steps]
    return steps


TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "object": dict, "array": list}



PATTERN_MAX_LEN = 1000                          # a value a pattern is run on is at most this long (its property's maxLength)
REPEATED_GROUP = re.compile(r"\)(?:[*+]|\{)")    # a group repeated: only `?` may follow a group
UNBOUNDED = re.compile(r"(?<!\\)(?:[*+]|\{\d+,\})")  # a repeat with no upper end
BACKREF = re.compile(r"\\[1-9]|\(\?P=")
SHORT = 100                                     # two or more unbounded repeats run only on a value this long at most


def pattern_refusal(p):
    """why a tool's pattern is not run on a caller's input, else None. Python's re takes no time limit, so the run is bounded by the
    pattern's form and the value's length: no repeated group (where overlapping branches would backtrack without end), no back
    reference, and with two or more unbounded repeats a value of at most SHORT characters"""
    pat = p["pattern"]
    if not (isinstance(p.get("maxLength"), int) and p["maxLength"] <= PATTERN_MAX_LEN):
        return "needs a maxLength of at most %d" % PATTERN_MAX_LEN
    if REPEATED_GROUP.search(pat): return "repeats a group (only ? may follow a group)"
    if BACKREF.search(pat): return "refers back to a group"
    if len(UNBOUNDED.findall(pat)) > 1 and p["maxLength"] > SHORT:
        return "has more than one unbounded repeat: needs a maxLength of at most %d" % SHORT
    return None


def check(sch, args):
    """the small part of JSON Schema a tool's inputs need: object, required, properties' types, additionalProperties false, and
    the bounds a declared tool's Field states"""
    if not isinstance(args, dict): raise errors.Fail(400, "arguments must be an object")
    props = sch.get("properties", {})
    need = [k for k in sch.get("required", []) if k not in args]
    if need: raise errors.Fail(400, "missing input %r: this tool needs %s" % (need[0], ", ".join(map(repr, sch.get("required", [])))))
    for k, v in args.items():
        if k not in props:
            if sch.get("additionalProperties") is False: raise errors.Fail(400, "unknown input %r" % k)
            continue
        check_value(props[k], v, "input %r" % k)


def check_value(p, v, what):
    """one value against its property: type, enum, maxLength and pattern of a string, maximum/minimum of a number,
    maxItems and items of a list. A null passes the bounds: whether it may be sent is the type's matter"""
    ty = p.get("type")
    tys = ty if isinstance(ty, list) else [ty] if ty else []
    if tys and not any(isinstance(v, TYPES[x]) and not (x in ("integer", "number") and isinstance(v, bool)) for x in tys if x in TYPES):
        raise errors.Fail(400, "%s is not %s" % (what, "/".join(tys)))
    if "enum" in p and v not in p["enum"]: raise errors.Fail(400, "%s is not one of %s" % (what, p["enum"]))
    if isinstance(v, str):
        if isinstance(p.get("maxLength"), int) and len(v) > p["maxLength"]:
            raise errors.Fail(400, "%s is %d characters, more than its max %d" % (what, len(v), p["maxLength"]), reason="too_long")
        if isinstance(p.get("pattern"), str):
            if pattern_refusal(p): raise errors.Fail(400, "%s: the tool's pattern %s" % (what, pattern_refusal(p)), reason="refused")
            try: rx = re.compile(p["pattern"])
            except re.error as e: raise errors.Fail(400, "%s: the tool's pattern does not compile" % what) from e
            if not rx.search(v): raise errors.Fail(400, "%s does not match %s" % (what, p["pattern"]))
    elif isinstance(v, (int, float)) and not isinstance(v, bool):
        if isinstance(p.get("maximum"), (int, float)) and v > p["maximum"]:
            raise errors.Fail(400, "%s is %s, more than its maximum %s" % (what, v, p["maximum"]))
        if isinstance(p.get("minimum"), (int, float)) and v < p["minimum"]:
            raise errors.Fail(400, "%s is %s, less than its minimum %s" % (what, v, p["minimum"]))
    elif isinstance(v, list):
        if isinstance(p.get("maxItems"), int) and len(v) > p["maxItems"]:
            raise errors.Fail(400, "%s has %d items, more than its max %d" % (what, len(v), p["maxItems"]))
        if isinstance(p.get("items"), dict):
            for i, x in enumerate(v): check_value(p["items"], x, "%s item %d" % (what, i))


OWN_KEY = keys.KEY_NAME   # a key in the caller's own group's key space: [a-z][a-z0-9_-]{0,63}


def own_keyed(me, name):
    """{"$account": "<name>"} in a declared tool's calls: the caller's OWN node at key <name> in the key space of its own group
    (the one sign-in writes at the caller's key), worked out here from the caller's identity alone; never an id the caller sends.
    400 when the author's name is not such a key; 403 when the caller has none there it may see (no such group, or no node at
    that key). -> its id"""
    if not (isinstance(name, str) and OWN_KEY.fullmatch(name)): raise errors.Fail(400, "$account names a key: [a-z][a-z0-9_-]{0,63}")
    me = str(me)
    group = keys.key_id(me, "account-group:" + me)
    coll = keys.space_key_id(group, name)
    if not (transaction.may_see(me, group) and transaction.may_see(me, coll)):
        raise errors.Fail(403, "the caller has no node of its own at %s" % name, reason="no_account")
    return coll


def own_tool_node(me, tool_id, name):
    """{"$own": "<key>"} in a declared tool's calls: the CALLER's own node this tool keyed at <key>, the node a keyed create of
    this tool writes for the caller: key "tool:<this Tool's id>:<key>" in the caller's own key space (no space), so its id is
    core_key_id(key) as the caller (keys.key_id(me, key)). Worked out from the caller and the tool
    alone, not from what the caller sends: another person's node, or a node another tool keyed, has another id. 400 when
    <key> is not a key name; 404 when the caller has no such node it may see (no create). -> its id"""
    if not (isinstance(name, str) and OWN_KEY.fullmatch(name)): raise errors.Fail(400, "$own names a key: [a-z][a-z0-9_-]{0,63}")
    nid = keys.key_id(str(me), "tool:%s:%s" % (tool_id, name))
    if not transaction.may_see(str(me), nid):
        raise errors.Fail(404, "the caller has no node of its own at this tool's key", reason="not_found")
    return nid


def fill(x, args, names, own=None, own_tool=None):
    """the caller's inputs into {"$in": name}; own(name) into the author's {"$account": name}, the caller's own node (own_keyed);
    own_tool(name) into the author's {"$own": name}, the caller's own node this tool keyed (own_tool_node).
    A value the caller sent is put in as sent and never filled again: that placeholder is the author's, never the caller's."""
    if isinstance(x, dict):
        if set(x) == {"$account"}:
            if own is None: raise errors.Fail(400, "$account is filled only when a declared tool runs")
            return own(x["$account"])
        if set(x) == {"$own"}:
            if own_tool is None: raise errors.Fail(400, "$own is filled only when a declared tool runs")
            return own_tool(x["$own"])
        if set(x) == {"$in"}:
            n = x["$in"]
            if n not in names: raise errors.Fail(400, "the tool's calls name an input it does not declare: %r" % n)
            if n not in args: raise errors.Fail(400, "missing input %r" % n)
            return args[n]
        return {k: fill(v, args, names, own, own_tool) for k, v in x.items()}
    if isinstance(x, list): return [fill(v, args, names, own, own_tool) for v in x]
    return x
