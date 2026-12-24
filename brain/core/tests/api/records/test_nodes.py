"""GET /v1/nodes?ids=a,b,...: many nodes in one answer, each exactly GET /v1/node/<id> as the same caller with the
same query; an id the caller may not see is in `missing`, exactly like one that does not exist. Hostile and equal-to-one-by-one
checks over HTTP. No schema change.
  BRAIN_API=.. BRAIN_SIGNER_KEY=.. .venv/bin/python core/tests/api/records/test_nodes.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import json, os, sys, time, uuid

C = client.Checks()


def person(name):
    pid = str(uuid.uuid4()); t = client.token(pid)
    assert client.call("POST", "/v1/node", {"id": pid, "body": {"kind": "Person", "name": name}}, tok=t)[0] == 201
    return pid, t


def node(t, body):
    st, r = client.call("POST", "/v1/node", {"body": body}, tok=t); assert st == 201, r; return r["id"]


def batch(t, ops):
    st, r = client.call("POST", "/v1/batch", {"ops": ops}, tok=t); assert st == 200, r; return r["results"]


def strip(d):   # the parts that may differ between two reads of the same node a moment apart: none should
    return json.dumps(d, sort_keys=True)


A, ta = person("Ada (nodes)"); B, tb = person("Bo (nodes)"); X, tx_ = person("Xen (nodes, stranger)")
roots = [node(ta, {"kind": "Feature", "name": "f%d" % i}) for i in range(4)]
cards = [node(ta, {"kind": "Card", "title": "c%d" % i}) for i in range(6)]
batch(ta, [{"op": "link", "src": c, "dst": roots[i % 4], "kind": 109} for i, c in enumerate(cards)])
batch(ta, [{"op": "fact", "node": c, "body": {"kind": "progress", "what": "p" + c[:4]}, "source": "nodes_test"} for c in cards])
secret = node(tb, {"kind": "Card", "title": "Bo's secret card"})
gone = str(uuid.uuid4())

ids = roots + [secret, gone]
st, d = client.call("GET", "/v1/nodes?ids=" + ",".join(ids), tok=ta)
C.add("200 with nodes and missing", st == 200 and set(d) == {"nodes", "missing"}, (st, d if st != 200 else list(d)))
C.add("the visible ids, in the order asked", st == 200 and [n["id"] for n in d["nodes"]] == roots, [n.get("id") for n in d.get("nodes", [])])
C.add("a hidden id and a missing id are both just missing, in the order asked", st == 200 and d["missing"] == [secret, gone], d.get("missing"))
C.add("nothing of the hidden node travels", "secret" not in json.dumps(d))
for q in ("", "&ends=1", "&ends=1&last_fact_kinds=progress,state", "&facts_limit=1&links_limit=2", "&ends=1&ends_kinds=Card&link_kind=109"):
    st, d = client.call("GET", "/v1/nodes?ids=%s%s" % (",".join(roots), q), tok=ta)
    same = st == 200
    for n in (d.get("nodes", []) if st == 200 else []):
        s1, one = client.call("GET", "/v1/node/%s%s" % (n["id"], ("?" + q[1:]) if q else ""), tok=ta)
        if s1 != 200 or strip(one) != strip(n): same = False; print("DIFF", q, n["id"])
    C.add("each node equals GET /v1/node/<id>%s as the same caller" % (("?" + q[1:]) if q else ""), same)
# the one read of many (step 55, core_nodes_read and core_nodes_far): records with grants on them and through a collection, an ended
# linked node, a link from a node only its writer sees, facts and last facts; each node equal to its one-by-one read, for its owner,
# a caller granted some of them and a stranger, with the pieces' cursors and limits
col = node(ta, {"kind": "Collection", "name": "nodes col"})
rich = [node(ta, {"kind": "Card", "title": "r%d" % i}) for i in range(5)]
endme = node(ta, {"kind": "Feature", "name": "to be ended"}); hid = node(tx_, {"kind": "Feature", "name": "Xen's own"})
batch(ta, [{"op": "link", "src": r, "dst": col, "kind": "in"} for r in rich[:3]] + [{"op": "link", "src": r, "dst": endme, "kind": 109} for r in rich]
      + [{"op": "link", "src": r, "dst": roots[i % 4], "kind": 109} for i, r in enumerate(rich)]
      + [{"op": "link", "src": B, "dst": rich[0], "kind": "see"}, {"op": "link", "src": B, "dst": col, "kind": "change"},
         {"op": "link", "src": X, "dst": rich[1], "kind": "see"}, {"op": "link", "src": B, "dst": rich[4], "kind": "see", "until": "2020-01-01T00:00:00Z"}])
batch(ta, [{"op": "fact", "node": r, "body": {"kind": k, "n": j}, "source": "nodes_test"} for r in rich + [endme] for j, k in enumerate(("progress", "state", "note"))])
batch(tx_, [{"op": "link", "src": hid, "dst": rich[1], "kind": 109}])
batch(ta, [{"op": "end", "id": endme}])
asked = rich + [endme, hid, gone, secret]
for who, tk in (("Ada", ta), ("Bo", tb), ("Xen", tx_)):
    for q in ("", "&ends=1&last_fact_kinds=progress,state", "&grants_via=1", "&links_ended=1&grants_ended=1&ended=1", "&ended=1&ends=1",
              "&facts_limit=1&links_limit=1&grants_limit=1", "&include=body,grants&grants_via=1", "&fact_kinds=state&link_kind=109&ends=1&ends_kinds=Feature"):
        st, d = client.call("GET", "/v1/nodes?ids=%s%s" % (",".join(asked), q), tok=tk)
        want_n, want_m = [], []
        for i in asked:
            s1, one = client.call("GET", "/v1/node/%s%s" % (i, ("?" + q[1:]) if q else ""), tok=tk)
            if s1 == 200: want_n.append(strip(one))
            else: want_m.append(i)
        got_n = [strip(n) for n in d.get("nodes", [])] if st == 200 else None
        C.add("%s: each of 9 ids equals GET /v1/node/<id>%s, the rest missing in order" % (who, ("?" + q[1:]) if q else ""),
              st == 200 and got_n == want_n and d["missing"] == want_m and "unread" not in d, (st, len(want_n), len(got_n or []), d.get("missing"), want_m))
st, d = client.call("GET", "/v1/nodes?ids=" + ",".join(roots + [roots[0], roots[1]]), tok=ta)
C.add("a repeated id is read once", st == 200 and [n["id"] for n in d["nodes"]] == roots, [n.get("id") for n in d.get("nodes", [])])
st, d = client.call("GET", "/v1/nodes?ids=" + ",".join([secret, roots[0]]), tok=tb)
C.add("Bo: his own card, and Ada's feature is missing", st == 200 and [n["id"] for n in d["nodes"]] == [secret] and d["missing"] == [roots[0]], d)
st, d = client.call("GET", "/v1/nodes?ids=" + ",".join(roots), tok=tx_)
C.add("a stranger: 200, nodes empty, every id missing (no 404 that tells which)", st == 200 and d == {"nodes": [], "missing": roots}, d)
C.add("a grant then shows it: Bo sees f0 after a see link", batch(ta, [{"op": "link", "src": B, "dst": roots[0], "kind": "see"}]) is not None
      and [n["id"] for n in client.call("GET", "/v1/nodes?ids=" + roots[0], tok=tb)[1]["nodes"]] == [roots[0]])

bad = lambda r: r[0] == 400
C.add("no token -> 401", client.call("GET", "/v1/nodes?ids=" + roots[0])[0] == 401)
C.add("no ids -> 400", bad(client.call("GET", "/v1/nodes", tok=ta)) and bad(client.call("GET", "/v1/nodes?ids=", tok=ta)))
C.add("a non-uuid id -> 400", bad(client.call("GET", "/v1/nodes?ids=%s,x'%%20OR%%201=1--" % roots[0], tok=ta)))
many = [str(uuid.uuid4()) for _ in range(51)]
C.add("51 ids -> 400", bad(client.call("GET", "/v1/nodes?ids=" + ",".join(many), tok=ta)))
st, d = client.call("GET", "/v1/nodes?ids=" + ",".join(many[:50]), tok=ta)
C.add("50 ids -> 200, all missing", st == 200 and len(d["missing"]) == 50 and d["nodes"] == [], st)
C.add("21 ids with ends=1 -> 400", bad(client.call("GET", "/v1/nodes?ids=%s&ends=1" % ",".join(many[:21]), tok=ta)))
C.add("20 ids with ends=1 -> 200", client.call("GET", "/v1/nodes?ids=%s&ends=1" % ",".join(many[:20]), tok=ta)[0] == 200)
C.add("a bad query parameter is the one-node read's 400", bad(client.call("GET", "/v1/nodes?ids=%s&ends=2" % roots[0], tok=ta)))
C.add("POST /v1/nodes is not a door (405 or 404)", client.call("POST", "/v1/nodes", {"ids": roots}, tok=ta)[0] in (404, 405))
C.add("GET /v1/nodes/<id> is not this door", client.call("GET", "/v1/nodes/" + roots[0], tok=ta)[0] in (400, 404, 405))

t0 = time.time(); client.call("GET", "/v1/nodes?ids=%s&ends=1" % ",".join(roots), tok=ta); one = time.time() - t0
t0 = time.time(); [client.call("GET", "/v1/node/%s?ends=1" % r, tok=ta) for r in roots]; four = time.time() - t0
print("cost: one /v1/nodes %.1f ms, 4 /v1/node %.1f ms" % (one * 1000, four * 1000))
# a budget for the whole answer: each node is read within the room left; the first one cut stops the read, the rest unread, in order
fat = [node(ta, {"kind": "Document", "name": "fat%d" % i, "text": "x" * (2 << 20)}) for i in range(10)]
st, d = client.call("GET", "/v1/nodes?ids=" + ",".join(fat), tok=ta)
got = [n["id"] for n in d.get("nodes", [])]; un = d.get("unread", [])
k = len(got)
C.add("10 nodes of 2 MiB: read in order within 16 MiB, the last one cut (left_out), the rest unread in the order asked", st == 200 and k in (8, 9) and got == fat[:k]
      and "left_out" in d["nodes"][-1] and not any("left_out" in n for n in d["nodes"][:-1]) and un == fat[k:], (st, len(got), len(un)))
st, d = client.call("GET", "/v1/nodes?ids=" + ",".join(un), tok=ta)
C.add("asking the unread ids again reads them", st == 200 and [n["id"] for n in d["nodes"]] == un and "unread" not in d)
C.add("a small answer has no unread field", "unread" not in client.call("GET", "/v1/nodes?ids=" + roots[0], tok=ta)[1])
# pieces, bytes and keys (C2b): include, fields, body_from and max_bytes; get-nodes by key; find and search read on under max_bytes
ab = lambda v: len(json.dumps(v, default=str))
st, d = client.call("GET", "/v1/node/%s?include=body" % roots[0], tok=ta)
C.add("include=body answers no links, grants, facts or their cursors",
      st == 200 and not set(d) & {"links", "links_next", "grants", "grants_next", "grants_hidden", "facts", "facts_next"}, sorted(d))
for what, qs in (("fields without body", "include=links&fields=name"), ("body_from with no field", "include=body&body_from=3"),
                 ("body_from with two fields", "fields=name,kind&body_from=3"), ("an unknown piece", "include=nosuch"),
                 ("max_bytes 0", "max_bytes=0"), ("max_bytes above get_bytes", "max_bytes=%d" % ((16 << 20) + 1))):
    C.add("get-node: %s is 400" % what, bad(client.call("GET", "/v1/node/%s?%s" % (roots[0], qs), tok=ta)))
C.add("get-nodes: ids and key together is 400", bad(client.call("GET", "/v1/nodes?ids=%s&key=a" % roots[0], tok=ta)))
grp = node(ta, {"kind": "Group", "name": "nodes group"}); batch(ta, [{"op": "link", "src": A, "dst": grp, "kind": "member"}])
C.add("get-nodes: of and space together is 400", bad(client.call("GET", "/v1/nodes?key=a&of=me&space=%s" % grp, tok=ta)))
mine = client.call("POST", "/v1/node", {"key": "nodes-k1", "body": {"kind": "Item", "title": "keyed"}}, tok=ta)[1]["id"]
sp = client.call("POST", "/v1/node", {"key": "nodes-k2", "space": grp, "body": {"kind": "Item", "title": "in the space"}}, tok=ta)[1]["id"]
bos = client.call("POST", "/v1/node", {"key": "nodes-k3", "body": {"kind": "Item", "title": "Bo keyed"}}, tok=tb)[1]["id"]
batch(tb, [{"op": "link", "src": A, "dst": bos, "kind": "see"}])
def by_key(qk, nid):
    s1, a1 = client.call("GET", "/v1/nodes?" + qk, tok=ta); s2, a2 = client.call("GET", "/v1/nodes?ids=" + nid, tok=ta)
    return s1 == 200 and [{k: v for k, v in n.items() if k != "key"} for n in a1["nodes"]] == a2["nodes"] and a1["missing"] == a2["missing"], a1
oks = [by_key("key=nodes-k1", mine)[0], by_key("key=nodes-k1&of=me", mine)[0], by_key("key=nodes-k3&of=" + B, bos)[0],
       by_key("key=nodes-k2&space=" + grp, sp)[0]]
st, d = client.call("GET", "/v1/nodes?key=nodes-k1&key=nosuch-key", tok=ta)
C.add("get-nodes by key (of=me, the default, an identity's id, space=<group>) answers the nodes by id; each carries its key; an unseen key is missing as a key",
      all(oks) and st == 200 and [n.get("key") for n in d["nodes"]] == ["nodes-k1"] and d["missing"] == ["nosuch-key"], (oks, d.get("missing")))
st, d = client.call("GET", "/v1/nodes?key=operator:limits&of=operator", tok=ta)
C.add("get-nodes by key with of=operator: 200, the operator's node at that key or missing", st == 200 and (d["missing"] == ["operator:limits"] or d["nodes"][0]["key"] == "operator:limits"), st)
st, d = client.call("GET", "/v1/nodes?ids=%s&max_bytes=5000" % ("%s,%s,%s" % (fat[0], roots[0], roots[1])), tok=ta)
inside = ab({"nodes": [{k: v for k, v in n.items() if k != "left_out"} for n in d.get("nodes", [])], "missing": d.get("missing")})
C.add("get-nodes with max_bytes 5000: the 2 MiB node comes cut (left_out), the rest unread in order, the answer inside the room",
      st == 200 and len(d["nodes"]) == 1 and "left_out" in d["nodes"][0] and d.get("unread") == [roots[0], roots[1]] and inside <= 5000, (st, inside, d.get("unread")))
items = [node(ta, {"kind": "Item", "t": "nodesread " + "w" * 300, "i": i}) for i in range(7)]
def read_on(path):
    got, cur, n = [], None, 0
    while n < 50:
        st, d = client.call("GET", path + ("&cursor=" + cur if cur else ""), tok=ta); n += 1
        if st != 200: return None, n
        got += [x["id"] for x in d["results"]]; cur = d.get("cursor")
        if not cur: return got, n
    return None, n
whole_f = [x["id"] for x in client.call("GET", "/v1/find?kind=Item&q=nodesread", tok=ta)[1]["results"]]
cut_f, nf = read_on("/v1/find?kind=Item&q=nodesread&max_bytes=1200")
cut_s, ns_ = read_on("/v1/search?q=nodesread&max_bytes=1200")
C.add("find and search with max_bytes 1200 read on through cursor: every result once, none lost, in order",
      whole_f == items[::-1] and cut_f == whole_f and cut_s == whole_f and nf > 2 and ns_ > 2, (len(whole_f), cut_f and len(cut_f), cut_s and len(cut_s), nf, ns_))
C.done("nodes_test")
