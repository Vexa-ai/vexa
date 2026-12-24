"""GET /v1/node/<id>?ends=1: a node and its neighbours' bodies in one answer, each end checked like GET /v1/node/<end>.
Hostile and equal-to-one-by-one checks over HTTP. No schema change.
  BRAIN_API=.. BRAIN_SIGNER_KEY=.. .venv/bin/python core/tests/api/records/test_ends.py"""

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


A, ta = person("Ada (ends)"); B, tb = person("Bo (ends)"); X, tx_ = person("Xen (ends, stranger)")
CO = node(ta, {"kind": "Company", "name": "ends co"})
ppl = [node(ta, {"kind": "Person", "name": "p%d" % i}) for i in range(5)]
cards = [node(ta, {"kind": "Card", "title": "c%d" % i}) for i in range(4)]
hid = node(tb, {"kind": "Person", "name": "Bo's secret person"})          # Ada may not see it
batch(tb, [{"op": "link", "src": A, "dst": hid, "kind": "see"}])         # ... for now
batch(ta, [{"op": "link", "src": CO, "dst": p, "kind": 101} for p in ppl] + [{"op": "link", "src": c, "dst": CO, "kind": 102} for c in cards]
      + [{"op": "link", "src": CO, "dst": hid, "kind": 101}])
batch(tb, [{"op": "unlink", "src": A, "dst": hid, "kind": "see"}])       # now Ada can no longer see Bo's person
batch(ta, [{"op": "link", "src": B, "dst": CO, "kind": "see"}])          # Bo sees the company (and his own person)

st, d = client.call("GET", "/v1/node/%s?ends=1" % CO, tok=ta)
C.add("ends=1 answers 200", st == 200, d)
ls = d.get("links", []) if st == 200 else []
C.add("every listed link carries its end", all(isinstance(x.get("node"), dict) for x in ls), ls[:2])
C.add("9 ends listed for Ada (5 people, 4 cards)", len(ls) == 9, len(ls))
C.add("an end Ada may not see is not listed, nor its body", hid not in [x["id"] for x in ls] and "secret" not in json.dumps(d))
same = True
for x in ls:
    s1, one = client.call("GET", "/v1/node/" + x["id"], tok=ta)
    if s1 != 200 or any(one[k] != x["node"][k] for k in ("id", "body", "rev", "by", "at", "vouched")): same = False; print("DIFF", x, one)
C.add("each end equals GET /v1/node/<end> as the same caller (id, body, rev, by, at, vouched)", same)
st, w = client.call("GET", "/v1/node/%s" % CO, tok=ta)
C.add("without ends: the same links, no node field", st == 200 and [(x["id"], x["kind"], x["dir"]) for x in w["links"]] == [(x["id"], x["kind"], x["dir"]) for x in ls]
      and all("node" not in x for x in w["links"]))

st, d = client.call("GET", "/v1/node/%s?ends=1" % CO, tok=tb)
C.add("Bo sees the company and, through it, only the end he may see (his own person)", st == 200 and [x["id"] for x in d["links"]] == [hid] and d["links"][0]["node"]["id"] == hid, d.get("links"))
C.add("a stranger: 404, nothing about the ends", client.call("GET", "/v1/node/%s?ends=1" % CO, tok=tx_) == (404, {"error": "not found", "id": CO}))

st, d = client.call("GET", "/v1/node/%s?ends=1&ends_kinds=Card" % CO, tok=ta)
C.add("ends_kinds=Card lists only the 4 cards", st == 200 and sorted(x["id"] for x in d["links"]) == sorted(cards), d.get("links"))
st, d = client.call("GET", "/v1/node/%s?ends=1&ends_kinds=Card,Person&link_kind=101" % CO, tok=ta)
C.add("ends_kinds with link_kind: the 5 people", st == 200 and sorted(x["id"] for x in d["links"]) == sorted(ppl))
st, d = client.call("GET", "/v1/node/%s?ends_kinds=Card" % CO, tok=ta)
C.add("ends_kinds without ends filters the links, no bodies", st == 200 and len(d["links"]) == 4 and all("node" not in x for x in d["links"]))
st, d = client.call("GET", "/v1/node/%s?ends=1&ends_kinds=Nothing" % CO, tok=ta)
C.add("no end of that kind: no links", st == 200 and d["links"] == [] and d["links_next"] is None)

