"""G6, the two get-node extensions (meter; fact and link paging), hostile and cost, over HTTP. No schema change.
  BRAIN_API=.. BRAIN_SIGNER_KEY=.. .venv/bin/python core/tests/api/records/test_get_node_pages.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import json, os, subprocess, sys, time, uuid, statistics

C = client.Checks()
ALL = "00000000-0000-0000-0000-000000000001"
APP = os.environ.get("BRAIN_APP_DSN") or sys.exit("set BRAIN_APP_DSN to your own stand (no default)")
PSQL = (os.environ.get("PSQL") or sys.exit("set PSQL to your own stand (no default)")).split()


def sql(q):
    r = subprocess.run(PSQL, input=q, capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else "ERR " + r.stderr.strip()


def person(name):
    pid = str(uuid.uuid4()); t = client.token(pid)
    assert client.call("POST", "/v1/node", {"id": pid, "body": {"kind": "Person", "name": name}}, tok=t)[0] == 201
    return pid, t


def node(t, body):
    st, r = client.call("POST", "/v1/node", {"body": body}, tok=t); assert st == 201, r; return r["id"]


def batch(t, ops):
    st, r = client.call("POST", "/v1/batch", {"ops": ops}, tok=t); assert st == 200, r; return r["results"]


A, ta = person("Ada (g6)"); B, tb = person("Bo (g6)"); X, tx_ = person("Xen (g6, stranger)")
N = node(ta, {"kind": "Doc", "name": "g6 paged"})
batch(ta, [{"op": "link", "src": B, "dst": N, "kind": "see"}])

# ---- G6 · fact paging ------------------------------------------------------------------------------------------------------
for i in range(0, 120, 40):
    batch(ta, [{"op": "fact", "node": N, "body": {"kind": "a" if j % 3 else "b", "i": j}, "source": "g6"} for j in range(i, i + 40)])
st, d = client.call("GET", "/v1/node/" + N, tok=ta)
C.add("get node, no paging args: the newest 50 facts and facts_next (unchanged default)", st == 200 and len(d["facts"]) == 50 and d["facts_next"] == d["facts"][-1]["id"], (st, len(d.get("facts", []))))
seen, cur, pages = [], None, 0
while True:
    st, d = client.call("GET", "/v1/node/%s?facts_limit=37%s" % (N, "&facts_before=%s" % cur if cur else ""), tok=ta); pages += 1
    seen += [f["id"] for f in d["facts"]]; cur = d["facts_next"]
    if not cur or pages > 20: break
own = [f for f in seen]
C.add("facts paged by 37: every fact once, newest first, then facts_next null (120 g56 facts + the record)",
      len(own) == len(set(own)) and own == sorted(own, reverse=True) and len(own) >= 120 and pages == -(-len(own) // 37), (len(own), pages))
st, d = client.call("GET", "/v1/node/%s?fact_kinds=b&facts_limit=200" % N, tok=ta)
C.add("fact_kinds=b: only kind b (40 of them)", st == 200 and len(d["facts"]) == 40 and all(f["body"]["kind"] == "b" for f in d["facts"]), len(d.get("facts", [])))
st, d = client.call("GET", "/v1/node/%s?fact_kinds=a,b&facts_limit=200" % N, tok=ta)
C.add("fact_kinds=a,b: both kinds, 120", st == 200 and len(d["facts"]) == 120, len(d.get("facts", [])))
C.add("facts_limit 0 and 201 -> 400", client.call("GET", "/v1/node/%s?facts_limit=0" % N, tok=ta)[0] == 400 and client.call("GET", "/v1/node/%s?facts_limit=201" % N, tok=ta)[0] == 400)
C.add("facts_before not a number -> 400", client.call("GET", "/v1/node/%s?facts_before=x" % N, tok=ta)[0] == 400)
s1, e1 = client.call("GET", "/v1/node/%s?facts_limit=5&fact_kinds=b&facts_before=999999999" % N, tok=tx_)
s2, e2 = client.call("GET", "/v1/node/%s?facts_limit=5&fact_kinds=b&facts_before=999999999" % uuid.uuid4(), tok=tx_)
C.add("a stranger paging a hidden node -> 404, exactly like a missing node", s1 == s2 == 404 and e1["error"] == e2["error"], (e1, e2))

# ---- G6 · link paging and walls -------------------------------------------------------------------------------------------
kids = [r["id"] for r in batch(ta, [{"op": "node", "body": {"kind": "Kid", "i": i}} for i in range(30)])]
batch(ta, [{"op": "link", "src": N, "dst": k, "kind": 100 + (i % 3)} for i, k in enumerate(kids)])
P = node(tb, {"kind": "Doc", "name": "Bo's private"})
batch(tb, [{"op": "link", "src": P, "dst": N, "kind": 107}])
st, full = client.call("GET", "/v1/node/" + N, tok=ta)
C.add("links: Ada sees her 30 links and not Bo's link from his private node (wall)", st == 200 and len(full["links"]) == 30 and P not in [l["id"] for l in full["links"]], len(full.get("links", [])))
st, fb = client.call("GET", "/v1/node/" + N, tok=tb)
C.add("links: Bo (sees N, not Ada's kids) sees only his own link in (wall on the other end)", st == 200 and [(l["id"], l["dir"]) for l in fb["links"]] == [(P, "in")], fb.get("links"))
got, cur, pages = [], None, 0
while True:
    st, d = client.call("GET", "/v1/node/%s?links_limit=7%s" % (N, "&links_after=" + cur if cur else ""), tok=ta); pages += 1
    if st != 200: break
    got += [(l["dir"], l["kind"], l["id"]) for l in d["links"]]; cur = d["links_next"]
    if not cur or pages > 20: break
C.add("links paged by 7: the same 30 links, each once, in the full answer's order, 5 pages", got == [(l["dir"], l["kind"], l["id"]) for l in full["links"]] and len(set(got)) == 30 and pages == 5, (len(got), pages))
st, d = client.call("GET", "/v1/node/%s?link_kind=101" % N, tok=ta)
C.add("link_kind=101: only that kind (10)", st == 200 and len(d["links"]) == 10 and all(l["kind"] == 101 for l in d["links"]), len(d.get("links", [])))
C.add("link_kind below 100 -> 400 (grants are not listed here)", client.call("GET", "/v1/node/%s?link_kind=see" % N, tok=ta)[0] == 400)
C.add("links_after forged -> 400", client.call("GET", "/v1/node/%s?links_after=in:1:'%%3B--" % N, tok=ta)[0] == 400)
st, d = client.call("GET", "/v1/node/%s?links_limit=1&links_after=out:100:%s" % (N, P), tok=ta)
C.add("links_after naming a hidden node leaks nothing: only Ada's visible links follow", st == 200 and all(l["id"] != P for l in d["links"]), d.get("links"))

# ---- G6 · meter on get node -----------------------------------------------------------------------------------------------
G = node(ta, {"kind": "Account", "name": "g6 gated"})
# a meter limit is the operator's (R4, step 15): the owner lets the operator change G, the operator sets the limit, the owner uses
OPR = json.loads(__import__("urllib.request").request.urlopen(os.environ.get("BRAIN_API", "http://127.0.0.1:18640") + "/v1/health").read())["operator"]
batch(ta, [{"op": "link", "src": B, "dst": G, "kind": "see"}, {"op": "link", "src": OPR, "dst": G, "kind": "change"}])
assert client.call("POST", "/v1/fact", {"node": G, "body": {"meter": "bots", "limit": 5}, "source": "g6"}, tok=client.token(OPR))[0] == 201
batch(ta, [{"op": "fact", "node": G, "body": {"meter": "bots", "use": 2}, "source": "g6"}])
st, d = client.call("GET", "/v1/node/" + G, tok=ta)
C.add("meter: the owner reads used 2 of limit 5", st == 200 and d["meter"] == [{"key": "bots", "used": 2, "limit": 5}], d.get("meter"))
st, d = client.call("GET", "/v1/node/" + G, tok=tb)
C.add("meter: whoever may see the node reads it too (the node's own check)", st == 200 and d["meter"] == [{"key": "bots", "used": 2, "limit": 5}], d.get("meter"))
C.add("meter: a stranger -> 404", client.call("GET", "/v1/node/" + G, tok=tx_)[0] == 404)
st, d = client.call("GET", "/v1/node/" + N, tok=ta)
C.add("meter: a node with no meter answers []", st == 200 and d["meter"] == [], d.get("meter"))

st, r = client.call("POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "get_node", "arguments": {"id": N, "facts_limit": 3, "fact_kinds": "b"}}}, tok=ta)
sc = (r or {}).get("result", {}).get("structuredContent", {})
C.add("MCP: get_node pages through the face (facts_limit 3, kind b)", st == 200 and len(sc.get("facts", [])) == 3 and all(f["body"]["kind"] == "b" for f in sc["facts"]), r)

def timed(f, n):
    ts = []
    for _ in range(n): t0 = time.perf_counter(); f(); ts.append((time.perf_counter() - t0) * 1000)
    ts.sort(); return round(statistics.median(ts), 2), round(ts[int(len(ts) * .95) - 1], 2)
print("COST (HTTP, median / p95 ms): get node default %s · get node paged %s" % (
    timed(lambda: client.call("GET", "/v1/node/" + N, tok=ta), 200),
    timed(lambda: client.call("GET", "/v1/node/%s?facts_limit=10&fact_kinds=b&links_limit=5" % N, tok=ta), 200)), flush=True)
C.done("g6_test")
