"""A value in a step: a literal, a copy from the trigger, a path, a key.

Nothing here runs anything a node holds: it reads data and answers data. The is_* functions say which form a value has; value() works any
of them out against a run's context, (ok, value), ok False when it is absent; key_value() does so for a key; bind_new() fixes a step's
new ids. The forms are those of shared/contracts/automation.v1 and shared/contracts/mapping.v1, checked by language/check.py."""

import datetime
import re

from core.api.language import check
from core.api.language import clock
from core.api.language import convert
from core.api.language import forms
from core.api.language import mapping
from core.api.language.ops import core
from core.api.language.ops import shape
from core.api.language import paths

TIMES = tuple(10 ** i for i in range(1, 10))  # a multiplied copy: a whole number times 10..10^9, exactly


def copied_source(x):
    """the fact source a write_fact.source copy may set: x when it is a string of one SOURCE_PREFIXES prefix then SOURCE_TAIL, whole;
    else None (the step is refused: fail closed)"""
    if not isinstance(x, str): return None
    for p in check.SOURCE_PREFIXES:
        if x.startswith(p) and check.SOURCE_TAIL.fullmatch(x[len(p):]): return x
    return None


def is_copy(x): return isinstance(x, dict) and "copy" in x


def is_times(x): return isinstance(x, dict) and set(x) == {"copy", "times"}


MULTIPLIED_KEYS = ("copy", "by", "times", "per")


def is_multiplied(x):
    """copies multiplied: {copy, by: [paths], times?, per?} -> the whole number at copy, times each whole number at by,
    times 10^k, floor-divided by per: exact whole numbers only"""
    return isinstance(x, dict) and "copy" in x and ("by" in x or "per" in x) and set(x) <= set(MULTIPLIED_KEYS)


def is_new(x): return isinstance(x, dict) and "new" in x


def is_as(x): return isinstance(x, dict) and {"copy", "as"} <= set(x) <= {"copy", "as", "hosts", "path_prefix"} and x.get("as") in convert.CONVERT


def is_keyed(x): return isinstance(x, dict) and set(x) in ({"key", "space", "prefix"}, {"key", "space", "prefix", "via"}, {"key", "space", "prefix", "via", "by"})


def bind_new(st, ns, item, i):
    """a step with every {new: "uuid"} replaced by a uuid5 of (the work item, the step index i, the value's own path in the step, e.g.
    args.channel_id); a {new, name} by a uuid5 of (the item, the name), so one id is the same in every step of the item that names it.
    The item and the step are the same on a retry, so a retry reuses the id and writes nothing twice. A step with none is returned as it is."""
    import uuid
    def go(x, path):
        if is_new(x) and set(x) <= {"new", "name"} and x.get("new") == "uuid":
            seed = "%s/new/%s" % (item, x["name"]) if "name" in x else "%s/%d/new/%s" % (item, i, path)
            return str(uuid.uuid5(ns, seed))
        if isinstance(x, dict): return {k: go(v, path + "." + k if path else k) for k, v in x.items()}
        if isinstance(x, list): return [go(v, "%s.%d" % (path, n)) for n, v in enumerate(x)]
        return x
    return go(st, "")


def each_items(answer, each):
    """the list a mapping's `each` names: the path before [*], or the answer itself for a bare [*] (its root is the array)"""
    head = each[:-3]
    return answer if head == "" else paths.walk(answer, head)


def at_path(path, ctx):
    root, _, rest = path.partition(".")
    return paths.walk(ctx.get(root), rest) if ctx.get(root) is not None else paths.MISSING


def whole(x):
    """a whole number from a JSON integer or a string of decimal digits (an optional leading minus), else None"""
    if forms.is_int(x): return x
    if isinstance(x, str) and re.fullmatch(r"-?[0-9]{1,18}", x): return int(x)
    return None


def value(v, ctx, cursor=paths.MISSING):
    """(ok, value): a literal as it is; {"copy": path} copied (ok False when absent); {"copy": "cursor"} the kept cursor;
    {"copy": path, "times": 10^k} the whole number there times 10^k (ok False when absent or not a whole number);
    {"copy": path, "by": [paths], "times"?, "per"?} the whole numbers there multiplied, times 10^k, floor-divided by per;
    {"op": name, "args": [values]} an op tree (language/ops), its args read by this same function, a get as a copy"""
    if shape.is_op(v): return core.run(v, lambda a: value(a, ctx, cursor), lambda p: at_path(p, ctx), clock.clock_of(ctx))
    if v == {"copy": "cursor"}: return (cursor is not paths.MISSING, None if cursor is paths.MISSING else cursor)
    if is_times(v): return mapping.value_times(v, ctx)
    if is_multiplied(v): return mapping.value_multiplied(v, ctx)
    if v == {"copy": "node"}: return (bool(ctx.get("node")), ctx.get("node"))
    if clock.is_now(v) and v.get("now") == "time" and set(v) <= set(clock.NOW_KEYS): return mapping.value_now(v, ctx)
    if is_as(v): return mapping.value_as(v, ctx)
    if is_copy(v):
        x = at_path(v["copy"], ctx)
        return (x is not paths.MISSING, None if x is paths.MISSING else x)
    return True, v


def key_value(k, ctx):
    """(ok, key) for a create's, a map step's or a snapshot's own key: a copy or an op tree is read, anything else is the literal it is.
    The checker takes only a literal or a copy there; an op tree that reached a key anyway is still evaluated, never used as an object"""
    if clock.is_period(k): return clock.period_key(k, ctx)  # the slot's start, from the work item, not the clock
    return value(k, ctx) if is_copy(k) or shape.is_op(k) else (True, k)


def fingerprint_value(v, ctx):
    """what a chain fingerprint compares for an op tree that reads the clock: the tree computed on a fixed clock (1970), so its data
    part still counts (a changed copy is a new write) and the time it was run does not"""
    epoch = datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc)
    def leaf(a):                  # a {now} arg reads the same fixed clock
        if not clock.is_now(a): return value(a, ctx)
        if clock.now_time(a) is None: return (False, None)
        t = epoch + datetime.timedelta(days=a.get("plus_days", 0), minutes=a.get("plus_minutes", 0))
        return True, t.strftime("%Y-%m-%dT%H:%M:%SZ")
    return core.run(v, leaf, lambda p: at_path(p, ctx), epoch)


def last_value(m, answer):
    """next.last: the piece's last item's value at `last` (a non-empty text, or a whole number as text), or None. With resume it
    is also the place kept at the end of the list (a running cursor): the next slot goes on after it, not from the first"""
    lst = each_items(answer, m["each"]) if m.get("each") else paths.MISSING
    if not isinstance(lst, list) or not lst: return None
    t = paths.walk(lst[-1], m["next"]["last"]) if isinstance(lst[-1], dict) else paths.MISSING
    if forms.is_int(t): t = str(t)
    return t if isinstance(t, str) and 0 < len(t) <= 2048 else None