seen, cur, rounds = [], None, 0
while True:
    st, d = client.call("GET", "/v1/node/%s?ends=1&links_limit=4%s" % (CO, "&links_after=" + cur if cur else ""), tok=ta); rounds += 1
    if st != 200: break
    seen += [x["id"] for x in d["links"] if x.get("node")]; cur = d["links_next"]
    if not cur or rounds > 10: break
C.add("links_after with ends: 9 ends over 3 rounds, no repeat", sorted(seen) == sorted(ppl + cards) and len(seen) == 9 and rounds == 3, (len(seen), rounds))

bad = lambda r: r[0] == 400
C.add("ends=2 -> 400", bad(client.call("GET", "/v1/node/%s?ends=2" % CO, tok=ta)))
C.add("ends=1&links_limit=501 -> 400", bad(client.call("GET", "/v1/node/%s?ends=1&links_limit=501" % CO, tok=ta)))
C.add("links_limit=1000 without ends still 200", client.call("GET", "/v1/node/%s?links_limit=1000" % CO, tok=ta)[0] == 200)
C.add("21 ends_kinds -> 400", bad(client.call("GET", "/v1/node/%s?ends=1&ends_kinds=%s" % (CO, ",".join("k%d" % i for i in range(21))), tok=ta)))
C.add("an ends_kinds of SQL text is only a word", client.call("GET", "/v1/node/%s?ends=1&ends_kinds=%s" % (CO, "x')%20OR%201=1--"), tok=ta) [1].get("links") == [])

# a plain-text body (not a JSON object) never breaks the kind filter
st, r = client.call("POST", "/v1/bytes", {"content": "aGVsbG8=", "content_type": "text/plain"}, tok=ta)
if st == 201:
    batch(ta, [{"op": "link", "src": CO, "dst": r["id"], "kind": 103}])
    C.add("a bytes end and ends_kinds: 200", client.call("GET", "/v1/node/%s?ends=1&ends_kinds=Card" % CO, tok=ta)[0] == 200)

# cost: one read with ends vs the reads it replaces
t0 = time.time(); client.call("GET", "/v1/node/%s?ends=1" % CO, tok=ta); one = time.time() - t0
t0 = time.time(); [client.call("GET", "/v1/node/" + i, tok=ta) for i in [CO] + ppl + cards]; many = time.time() - t0
print("cost: ends=1 %.1f ms, 1+9 reads %.1f ms" % (one * 1000, many * 1000))

# immutable static files are no longer no-store (two Cache-Control headers, no-store won)
import urllib.request
req = urllib.request.Request(os.environ.get("BRAIN_API", "http://127.0.0.1:18640") + "/v1/node/" + CO, headers={"Authorization": "Bearer " + ta})
with urllib.request.urlopen(req) as rr: cc = rr.headers.get_all("Cache-Control")
C.add("an API answer keeps exactly one Cache-Control: no-store", cc == ["no-store"], cc)
# a large answer goes gzip-compressed to a client that accepts it, and only then; the bytes are the same answer
import gzip as _gz
big = node(ta, {"kind": "Document", "name": "big", "text": "lorem ipsum " * 4000})
def raw(path, enc=None):
    h = {"Authorization": "Bearer " + ta}
    if enc is not None: h["Accept-Encoding"] = enc
    with urllib.request.urlopen(urllib.request.Request(os.environ.get("BRAIN_API", "http://127.0.0.1:18640") + path, headers=h)) as rr:
        return rr.headers.get("Content-Encoding"), rr.headers.get("Vary"), rr.read()
