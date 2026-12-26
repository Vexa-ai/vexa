"""Conditions: how one is checked when it is declared, and whether it holds for a record."""

from core.api.language import check
from core.api.language import clock as language_clock
from core.api.language import compare
from core.api.language import forms
from core.api.language.ops import bounds
from core.api.language.ops import core
from core.api.language.ops import shape
from core.api.language import paths as language_paths
from core.api.language import values

WHEN_NODES = 1024   # the cost guard on a whole when (always on, as an op tree's 64): every op tree in it, at most this many nodes together


def when_nodes(when, cap=WHEN_NODES):
    """the op-tree nodes in a when, all levels, counted up to cap + 1"""
    n, todo = 0, [when]
    while todo and n <= cap:
        w = todo.pop()
        for i in next(iter(w.values())) if isinstance(w, dict) and len(w) == 1 and isinstance(next(iter(w.values())), list) else ():
            if isinstance(i, dict) and ("all" in i or "any" in i): todo.append(i)
            elif shape.is_op(i): n += shape.size(i, cap - n)
    return n


def _when(x, level, what, ops=forms.OPS):
    if level <= 1 and isinstance(x, dict) and when_nodes(x) > WHEN_NODES: raise forms.Bad("%s: its op trees have at most %d nodes together" % (what, WHEN_NODES))
    if not isinstance(x, dict) or len(x) != 1 or next(iter(x)) not in ("all", "any"): raise forms.Bad("%s is {all: [...]} or {any: [...]}" % what)
    items = next(iter(x.values()))
    if not isinstance(items, list) or not 1 <= len(items) <= forms.MAX_CONDITIONS: raise forms.Bad("%s holds 1 to %d conditions" % (what, forms.MAX_CONDITIONS))
    for i in items:
        if isinstance(i, dict) and ("all" in i or "any" in i):
            if level >= 3: raise forms.Bad("%s: a when is at most 3 levels deep" % what)
            _when(i, level + 1, what, ops)
        elif shape.is_op(i):  # a condition that is an op tree: the value's own op set; met when it is true
            if ops is not forms.OPS: raise forms.Bad("%s: an op tree is a when's condition, not find's where (predicate.v1)" % what)
            core.check(i, what, check._value, forms.PATH)
        else: check._leaf(i, what, ops)


def when_paths(when):
    """every path a when reads, at any depth: a comparison's path, and each path an op-tree condition reads (a get's, a copied arg's)"""
    out = []
    for i in next(iter(when.values())) if when else ():
        if "all" in i or "any" in i: out += when_paths(i)
        elif shape.is_op(i): out += _tree_paths(i)
        else: out.append(i["path"])
    return out


def _tree_paths(x, d=1):
    if shape.is_op(x):
        if not isinstance(x["args"], list): return []
        if d > bounds.DEPTH: return ["?"]
        if x["op"] == "get": return [p for p in x["args"][:1] if isinstance(p, str)]
        return [p for a in x["args"] for p in _tree_paths(a, d + 1)]
    if values.is_copy(x) and isinstance(x["copy"], str): return [x["copy"]] + [b for b in x.get("by") or () if isinstance(b, str)]
    return []


def _paths_only(x, d=1):
    """an op tree whose value only the paths it reads decide: no clock (now_plus, {now}), no new id, no kept cursor or node"""
    if shape.is_op(x):
        return d <= bounds.DEPTH and x["op"] != "now_plus" and isinstance(x["args"], list) and all(_paths_only(a, d + 1) for a in x["args"])
    if isinstance(x, dict): return values.is_copy(x) and x["copy"] not in ("cursor", "node")
    return True


