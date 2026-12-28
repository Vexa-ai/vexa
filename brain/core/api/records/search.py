"""Search by words, and walks along a kind of link."""

import json

from core.api.records import answer_size
from core.api.limits import budget
from core.api.records import find
from core.api.records import keys
from core.api.records import kinds as records_kinds
from core.api.records import nodes
from core.api.records import sealing
from core.api.records import writers
from core.api.request import errors
from core.api.request import context
from core.api.request import transaction

# owned_by: whether a result's kind has an owner, so a caller tells live records from stale ones (a record no Type owns is substrate).
# The owner is the Type the operator's seed key type:<kind> names (as list_orders reads it): its current revision written by
# core_operator() itself (records/writers.py op_wrote), its body {kind: Type, name: <kind>}, and visible to the caller, so the mark shows
# no more than the caller may read itself. The answer is that Type's id; what the Type says of itself is one get_node away. The kinds the
# core gives its own meaning to answer "core"; any other kind answers null; a record with no kind carries no mark. One read per call, for
# the distinct kinds of the answer.
CORE_KINDS = records_kinds.CORE_KINDS
TYPE_HEADS = ("SELECT id, by, CASE WHEN left(ltrim(body), 1) = '{' AND pg_input_is_valid(body, 'jsonb') THEN body::jsonb END"
              " FROM node WHERE id = ANY(%s::uuid[]) AND core_may_see(id)")


def type_heads(c, kinds):
    """{kind: (id, writer, body)} for each kind whose Type at the operator's seed key type:<kind> the caller may see, in c"""
    want = {keys.sid("type:" + k): k for k in kinds if isinstance(k, str) and find.KIND.match(k)}
    if not want: return {}
    return {want[str(i)]: (str(i), by, b) for i, by, b in c.execute(TYPE_HEADS, (list(want),)).fetchall()}


def owned_by(kinds, types):
    """{kind: the owning Type's id | "core" | None}"""
    def one(k):
        tid, by, b = types.get(k, (None, None, None))
        if isinstance(b, dict) and b.get("kind") == "Type" and b.get("name") == k and writers.op_wrote(by): return tid
        return "core" if k in CORE_KINDS else None
    return {k: one(k) for k in kinds}


# what the core writes of an installed package: its releases and which one is in force. A release holds the text of everything the package
# ships, so it matches nearly any word; find with the kind reads them
PACKAGE_RECORDS = ("PackageRelease", "Installed")
NOT_PACKAGE_RECORDS = json.dumps({"any": [{"path": "record.kind", "op": "missing"}, {"all": [{"path": "record.kind", "op": "ne", "value": k} for k in PACKAGE_RECORDS]}]})


def search(caller, q):
    """find with q only and no PACKAGE_RECORDS, answered in search's shape: {q, results: [{id, body}], cursor?, left_out?}; max_bytes as
    find's, q counted"""
    text = (q.get("q") or [""])[0]
    if not text.strip(): raise errors.Fail(400, "q is required")
    most = budget.limit("get_bytes"); room = context.number(q, "max_bytes", 1, most, most) - answer_size.entry_bytes("q", text)
    if room < 1: raise errors.Fail(400, "max_bytes: q alone passes it")
    r = find.find(caller, dict({"q": [text], "where": [NOT_PACKAGE_RECORDS], "lim": q.get("lim") or ["20"], "max_bytes": [str(room)]}, **{k: q[k] for k in ("cursor", "ended") if q.get(k)}))
    return dict({"q": text, "results": [dict({"id": x["id"], "body": x["body"]}, **({"owned_by": x["owned_by"]} if "owned_by" in x else {}),
                                              **({"ended": True} if x.get("ended") else {})) for x in r["results"]]},
                **{k: r[k] for k in ("cursor", "left_out") if k in r})