e1, v1, b1 = raw("/v1/node/" + big, "gzip, deflate, br"); e2, v2, b2 = raw("/v1/node/" + big)
C.add("a 48 kB read with Accept-Encoding gzip: gzip, Vary, the same JSON", e1 == "gzip" and v1 == "Accept-Encoding" and json.loads(_gz.decompress(b1)) == json.loads(b2) and len(b1) < len(b2) / 5, (e1, v1, len(b1), len(b2)))
C.add("without Accept-Encoding: plain", e2 is None)
C.add("gzip;q=0: plain", raw("/v1/node/" + big, "gzip;q=0")[0] is None)
C.add("a small answer stays plain", raw("/v1/node/" + A, "gzip")[0] is None)
# the ends of one answer carry at most 8 MiB of bodies together; past that an end is node_too_large, never cut
H = node(ta, {"kind": "Company", "name": "heavy"})
fat = [node(ta, {"kind": "Document", "name": "fat%d" % i, "text": "x" * (3 << 20)}) for i in range(4)]
batch(ta, [{"op": "link", "src": H, "dst": f, "kind": 104} for f in fat])
st, d = client.call("GET", "/v1/node/%s?ends=1" % H, tok=ta)
whole = [x for x in d.get("links", []) if isinstance(x.get("node"), dict)]; big = [x for x in d.get("links", []) if x.get("node_too_large")]
C.add("4 ends of 3 MiB: 2 whole, 2 node_too_large with no node", st == 200 and len(whole) == 2 and len(big) == 2 and all("node" not in x for x in big)
      and all(len(x["node"]["body"]) > 3 << 20 for x in whole), (st, len(whole), len(big)))
C.add("a node_too_large end reads whole on its own", client.call("GET", "/v1/node/" + big[0]["id"], tok=ta)[0] == 200 if big else False)
# last_fact_kinds (with ends=1): each end carries its newest fact of those kinds, equal to the one-node read with fact_kinds
def fact(t, n, body, src="ends_test"):
    st, r = client.call("POST", "/v1/fact", {"node": n, "body": body, "source": src}, tok=t); assert st == 201, r; return r["id"]
LF = node(ta, {"kind": "Sprint", "name": "last moved"})
lc = [node(ta, {"kind": "Card", "title": "lc%d" % i}) for i in range(3)]
batch(ta, [{"op": "link", "src": c, "dst": LF, "kind": 109} for c in lc])
f0 = fact(ta, lc[0], {"kind": "progress", "what": "old"}); f1 = fact(ta, lc[0], {"kind": "state", "to": "Witness"})
fact(ta, lc[0], {"kind": "note", "text": "newer, but not a kind asked"})
f2 = fact(ta, lc[1], {"kind": "event", "event": "landed"})
st, e = client.call("PUT", "/v1/node/" + lc[1], {"body": {"kind": "Card", "title": "lc1 renamed"}, "rev": 1}, tok=ta)   # a node.edit fact: no body.kind
LK = "event,progress,state,landed,review,merge,image"
st, d = client.call("GET", "/v1/node/%s?ends=1&last_fact_kinds=%s" % (LF, LK), tok=ta)
lfm = {x["id"]: x["node"].get("last_fact", "absent") for x in d.get("links", []) if x.get("node")}
C.add("last_fact: 200 and every end carries the field", st == 200 and len(lfm) == 3 and "absent" not in lfm.values(), (st, lfm))
C.add("last_fact: newest fact of the asked kinds, not a newer fact of another kind", (lfm.get(lc[0]) or {}).get("id") == f1, lfm.get(lc[0]))
C.add("last_fact: a node.edit record (no body.kind) never counts", (lfm.get(lc[1]) or {}).get("id") == f2, lfm.get(lc[1]))
C.add("last_fact: an end with none of those kinds carries null", lc[2] in lfm and lfm[lc[2]] is None, lfm.get(lc[2]))
same = True
for c in lc:
    s1, one = client.call("GET", "/v1/node/%s?fact_kinds=%s&facts_limit=1" % (c, LK), tok=ta)
    want = one["facts"][0] if s1 == 200 and one["facts"] else None
    got = lfm.get(c)
    if (want is None) != (got is None) or (want and any(want[k] != got[k] for k in ("id", "body", "source", "by", "at"))): same = False; print("DIFF", c, want, got)
