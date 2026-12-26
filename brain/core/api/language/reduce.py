"""The reduce step: its shape, and what it computes over a list."""

import re

from core.api.language import check as language_check
from core.api.language import clock
from core.api.language import compare
from core.api.language import forms
from core.api.language import mapping
from core.api.language.ops import core
from core.api.language.ops import shape
from core.api.language import paths

AGGS = ("any", "all", "count")
OPS = ("eq", "ne", "lt", "gt", "in")
UNREADABLE = ("match", "skip")   # a linked node run_as may not read: counts as matching (default, fails closed) or is left out; count: skip only
BODY_PATH = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}(\.[A-Za-z_][A-Za-z0-9_]{0,63}){0,5}$")   # a dotted path inside a node's own body

AGG_PATH = re.compile(r"^(matched|read|values)\Z")       # what a get in an op-tree agg reads


def agg(x, what):
    """reduce's agg: any, all or count, or an op tree over matched, read and values (the take path's value on each matching node)"""
    t = x["agg"]; tree = shape.is_op(t)
    if not tree and t not in AGGS: raise forms.Bad("%s: agg is one of %s, or an op tree" % (what, str(AGGS)))
    if (tree or t == "count") and x.get("unreadable") != "skip": raise forms.Bad("%s: a count or an op tree says unreadable skip (a number counts only what run_as reads)" % what)
    if tree:
        core.check(t, what + " agg", mapping.op_leaf, AGG_PATH)
        if core.uses_clock(t): raise forms.Bad("%s: agg reads no clock: it would write again on every run" % what)
    if ("take" in x) != (tree and "values" in core.paths(t)): raise forms.Bad("%s: take goes with an op tree agg that reads values" % what)
    if "take" in x: forms._s(x["take"], BODY_PATH, what + " take")


def where(w, what):
    """reduce's where: {path, op, value} on a linked body, or {age_over: {time, span}}"""
    if isinstance(w, dict) and "age_over" in w:
        forms._keys(w, ("age_over",), ("age_over",), what + " where"); forms._keys(w["age_over"], ("time", "span"), ("time", "span"), what + " age_over")
        forms._s(w["age_over"]["time"], BODY_PATH, what + " age_over time"); forms._s(w["age_over"]["span"], BODY_PATH, what + " age_over span")
    else:
        if not isinstance(w, dict): raise forms.Bad("%s where is an object" % what)
        forms._keys(w, ("path", "op", "value"), ("path", "op", "value"), what + " where"); forms._s(w["path"], BODY_PATH, what + " where path")
        if w["op"] not in OPS: raise forms.Bad("%s: where op is one of %s" % (what, str(OPS)))
        if not plain(w["value"]) or (w["op"] == "in") != isinstance(w["value"], list): raise forms.Bad("%s: where value is a literal (a list for in, only)" % what)


def check(x, what):
    """reduce: an aggregate over one node's links, written to its fields"""
    forms._keys(x, ("action", "on", "link", "dir", "agg", "where", "write", "default"),
            ("action", "on", "link", "dir", "agg", "where", "write", "default", "detail", "write_detail", "unreadable", "take"), what)
    language_check._targets(x["on"], what + " on")       # one subject, or each subject linked to the node that changed (each_linked, no items)
    if isinstance(x["on"], dict) and "each_linked" in x["on"] and "items" in x["on"]["each_linked"]: raise forms.Bad("%s: a reduce's each_linked has no items" % what)
    if not forms.is_int(x["link"]) or not 100 <= x["link"] <= 32767: raise forms.Bad("%s: link is a link kind 100 and up" % what)
    if x["dir"] not in ("out", "in"): raise forms.Bad("%s: dir is out or in" % what)
    if x.get("unreadable", "match") not in UNREADABLE: raise forms.Bad("%s: unreadable is one of %s" % (what, str(UNREADABLE)))
    agg(x, what)
    where(x["where"], what)
    forms._s(x["write"], forms.FIELD, what + " write")
    if x["write"] == "kind": raise forms.Bad("%s: kind cannot be written" % what)
    if not plain(x["default"]) or isinstance(x["default"], list): raise forms.Bad("%s: default is a literal" % what)
    if ("detail" in x) != ("write_detail" in x): raise forms.Bad("%s: detail and write_detail go together" % what)
    if "detail" in x:
        forms._s(x["detail"], BODY_PATH, what + " detail"); forms._s(x["write_detail"], forms.FIELD, what + " write_detail")
        if x["write_detail"] in ("kind", x["write"]): raise forms.Bad("%s: write_detail is another field than write" % what)


def plain(v):
    """a JSON literal: no copy, new or now, no object; a list of scalars at most 32 long"""
    if isinstance(v, list): return len(v) <= 32 and all(plain(y) and not isinstance(y, list) for y in v)
    return v is None or isinstance(v, (str, bool, int, float)) and (not isinstance(v, float) or compare._finite(v))


def tree_of(st, nodes, ok):
    """an op-tree agg over the nodes run_as reads (an unreadable one is left out, and not counted anywhere the tree sees).
    -> as reduce_of; the value is MISSING when the tree did not compute (the step is refused, nothing is written)"""
    M = paths.MISSING
    read = [b for b in nodes if b is not None]; hits = [b for b in read if ok(b)]
    if not read: return st["default"], M
    at = lambda k: [v for v in (paths.walk(b, st[k]) for b in hits) if v is not M] if k in st else []
    roots = {"matched": len(hits), "read": len(read), "values": at("take")}
    done, v = core.run(st["agg"], lambda a: (True, a), lambda p: roots.get(p, M))
    return (v if done else M), next(iter(at("detail")), M)


def reduce_of(st, nodes, now_s):
    """reduce: nodes is a list of linked bodies in link order, None for a link run_as lists whose other end it may not read.
    -> (value, detail or MISSING). A readable node matches when its where is true (age_over: now - body[time] > body[span] seconds; a
    time or a span that is missing or not one counts as over, both alike). all over unread nodes only is false. An unreadable node is
    not read at all: under unreadable match it matches, under skip it is left out (a count is skip only, so no number counts what run_as
    may not read). detail: the path's value on the first readable matching node (MISSING when none, or the path is absent)."""
    how = st.get("unreadable", "match"); w = st["where"]
    def ok(b):
        if "age_over" in w:
            t, sp = clock.epoch(paths.walk(b, w["age_over"]["time"])), paths.walk(b, w["age_over"]["span"])
            return t is None or not compare._num(sp) or now_s - t > sp
        v = paths.walk(b, w["path"])
        return v is not paths.MISSING and compare._cmp(w["op"], v, w["value"])
    if shape.is_op(st["agg"]): return tree_of(st, nodes, ok)
    hits, tot, read, detail = 0, 0, 0, paths.MISSING
    for b in nodes:
        if b is None:
            if how == "skip": continue
            tot += 1; hits += 1; continue                         # match: it matches, unread
        tot += 1; read += 1
        if ok(b):
            hits += 1
            if detail is paths.MISSING and "detail" in st: detail = paths.walk(b, st["detail"])
    if not tot: return st["default"], paths.MISSING
    if st["agg"] == "count": return hits, detail
    return (hits > 0 if st["agg"] == "any" else bool(read) and hits == tot), detail