def walk(caller, q):
    g = lambda k, d=None: (q.get(k) or [d])[0]
    root = transaction.U(g("node"), "node"); k = records_kinds.kind_of(g("kind")); out = g("dir", "out") != "in"
    if g("order") is not None or g("type") is not None:
        raise errors.Fail(400, "a walk has no order; records in an order are find with in= or held_by= and order=record.<field>", reason="invalid")
    try: depth, lim, cap = int(g("depth", "1")), int(g("lim", "50")), int(g("cap", "2000"))
    except ValueError as exc: raise errors.Fail(400, "depth, lim and cap are numbers") from exc
    if not (1 <= depth <= 5 and 1 <= lim <= 500 and 10 <= cap <= 20000): raise errors.Fail(400, "depth 1..5, lim 1..500, cap 10..20000")
    gone = context.flag(q, "ended")                                         # ended=1: ended nodes too, each marked
    cur = None
    if g("cursor"): cur = sealing.unseal(g("cursor"), [root, k, out, depth, caller], "walk")
    st = {"res": [], "seen": 0, "cursor": None}
    with transaction.tx(caller) as c:
        if not c.execute(transaction.SEE, (root,)).fetchone()[0]: raise errors.Fail(404, "not found", id=root)

        def step(x, after, n):
            r = c.execute("SELECT w.node, w.seen AND (%s OR core_ended_at(w.node) IS NULL), w.more FROM core_walk_step(%s, %s, %s, %s, %s, %s) w",
                          (gone, x, k, out, after, lim, n)).fetchall()   # an ended node is stepped past: not answered, not gone through
            return [(str(a), b) for a, b, _ in r], bool(r and r[-1][2])

        def visit(path, d, cpath, descend):
            """expand path[-1]; cpath: the cursor's rest under it. Returns False when the call must stop (cursor set)."""
            after = None; batch = max(2 * (lim - len(st["res"])), 32)
            if cpath:
                after = cpath[0]
                if (len(cpath) > 1 or descend) and d < depth:
                    if not visit(path + [cpath[0]], d + 1, cpath[1:], descend): return False
            while True:
                left = cap - st["seen"]
                if left <= 0:
                    st["cursor"] = (path + [after], False) if after else (path, True); return False
                rows, more = step(path[-1], after, min(left, batch, find.BATCH)); batch *= 4   # small first: a dense page reads ~2x what it returns
                st["seen"] += len(rows)
                for nid, seen in rows:
                    after = nid
                    if not seen: continue
                    st["res"].append({"id": nid, "path": path[1:] + [nid], "depth": d})
                    if len(st["res"]) >= lim:
                        st["cursor"] = (path + [nid], d < depth); return False
                    if d < depth and not visit(path + [nid], d + 1, None, False): return False
                if not more or not rows: return True

        cp, ds = (cur["p"], cur["d"]) if cur else (None, False)
        visit([root], 1, cp, ds)
    ids = [r["id"] for r in st["res"]]
    body = {}
    if ids:
        with transaction.tx(caller) as c:
            body = {str(i): (b, e) for i, b, e in c.execute("SELECT id, left(body, 200), core_ended_at(id) IS NOT NULL FROM node"
                                                            " WHERE id = ANY(%s::uuid[]) AND core_may_see(id)", (ids,)).fetchall()}
    for r in st["res"]:
        r["body"], e = body.get(r["id"], (None, False))
        if e: r["ended"] = True
    # no count of links stepped: it would count hidden ones
    ans = {"node": root, "kind": records_kinds.KIND_NAMES.get(k, k), "dir": "out" if out else "in", "results": st["res"]}
    if st["cursor"]:
        p, d = st["cursor"]
        ans["cursor"] = sealing.SEAL.seal("walk", {"q": [root, k, out, depth, caller], "p": p[1:], "d": d})
    return ans


def list_orders(name):
    """the fields the Type core_operator() wrote at the operator's seed key type:<name> declares as list orders (`list_orders`), or [].
    Read as the operator: it is the declaration the core enforces, not a read for the caller (a Type may be the operator's alone); only
    these field names leave it, and only to refuse or allow an order the caller already named"""
    op = keys.OPERATOR
    try: t = nodes.get_node(op, keys.key_id(op, "type:" + name), {"facts_limit": ["1"], "links_limit": ["1"]})
    except errors.Fail: return []
    if t.get("vouched") is not True or not writers.op_wrote(t.get("by")): return []  # the exact writer (records/writers.py)
    try: b = json.loads(t["body"]) if isinstance(t["body"], str) else t["body"]
    except ValueError: return []
    if not isinstance(b, dict) or b.get("kind") != "Type" or b.get("name") != name: return []
    lo = b.get("list_orders")
    return [f for f in lo if isinstance(f, str) and find.FIELD.match(f)] if isinstance(lo, list) else []
