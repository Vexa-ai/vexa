"""automations_reduce.py · the reduce step (13 Dec 2026, back-compatible: a new action): its shape check, called by automations._step,
and reduce_of, the aggregate worker.reduce writes. Every automations global is read as automations.NAME at call time."""
import re
import automations

AGGS = ("any", "all", "count")
OPS = ("eq", "ne", "lt", "gt", "in")
UNREADABLE = ("match", "skip")   # a linked node run_as may not read: counts as matching (default, fails closed) or is left out; count: skip only
BODY_PATH = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}(\.[A-Za-z_][A-Za-z0-9_]{0,63}){0,5}$")   # a dotted path inside a node's own body

AGG_PATH = re.compile(r"^(matched|read|values)\Z")       # what a get in an op-tree agg reads


def agg(x, what):
    """reduce's agg: any, all or count, or (15 Dec 2026) an op tree over matched, read and values (the take path's value on each matching node)"""
    A = automations; O = A.automations_ops; t = x["agg"]; tree = O.is_op(t)
    if not tree and t not in AGGS: raise A.Bad("%s: agg is one of %s, or an op tree" % (what, str(AGGS)))
    if (tree or t == "count") and x.get("unreadable") != "skip": raise A.Bad("%s: a count or an op tree says unreadable skip (a number counts only what run_as reads)" % what)
    if tree:
        O.check(t, what + " agg", A.automations_mapping.op_leaf, AGG_PATH)
        if O.uses_clock(t): raise A.Bad("%s: agg reads no clock: it would write again on every run" % what)
    if ("take" in x) != (tree and "values" in O.paths(t)): raise A.Bad("%s: take goes with an op tree agg that reads values" % what)
    if "take" in x: A._s(x["take"], BODY_PATH, what + " take")


def where(w, what):
    """reduce's where: {path, op, value} on a linked body, or {age_over: {time, span}}"""
    A = automations
    if isinstance(w, dict) and "age_over" in w:
        A._keys(w, ("age_over",), ("age_over",), what + " where"); A._keys(w["age_over"], ("time", "span"), ("time", "span"), what + " age_over")
        A._s(w["age_over"]["time"], BODY_PATH, what + " age_over time"); A._s(w["age_over"]["span"], BODY_PATH, what + " age_over span")
    else:
        if not isinstance(w, dict): raise A.Bad("%s where is an object" % what)
        A._keys(w, ("path", "op", "value"), ("path", "op", "value"), what + " where"); A._s(w["path"], BODY_PATH, what + " where path")
        if w["op"] not in OPS: raise A.Bad("%s: where op is one of %s" % (what, str(OPS)))
        if not plain(w["value"]) or (w["op"] == "in") != isinstance(w["value"], list): raise A.Bad("%s: where value is a literal (a list for in, only)" % what)


def check(x, what):
    """reduce: an aggregate over one node's links, written to its fields"""
    A = automations
    A._keys(x, ("action", "on", "link", "dir", "agg", "where", "write", "default"),
            ("action", "on", "link", "dir", "agg", "where", "write", "default", "detail", "write_detail", "unreadable", "take"), what)
    A._targets(x["on"], what + " on")       # one subject, or each subject linked to the node that changed (each_linked, no items)
    if isinstance(x["on"], dict) and "each_linked" in x["on"] and "items" in x["on"]["each_linked"]: raise A.Bad("%s: a reduce's each_linked has no items" % what)
    if not A.is_int(x["link"]) or not 100 <= x["link"] <= 32767: raise A.Bad("%s: link is a link kind 100 and up" % what)
    if x["dir"] not in ("out", "in"): raise A.Bad("%s: dir is out or in" % what)
    if x.get("unreadable", "match") not in UNREADABLE: raise A.Bad("%s: unreadable is one of %s" % (what, str(UNREADABLE)))
    agg(x, what)
    where(x["where"], what)
    A._s(x["write"], A.FIELD, what + " write")
    if x["write"] == "kind": raise A.Bad("%s: kind cannot be written" % what)
    if not plain(x["default"]) or isinstance(x["default"], list): raise A.Bad("%s: default is a literal" % what)
    if ("detail" in x) != ("write_detail" in x): raise A.Bad("%s: detail and write_detail go together" % what)
    if "detail" in x:
        A._s(x["detail"], BODY_PATH, what + " detail"); A._s(x["write_detail"], A.FIELD, what + " write_detail")
        if x["write_detail"] in ("kind", x["write"]): raise A.Bad("%s: write_detail is another field than write" % what)


def plain(v):
    """a JSON literal: no copy, new or now, no object; a list of scalars at most 32 long"""
    if isinstance(v, list): return len(v) <= 32 and all(plain(y) and not isinstance(y, list) for y in v)
    return v is None or isinstance(v, (str, bool, int, float)) and (not isinstance(v, float) or automations._finite(v))


def tree_of(st, nodes, ok):
    """an op-tree agg over the nodes run_as reads (an unreadable one is left out, and not counted anywhere the tree sees).
    -> as reduce_of; the value is MISSING when the tree did not compute (the step is refused, nothing is written)"""
    A = automations; M = A.MISSING
    read = [b for b in nodes if b is not None]; hits = [b for b in read if ok(b)]
    if not read: return st["default"], M
    at = lambda k: [v for v in (A.walk(b, st[k]) for b in hits) if v is not M] if k in st else []
    roots = {"matched": len(hits), "read": len(read), "values": at("take")}
    done, v = A.automations_ops.run(st["agg"], lambda a: (True, a), lambda p: roots.get(p, M))
    return (v if done else M), next(iter(at("detail")), M)


def reduce_of(st, nodes, now_s):
    """reduce: nodes is a list of linked bodies in link order, None for a link run_as lists whose other end it may not read.
    -> (value, detail or MISSING). A readable node matches when its where is true (age_over: now - body[time] > body[span]
    seconds; a time or a span that is missing or not one counts as over, both alike). all over unread nodes only is false. An unreadable node is not read at all: under unreadable match it matches, under skip it is left out (a count
    is skip only, so no number counts what run_as may not read). detail: the path's value on the first readable matching node (MISSING when none, or the path is absent)."""
    A = automations
    how = st.get("unreadable", "match"); w = st["where"]
    def ok(b):
        if "age_over" in w:
            t, sp = A.epoch(A.walk(b, w["age_over"]["time"])), A.walk(b, w["age_over"]["span"])
            return t is None or not A._num(sp) or now_s - t > sp
        v = A.walk(b, w["path"])
        return v is not A.MISSING and A._cmp(w["op"], v, w["value"])
    if A.automations_ops.is_op(st["agg"]): return tree_of(st, nodes, ok)
    hits, tot, read, detail = 0, 0, 0, A.MISSING
    for b in nodes:
        if b is None:
            if how == "skip": continue
            tot += 1; hits += 1; continue                         # match: it matches, unread
        tot += 1; read += 1
        if ok(b):
            hits += 1
            if detail is A.MISSING and "detail" in st: detail = A.walk(b, st["detail"])
    if not tot: return st["default"], A.MISSING
    if st["agg"] == "count": return hits, detail
    return (hits > 0 if st["agg"] == "any" else bool(read) and hits == tot), detail
