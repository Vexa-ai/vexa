"""Values a declared tool computes in its edit step.
An edit step of a declared Tool (shared/contracts/toolstep.v1) may compute what it writes and what it checks from the record it edits:

  * a computed value is an op tree, {"op": <name>, "args": [...]}, with the op set, the node and depth guard and the cost limit at run
    time of an automation's value (language/ops), or a field leaf {"$field": "<name>"};
  * {"$field": "<name>"} reads one top-level field of the EDIT TARGET's own body: the record the step edits, at the revision the edit
    names, read in the edit's own transaction (records/operations.py op_edit) before any entry of the edit applies. A field the body
    lacks reads null. Only a plain field name: no dotted path, no link, no other record, no hop;
  * the places a computed value may stand: a value of the edit's `set`, and a patch entry's `set` or `is`; and a guard, a patch
    entry {"check": <computed>, "say": "<words>"}: the edit is refused (409 guard_failed) unless the check computes exactly true. The
    refusal says the declared words, or a fixed text naming the guard by its place; a field's value is not in it;
  * the caller's inputs ({"$in": ...}), the open node's id and rev ({"$open": ...}) and the clock ({"now": "time"}) stand in a tree
    as anywhere in a step; a value the caller sends is data in the tree, not ops (bind wraps it as a Lit);
  * $field anywhere else (another op, a create's body, a nested object of a set value, a link) is refused when the Tool is written.

Only a declared tool's call computes: tools/call.py binds each computed place to a Computed object before the inputs are filled, and
op_edit resolves them (resolved) against the body it read at the edit's revision. A Computed object is this process's own: no JSON a
caller sends is one, so the batch door writes an op-shaped value as data.

  step_problems(number, step) -> [why]   what a step may not say about computed values (tools/problems.py)
  computes(step) -> bool                 the step carries a computed value
  bind(calls, fill) -> calls             each computed place of an edit step as a Computed object (fill: the inputs' filler)
  carries(a) -> bool                     an edit op carries a Computed object
  resolved(a, raw, fail) -> a            the edit op with each Computed worked out against raw (the body text at the edit's rev)"""

import json
import re

from core.api.language import forms
from core.api.language.ops import bounds
from core.api.language.ops import core
from core.api.language.ops import shape
from core.api.language import paths

FIELD = "$field"
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}\Z")       # one top-level field of the target: no dot, so no path and no hop
SAY_TOP = 200                                              # a guard's declared words, at most this many characters
PLACES = ("set", "is", "check")                            # the patch entry fields a computed value may fill
NO_GET = re.compile(r"(?!)")                               # get reads an automation's run: a tool's tree reads its target with $field


class Lit:
    """a literal arg of a bound tree, as filled: data, not ops, whatever its shape"""
    __slots__ = ("value",)

    def __init__(self, value): self.value = value


class Computed:
    """one computed place of an edit, bound for one call: tree (an op tree whose leaves are Lit, a scalar or a $field leaf), where (its
    place, for the refusal's words) and say (a guard's declared words, or None)"""
    __slots__ = ("tree", "where", "say")

    def __init__(self, tree, where, say=None): self.tree, self.where, self.say = tree, where, say

    def value(self, body):
        """(ok, value) against the target's parsed body"""
        def leaf(x):
            if isinstance(x, Lit): return True, x.value
            if is_field(x): return True, body.get(x[FIELD])
            return True, x
        if not shape.is_op(self.tree): return leaf(self.tree)
        return core.run(self.tree, leaf, lambda p: paths.MISSING)


def _no_constant(name):
    """NaN and Infinity are not JSON: refused, as records/operations.py patched refuses them"""
    raise ValueError("not JSON: " + name)

def is_field(x): return isinstance(x, dict) and set(x) == {FIELD}


def is_computed(x): return shape.is_op(x) or is_field(x)


# ---- When the Tool is written ----------------------------------------------------------------------------------------------

def step_problems(number, step):
    """what step <number> may not say about computed values ([] when nothing): $field only in an edit's computed places, each one
    a plain field name; each tree within the op set, its arities and its guard (language/ops/core.py check), with no get; a check entry
    is {check: <computed>, say?: <1 to 200 characters>}"""
    out, say = [], lambda why: out.append("step %d: %s" % (number, why))
    places = list(_places(step)) if step.get("op") == "edit" else []
    skip = {id(v) for _, v, _ in places}
    for x in _field_objects(step, skip):
        say("$field only as a computed value of an edit's set or guard, an object of exactly one field" if not is_field(x)
            else "$field only as a computed value of an edit's set or guard")
    for where, value, entry in places:
        why = tree_problem(value, "step %d: %s" % (number, where))
        if why: out.append(why)
        if entry is not None and "check" in entry:
            if set(entry) - {"check", "say"}: say("a check entry is {check, say}")
            if "say" in entry and not (isinstance(entry["say"], str) and 0 < len(entry["say"]) <= SAY_TOP):
                say("a check's say is 1 to %d characters" % SAY_TOP)
    for i, e in enumerate(_patch(step)):
        if isinstance(e, dict) and "check" in e and not is_computed(e["check"]):
            say("patch %d: a check is an op tree or a $field" % i)
    return out


def tree_problem(x, what):
    """why x is not a computed value a tool may carry, or None"""
    if is_field(x):
        return None if isinstance(x[FIELD], str) and NAME.match(x[FIELD]) else \
            "%s: $field names one field of the target: [A-Za-z_][A-Za-z0-9_]{0,63}, no path" % what
    if "get" in _op_names(x, 0): return "%s: get reads an automation's run; a tool reads its target with $field" % what
    try: core.check(x, what, _leaf_ok, NO_GET)
    except forms.Bad as e: return str(e)
    return None