def check_where(w):
    """None when w is a predicate.v1 condition over record paths only (find), else why: _when with the one root `record` and FIND_OPS"""
    def paths(x): return [p for i in next(iter(x.values())) for p in (paths(i) if "all" in i or "any" in i else [i["path"]])]
    try:
        _when(w, 1, "where", forms.FIND_OPS)
        p = next((p for p in paths(w) if not p.startswith("record.")), None)
        if p: raise forms.Bad("where reads record paths only: %r" % p)
        def lits(x): return [v for i in next(iter(x.values())) for v in (lits(i) if "all" in i or "any" in i else [i["value"]] if "value" in i else [])]
        for v in lits(w): _literal(v)
        return None
    except forms.Bad as e: return str(e)
    except (KeyError, TypeError, AttributeError) as e: return "malformed: %s" % e


def _literal(v, depth=0):
    """a where's value as SQL reads it: every number finite (a float that json.loads made inf or nan, from 1e400, NaN or Infinity, does
    not round-trip as a JSON number), every RFC 3339 time with at most 6 fraction digits; at any depth"""
    if depth > 64: raise forms.Bad("where: a value is at most 64 levels deep")
    if isinstance(v, float) and not compare._finite(v): raise forms.Bad("where: a number is finite (no NaN, Infinity or 1e400)")
    if isinstance(v, str) and language_clock.LONG_FRAC.match(v): raise forms.Bad("where: a time has at most 6 fraction digits")
    for y in (v.values() if isinstance(v, dict) else v if isinstance(v, list) else ()): _literal(y, depth + 1)


def holds(when, ctx, clock=None):
    """a `when` against ctx {record, prev, fact}; mismatched types compare false; absent when holds. An op-tree
    condition {op, args} is met when its value is true: false, absent or anything else is not.
    past / future compare a time with the clock (clock(): Unix seconds; by default the run's own clock, else this process's); not a time:
    false. The clock is read once per evaluation: every comparison, every {now} and every op tree's now_plus in the when count from
    that same time"""
    if not when: return True
    if when_nodes(when) > WHEN_NODES: return False      # the whole-when guard, at run time too (a Tool's when is read on tools/list)
    t = clock() if clock else language_clock.clock_of(ctx).timestamp()
    return _met(when, dict(ctx, _clock=t), t)


def _met(when, ctx, t):
    clock = lambda: t
    (j, items), = when.items()
    res = []
    for i in items:
        if "all" in i or "any" in i: res.append(_met(i, ctx, t)); continue
        if shape.is_op(i):      # an op tree: the value() path, so one evaluator; met only when its value is true
            ok, v = values.value(i, ctx)         # ctx carries t as its clock
            res.append(ok and v is True); continue
        x = values.at_path(i["path"], ctx)
        if i["op"] in ("past", "future"):
            e = None if x is language_paths.MISSING else language_clock.epoch(x)
            res.append(e is not None and (e <= clock() if i["op"] == "past" else e > clock())); continue
        if i["op"] in forms.WITHIN:
            e = None if x is language_paths.MISSING else language_clock.epoch(x); c = clock(); s = i["value"]
            res.append(e is not None and (c - s <= e <= c if i["op"] == "past_within" else c < e <= c + s)); continue
        if i["op"] == "exists": res.append(x is not language_paths.MISSING)
        elif i["op"] == "missing": res.append(x is language_paths.MISSING)
        else: res.append(x is not language_paths.MISSING and compare._cmp(i["op"], x, i["value"]))
    return all(res) if j == "all" else any(res)


def fact_only(when):
    """a when the trigger fact alone decides: every leaf reads a `fact.` path with a literal comparison, never past or future (they
    read the clock). An op-tree condition: every path it reads is a `fact.` one and nothing else decides it (_paths_only). A fact is
    never edited, so its answer is the same at the event and at the run, and the worker reads it before any work item exists. An
    absent when: False (nothing to decide)."""
    if not when: return False
    (j, items), = when.items()
    return all(fact_only(i) if ("all" in i or "any" in i) else
               (_paths_only(i) and all(p.startswith("fact.") for p in _tree_paths(i))) if shape.is_op(i) else
               (isinstance(i.get("path"), str) and i["path"].startswith("fact.") and i.get("op") not in ("past", "future"))
               for i in items)