C.add("last_fact equals GET /v1/node/<end>?fact_kinds=..&facts_limit=1 as the same caller (id, body, source, by, at)", same)
C.add("last_fact: keys id, body, source, by, at", sorted((lfm.get(lc[0]) or {}).keys()) == ["at", "body", "by", "id", "source"], lfm.get(lc[0]))
st, d = client.call("GET", "/v1/node/%s?ends=1" % LF, tok=ta)
C.add("without last_fact_kinds: no last_fact field (answer as before)", st == 200 and all("last_fact" not in x["node"] for x in d["links"]))
C.add("last_fact_kinds without ends=1 -> 400", bad(client.call("GET", "/v1/node/%s?last_fact_kinds=event" % LF, tok=ta)))
C.add("21 last_fact_kinds -> 400", bad(client.call("GET", "/v1/node/%s?ends=1&last_fact_kinds=%s" % (LF, ",".join("k%d" % i for i in range(21))), tok=ta)))
C.add("a last_fact_kinds of SQL text is only a word", client.call("GET", "/v1/node/%s?ends=1&last_fact_kinds=%s" % (LF, "x')%20OR%201=1--"), tok=ta)[1]["links"][0]["node"]["last_fact"] is None)
# an end the caller may not see is not listed, so its facts never travel; a stranger gets the 404
batch(ta, [{"op": "link", "src": B, "dst": LF, "kind": "see"}])
st, d = client.call("GET", "/v1/node/%s?ends=1&last_fact_kinds=%s" % (LF, LK), tok=tb)
C.add("Bo sees the sprint but not its cards: no ends, no facts of them", st == 200 and d["links"] == [] and "Witness" not in json.dumps(d), d.get("links"))
C.add("a stranger with last_fact_kinds: 404", client.call("GET", "/v1/node/%s?ends=1&last_fact_kinds=%s" % (LF, LK), tok=tx_)[0] == 404)

# last_fact counts toward the 8 MiB of the answer's ends; a match older than the 200 newest facts is not found
LB = node(ta, {"kind": "Sprint", "name": "last moved, heavy"})
lb = [node(ta, {"kind": "Card", "title": "lb%d" % i, "text": "y" * (3 << 20)}) for i in range(2)]
batch(ta, [{"op": "link", "src": c, "dst": LB, "kind": 109} for c in lb])
fact(ta, lb[0], {"kind": "progress", "what": "z" * (3 << 20)}); fact(ta, lb[1], {"kind": "progress", "what": "small"})
st, d = client.call("GET", "/v1/node/%s?ends=1&last_fact_kinds=progress" % LB, tok=ta)
ns = {x["id"]: x.get("node") for x in d.get("links", [])}
fl = [n for n in ns.values() if n and "last_fact" in n]; tl = [n for n in ns.values() if n and n.get("last_fact_too_large")]
C.add("2 ends of 3 MiB with a 3 MiB and a small fact: one fact past 8 MiB is last_fact_too_large, never cut", st == 200 and len(fl) == 1 and len(tl) == 1
      and all("last_fact" not in n for n in tl), (st, len(fl), len(tl)))
old = node(ta, {"kind": "Card", "title": "old progress"}); fact(ta, old, {"kind": "progress", "what": "buried"})
batch(ta, [{"op": "fact", "node": old, "body": {"kind": "note", "i": i}, "source": "ends_test"} for i in range(200)])
batch(ta, [{"op": "link", "src": old, "dst": LF, "kind": 109}])
st, d = client.call("GET", "/v1/node/%s?ends=1&last_fact_kinds=progress" % LF, tok=ta)
C.add("a match behind 200 newer facts of other kinds: last_fact null (the scan is the 200 newest)",
      st == 200 and [x["node"]["last_fact"] for x in d["links"] if x["id"] == old] == [None])
C.done("ends_test")