def _op_names(x, d):
    """the op names in a tree, down to one past the guard's depth (deeper is the checker's to refuse)"""
    if not (shape.is_op(x) and isinstance(x["args"], list)) or d > bounds.DEPTH: return set()
    return {x["op"]}.union(*(_op_names(a, d + 1) for a in x["args"]))


def _leaf_ok(a, what):
    """a leaf of a tool's tree: a $field leaf, or a value with no $field inside (a placeholder, a clock value, a literal)"""
    if is_field(a):
        if not (isinstance(a[FIELD], str) and NAME.match(a[FIELD])):
            raise forms.Bad("%s: $field names one field of the target: [A-Za-z_][A-Za-z0-9_]{0,63}, no path" % what)
        return
    if any(True for _ in _field_objects(a, ())):
        raise forms.Bad("%s: $field only as an arg of its own" % what)


def _patch(step):
    p = step.get("patch")
    return p if isinstance(p, list) else []


def _places(step):
    """(where, value, entry) of every computed value in an edit step's places: set values, and patch entries' set, is and check"""
    st = step.get("set")
    for k, v in (st.items() if isinstance(st, dict) else ()):
        if is_computed(v): yield "set %s" % k, v, None
    for i, e in enumerate(_patch(step)):
        for f in PLACES:
            if isinstance(e, dict) and f in e and is_computed(e[f]): yield "patch %d %s" % (i, f), e[f], e


def _field_objects(x, skip):
    """every object with a $field key in x, at any depth, not looking inside the values whose id is in skip (the computed places)"""
    if id(x) in skip: return
    if isinstance(x, dict):
        if FIELD in x: yield x; return
        for v in x.values(): yield from _field_objects(v, skip)
    elif isinstance(x, list):
        for v in x: yield from _field_objects(v, skip)


def computes(step):
    """the step is an edit with a computed value in one of its places"""
    return isinstance(step, dict) and step.get("op") == "edit" and any(True for _ in _places(step))


# ---- When the tool runs ----------------------------------------------------------------------------------------------------

def bind(calls, fill):
    """each computed place of each edit step as a Computed object, its leaves filled by fill (the tool door's fill, with the call's inputs) and
    wrapped as Lit when a list or an object, so what the caller sends stays data; other steps as they are"""
    if not isinstance(calls, list): return calls
    return [_bind_step(s, fill) if computes(s) else s for s in calls]


def _bind_step(step, fill):
    out = dict(step)
    if isinstance(step.get("set"), dict):
        out["set"] = {k: Computed(_bound(v, fill), "set %s" % k) if is_computed(v) else v for k, v in step["set"].items()}
    if isinstance(step.get("patch"), list):
        out["patch"] = [_bind_entry(i, e, fill) for i, e in enumerate(step["patch"])]
    return out


def _bind_entry(i, e, fill):
    if not isinstance(e, dict): return e
    out = dict(e)
    for f in PLACES:
        if f in e and is_computed(e[f]):
            out[f] = Computed(_bound(e[f], fill), "patch %d %s" % (i, f), e.get("say") if f == "check" else None)
    return out


def _bound(x, fill):
    if shape.is_op(x) and isinstance(x["args"], list): return {"op": x["op"], "args": [_bound(a, fill) for a in x["args"]]}
    if is_field(x): return x
    v = fill(x)
    return Lit(v) if isinstance(v, (dict, list)) else v


def carries(a):
    """the edit op carries a Computed object (only a declared tool's call binds one)"""
    st, p = a.get("set"), a.get("patch")
    return any(isinstance(v, Computed) for v in (st.values() if isinstance(st, dict) else ())) or \
        any(isinstance(e, dict) and any(isinstance(e.get(f), Computed) for f in PLACES) for e in (p if isinstance(p, list) else ()))


def resolved(a, raw, fail):
    """the edit op a with each Computed worked out against raw, the target's body text at the edit's revision: a set value or an
    is that does not compute refuses (409 value_absent), a check that is not exactly true refuses (409 guard_failed) with its own
    words; the checks that pass leave the patch. fail(status, message, reason) raises. The refusals name places, not values."""
    try: body = json.loads(raw, parse_constant=_no_constant)
    except ValueError: body = None
    body = body if isinstance(body, dict) else {}
    out = dict(a)
    if isinstance(a.get("patch"), list):                    # the guards first, in order: a set is worked out only once they pass
        out["patch"] = [_entry(e, body, fail) for e in a["patch"]]
        out["patch"] = [e for e in out["patch"] if e is not None]
    if isinstance(a.get("set"), dict):
        out["set"] = {k: _worked(v, body, fail) for k, v in a["set"].items()}
    return out


def _worked(v, body, fail):
    if not isinstance(v, Computed): return v
    ok, got = v.value(body)
    if not ok: fail(409, "the computed value at %s does not compute: nothing written" % v.where, "value_absent")
    return got


def _entry(e, body, fail):
    if not isinstance(e, dict): return e
    c = e.get("check")
    if isinstance(c, Computed):
        ok, got = c.value(body)
        if not (ok and got is True):
            fail(409, c.say or "the guard at %s is not met: nothing written" % c.where, "guard_failed")
        return None
    return {k: _worked(v, body, fail) if k in ("set", "is") else v for k, v in e.items()}
