"""Search and walk over HTTP: exact against an independent answer, paging, and the sparse case's time.
  BRAIN_API=http://127.0.0.1:18640 BRAIN_SIGNER_KEY=results/api-keys/signer.key .venv/bin/python core/tests/api/records/test_walk.py
The independent answer: every link and every core_may_see as the caller, read by the stand's superuser (PSQL), then a plain
depth-first walk in Python. The sparse hub (100,000 links, the caller sees 100) is made once and reused (results/walk-hub.json)."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import keys
from core.api.request import caller_tokens
from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import json, os, statistics, subprocess, sys, time, uuid
from urllib.parse import urlencode

C = client.Checks()
PSQL = (os.environ.get("PSQL") or sys.exit("set PSQL to your own stand (no default)")).split()


def sql(q):
    r = subprocess.run(PSQL, input=q, capture_output=True, text=True)
    if r.returncode: raise RuntimeError(r.stderr[:300])
    return [l.split("|") for l in r.stdout.strip().splitlines() if l]


def person(name):
    pid = str(uuid.uuid4()); t = client.token(pid)
    assert client.call("POST", "/v1/node", {"id": pid, "body": {"kind": "Person", "name": name}}, tok=t)[0] == 201
    return pid, t


def visible_as(who, ids):
    if not ids: return set()
    lst = ",".join("'%s'" % i for i in ids)
    return {r[0] for r in sql("SET ROLE core_app; SELECT set_config('core.caller', '%s', false); SELECT id FROM unnest(ARRAY[%s]::uuid[]) id WHERE core_may_see(id);" % (who, lst)) if len(r) == 1} & set(ids)


def stepped(tok, lim=50):
    """the links one walk call steps before it answers (the answer no longer carries the count: it counted hidden links), read from
    core_walk_step as the caller tok names, from the node with the most kind-150 links, in the batches reads.walk reads: 2 x lim (at
    least 32), then x4, at most 500, until lim seen results or the cap (2000)"""
    who = json.loads(caller_tokens.b64d(tok.split(".")[0]))["sub"]
    root = sql("SELECT src FROM link WHERE kind = 150 GROUP BY src ORDER BY count(*) DESC LIMIT 1")[0][0]
    n_seen = res = 0; after = None; batch = max(2 * lim, 32)
    while True:
        n = min(2000 - n_seen, batch, 500); batch *= 4
        got_ = [r for r in sql("SET ROLE core_app; SELECT set_config('core.caller', '%s', false); SELECT node, seen, more FROM core_walk_step('%s', 150::smallint, true, %s, %d, %d);"
                               % (who, root, "'%s'" % after if after else "NULL", lim, n)) if len(r) == 3]
        for node, seen, _ in got_:
            n_seen += 1; after = node; res += seen == "t"
            if res >= lim: return n_seen
        if not got_ or got_[-1][2] != "t" or n_seen >= 2000: return n_seen


def walk_all(tok, root, kind, depth, lim, cap, d="out"):
    out, cur, calls = [], None, 0
    while True:
        q = {"node": root, "kind": kind, "depth": depth, "lim": lim, "cap": cap, "dir": d}
        if cur: q["cursor"] = cur
        st, b = client.call("GET", "/v1/walk?" + urlencode(q), tok=tok); calls += 1
        if st != 200: return None, b, calls
        out += [(tuple(r["path"])) for r in b["results"]]
        cur = b.get("cursor")
        if not cur or calls > 5000: return out, b, calls


# ---- search ---------------------------------------------------------------------------------------------------------------
m10, m14, out_ = keys.fid(10), keys.fid(14), keys.fid(90); t10, t14, tout = client.token(m10), client.token(m14), client.token(out_)
O, to = person("Olga (walk test)")
w = "wq" + uuid.uuid4().hex[:8]
ops = []
for i in range(12):
    ops.append({"op": "node", "as": "$n%d" % i, "body": {"kind": "Document", "title": "%s doc %d %s" % (w, i, "red" if i % 2 else "blue")}})
    if i % 3 == 0: ops.append({"op": "link", "src": m10, "dst": "$n%d" % i, "kind": "see"})
    if i % 4 == 0: ops.append({"op": "link", "src": keys.fid(110), "dst": "$n%d" % i, "kind": "see"})   # engineering (m10 is a member)
st, r = client.call("POST", "/v1/batch", {"ops": ops}, tok=to); docs = [x["id"] for x in r["results"] if "id" in x and "src" not in x]
C.add("search setup: 12 documents, some shared with member 10 or with engineering", st == 200 and len(docs) == 12, r)
for who, tok, q in ((m10, t10, w), (m10, t10, w + " red"), (O, to, w + " blue"), (m14, t14, w), (out_, tout, w)):
    st, b = client.call("GET", "/v1/search?" + urlencode({"q": q, "lim": 100}), tok=tok)
    terms = q.split()
    want = {d for d, i in zip(docs, range(12), strict=False) if all(t in ("%s doc %d %s" % (w, i, "red" if i % 2 else "blue")).split() for t in terms)} & visible_as(who, docs)
    C.add("search %r as %s: exactly the visible matches (%d)" % (q.replace(w, "<w>"), who[-4:], len(want)), st == 200 and {x["id"] for x in b["results"]} == want, (st, b))
C.add("search: no q -> 400", client.call("GET", "/v1/search", tok=t10)[0] == 400)
C.add("search: no token -> 401", client.call("GET", "/v1/search?q=x")[0] == 401)
st, b = client.call("GET", "/v1/search?" + urlencode({"q": w, "lim": 2}), tok=to); C.add("search: lim is honoured, newest first", st == 200 and [x["id"] for x in b["results"]] == sorted(docs, reverse=True)[:2], b)

# ---- walk: a small tree, exact against brute force -----------------------------------------------------------------------
ops = [{"op": "node", "as": "$r", "body": {"kind": "Doc", "t": "root"}}, {"op": "link", "src": m10, "dst": "$r", "kind": "see"}]
names = ["$r"]
import random
random.seed(7)
for i in range(60):
    nm = "$w%d" % i; par = random.choice(names[: max(1, len(names))])
    ops += [{"op": "node", "as": nm, "body": {"kind": "Doc", "t": "w%d" % i}}, {"op": "link", "src": par, "dst": nm, "kind": 150}]
    if random.random() < 0.6: ops.append({"op": "link", "src": m10, "dst": nm, "kind": "see"})
    names.append(nm)
ops.append({"op": "link", "src": "$w3", "dst": "$w40", "kind": 150})      # a second path to one node (a DAG)
st, r = client.call("POST", "/v1/batch", {"ops": ops}, tok=to)
C.add("walk setup: a tree of 61 nodes, 60% shared with member 10, one node reached twice", st == 200, r)
ids = {}
for o, x in zip(ops, r.get("results", []), strict=False):
    if o["op"] == "node": ids[o["as"]] = x["id"]
root = ids["$r"]
edges = {}
for a, b_ in sql("SELECT src, dst FROM link WHERE kind = 150 AND src = ANY(ARRAY[%s]::uuid[])" % ",".join("'%s'" % v for v in ids.values())):
    edges.setdefault(a, []).append(b_)
vis = visible_as(m10, list(ids.values()))


def brute(x, depth, path=(), seen=None):
    seen = vis if seen is None else seen
    for ch in sorted(edges.get(x, [])):
        if ch not in seen: continue
        yield path + (ch,)
        if len(path) + 1 < depth: yield from brute(ch, depth, path + (ch,), seen)


for depth in (1, 2, 3, 5):
    want = list(brute(root, depth))
    got, last, calls = walk_all(t10, root, 150, depth, 500, 20000)
    C.add("walk depth %d as member 10: exactly the brute-force paths, same order (%d)" % (depth, len(want)), got == want, (len(got or []), len(want), last))
    got2, last2, calls2 = walk_all(t10, root, 150, depth, 3, 10)
    C.add("walk depth %d paged (lim 3, cap 10 links a call): the same %d paths over %d calls" % (depth, len(want), calls2), got2 == want, (len(got2 or []), last2))
everything = list(brute(root, 5, (), set(ids.values())))
got, _, _ = walk_all(to, root, 150, 5, 500, 20000)
C.add("walk as the owner (sees all): every path (%d)" % len(everything), got == everything, (len(got or []), len(everything)))
C.add("walk: a stranger gets 404 on the start node, like missing", client.call("GET", "/v1/walk?" + urlencode({"node": root, "kind": 150}), tok=tout)[0] == 404)
st, b = client.call("GET", "/v1/walk?" + urlencode({"node": root, "kind": 150, "depth": 2, "lim": 2}), tok=t10)
C.add("walk: the cursor is sealed (no node id readable in it)", st == 200 and b.get("cursor") and not any(i in b["cursor"] for i in ids.values()), b)
C.add("walk: another caller cannot use that cursor (400)", client.call("GET", "/v1/walk?" + urlencode({"node": root, "kind": 150, "depth": 2, "cursor": b.get("cursor", "")}), tok=to)[0] == 400)
C.add("walk: a forged cursor -> 400", client.call("GET", "/v1/walk?" + urlencode({"node": root, "kind": 150, "cursor": "abc"}), tok=t10)[0] == 400)
leaf = ids["$w40"]
want_in = sorted({p for p in [ids[n] for n in ids] if leaf in edges.get(p, []) and p in vis})
st, b = client.call("GET", "/v1/walk?" + urlencode({"node": leaf, "kind": 150, "dir": "in"}), tok=to)
C.add("walk dir=in: the two parents of the twice-reached node", st == 200 and sorted(x["id"] for x in b["results"]) == sorted(p for p in ids.values() if leaf in edges.get(p, [])), b)

# ---- the sparse case: 100,000 links, the caller sees 100 ------------------------------------------------------------------
HUB = "results/walk-hub.json"
hub = None
if os.path.exists(HUB):
    h = json.load(open(HUB))
    if sql("SELECT count(*) FROM node WHERE id = '%s'" % h["hub"])[0][0] == "1": hub = h
if not hub:
    H, th = person("Hub owner (walk test)"); R, tr = person("Reader (walk test)")
    t0 = time.time()
    sql("""SET ROLE core_app; SELECT set_config('core.caller', '%(H)s', false);
      CREATE TEMP TABLE h AS SELECT core_node_new('{"kind":"Hub"}') AS id;
      INSERT INTO link (src, dst, kind) SELECT '%(R)s', id, 2 FROM h;
      CREATE TEMP TABLE kids AS SELECT core_node_new('{"kind":"Leaf","i":' || g || '}') AS id FROM generate_series(1, 100000) g;
      INSERT INTO link (src, dst, kind) SELECT (SELECT id FROM h), id, 150 FROM kids;
      INSERT INTO link (src, dst, kind) SELECT '%(R)s', id, 2 FROM (SELECT id FROM kids ORDER BY random() LIMIT 100) s;""" % dict(H=H, R=R))
    hid = sql("SELECT n.id FROM node n JOIN core_creator k ON k.node = n.id AND k.holder = '%s' WHERE n.body = '{\"kind\":\"Hub\"}'" % H)[0][0]
    hub = {"hub": hid, "owner": H, "reader": R, "made_s": round(time.time() - t0, 1)}
    json.dump(hub, open(HUB, "w"))
tr, th = client.token(hub["reader"]), client.token(hub["owner"])
n_links = sql("SELECT count(*) FROM link WHERE src = '%s' AND kind = 150" % hub["hub"])[0][0]
want = sorted(visible_as(hub["reader"], [r[0] for r in sql("SELECT l.dst FROM link l JOIN link g ON g.dst = l.dst AND g.kind = 2 AND g.src = '%s' WHERE l.src = '%s' AND l.kind = 150" % (hub["reader"], hub["hub"]))]))
got, last, calls = walk_all(tr, hub["hub"], 150, 1, 50, 2000)
C.add("sparse: the reader gets exactly the 100 it may see of %s links, in order, in %d calls" % (n_links, calls), got == [(x,) for x in want] and len(want) == 100, (len(got or []), len(want), last))


def timed(tok, q, n=20):
    ts = []
    for _ in range(n):
        t0 = time.perf_counter(); st, b = client.call("GET", "/v1/walk?" + urlencode(q), tok=tok); ts.append((time.perf_counter() - t0) * 1000)
        assert st == 200, b
    return statistics.median(ts), b


sp, b1 = timed(tr, {"node": hub["hub"], "kind": 150, "lim": 50})
dn, b2 = timed(th, {"node": hub["hub"], "kind": 150, "lim": 50})
NUM = {"sparse_ms_p50": round(sp, 2), "dense_ms_p50": round(dn, 2), "ratio": round(sp / dn, 2), "links": n_links,
       "sparse_results": len(b1["results"]), "dense_results": len(b2["results"]), "sparse_stepped": stepped(tr), "dense_stepped": stepped(th)}
print("NUMBERS", json.dumps(NUM), flush=True)
C.add("sparse: a page of 50 when the reader sees 0.1%% costs within 3x the page when the owner sees 100%% (%.2f ms vs %.2f ms over HTTP)" % (sp, dn),
      len(b1["results"]) == 50 and sp <= 3 * dn, NUM)

# ---- "all" reaches many: "all" is grown to 10,000 grants (seeds give it ~350). The reader's candidates then far exceed a call's first
# cap. Walk must still take the grant-driven path on its first call (rows examined near the 100 the reader may see) and stay within
# 3x the owner's dense page; before core/sql walk-choice it walked 100 + 400 + 1600 links (A12 regression, 21 Nov; A17). core_list
# must stay flat: its pass 2 scanned every recent grant through the dst-first index (A17: 26x at 10,000).
def list_cost(who):
    """core_list(NULL, 50) as `who`: shared buffers touched, nested work included (EXPLAIN BUFFERS), and p50 ms of 30"""
    q = ("SET ROLE core_app; SELECT set_config('core.caller', '%s', false);\n"
         "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) SELECT count(*) FROM core_list(NULL, 50);\n\\timing on\n" % who) + "SELECT count(*) FROM core_list(NULL, 50);\n" * 30
    out = subprocess.run(PSQL, input=q, capture_output=True, text=True).stdout
    j = json.loads(out[out.index("["):out.rindex("]") + 1])[0]["Plan"]
    return j.get("Shared Hit Blocks", 0) + j.get("Shared Read Blocks", 0), statistics.median(float(l.split()[1]) for l in out.splitlines() if l.startswith("Time:"))
ALLN = 10000
have = int(sql("SELECT count(*) FROM link_grant WHERE src = '00000000-0000-0000-0000-000000000001'")[0][0])
if have < ALLN:
    sql("""SET ROLE core_app; SELECT set_config('core.caller', '%(OP)s', false);
      CREATE TEMP TABLE pub AS SELECT core_node_new('{"kind":"WalkPublic","i":' || g || '}') AS id FROM generate_series(1, %(n)d) g;
      INSERT INTO link (src, dst, kind) SELECT '00000000-0000-0000-0000-000000000001', id, 2 FROM pub;""" % dict(OP=keys.fid(1), n=ALLN - have))
    sql("ANALYZE link")
lb, lm = list_cost(hub["reader"])
C.add("all reaches many: core_list touches at most 5,000 buffers with 10,000 grants on «all» and 110,000 grants in all (%d buffers, %.2f ms)" % (lb, lm),
      lb <= 5000, {"buffers": lb, "ms": lm})   # walk-fix: ~1,100; main 101,155 here; A17: 14,796 at 100k (pass 2 on the dst-first index); the box semi-join hashed every grant
nall = int(sql("SELECT count(*) FROM link_grant WHERE src = '00000000-0000-0000-0000-000000000001'")[0][0])
got2, last2, calls2 = walk_all(tr, hub["hub"], 150, 1, 50, 2000)
C.add("all reaches many (%d grants on «all»): the reader still gets exactly its 100, in order" % nall, got2 == [(x,) for x in want], (len(got2 or []), last2))
sp2, b3 = timed(tr, {"node": hub["hub"], "kind": 150, "lim": 50}); dn2, _ = timed(th, {"node": hub["hub"], "kind": 150, "lim": 50})
NUM2 = {"sparse_ms_p50": round(sp2, 2), "dense_ms_p50": round(dn2, 2), "ratio": round(sp2 / dn2, 2), "all_grants": nall, "sparse_stepped": stepped(tr)}
print("NUMBERS-ALL", json.dumps(NUM2), flush=True)
C.add("all reaches many: the sparse page takes the grant-driven path on its first call (stepped %d <= 150)" % NUM2["sparse_stepped"], NUM2["sparse_stepped"] <= 150, NUM2)
C.add("all reaches many: the sparse page costs within 3x the owner's dense page (%.2f ms vs %.2f ms)" % (sp2, dn2), len(b3["results"]) == 50 and sp2 <= 3 * dn2, NUM2)
# ---- the cut path: "all" grants INTERLEAVED inside the hub's link id range, some linked and visible; walked with a small cap over
# many calls. Then the same with those "all" grants EXPIRED. Exact against brute force, in order, no row twice, and the hidden resume
# row never in a response (every returned id is a visible link of the hub).
def cut_case(tag, expire):
    H2, _ = person("Cut hub owner (%s)" % tag); R2, tr2 = person("Cut reader (%s)" % tag)
    until = "now() + interval '2 seconds'" if expire else "NULL"
    sql("""SET ROLE core_app; SELECT set_config('core.caller', '%(OP)s', false);
      CREATE TEMP TABLE h AS SELECT core_node_new('{"kind":"CutHub","tag":"%(T)s"}') AS id;
      INSERT INTO link (src, dst, kind) SELECT '%(R)s', id, 2 FROM h;
      CREATE TEMP TABLE kids AS SELECT core_node_new('{"kind":"CutLeaf","i":' || g || '}') AS id, g FROM generate_series(1, 3000) g;
      INSERT INTO link (src, dst, kind) SELECT (SELECT id FROM h), id, 150 FROM kids;
      INSERT INTO link (src, dst, kind, until) SELECT '00000000-0000-0000-0000-000000000001', id, 2, %(U)s FROM kids WHERE g %% 7 = 0;
      CREATE TEMP TABLE pub AS SELECT core_node_new('{"kind":"CutPublic","i":' || g || '}') AS id FROM generate_series(1, 400) g;   -- «all» grants on unlinked nodes
      INSERT INTO link (src, dst, kind, until) SELECT '00000000-0000-0000-0000-000000000001', id, 2, %(U)s FROM pub;
      INSERT INTO link (src, dst, kind) SELECT '%(R)s', id, 2 FROM kids WHERE g %% 97 = 0;""" % dict(OP=keys.fid(1), T=tag, R=R2, U=until))
    if expire: time.sleep(3)
    hub2 = sql("SELECT id FROM node WHERE body = '{\"kind\":\"CutHub\",\"tag\":\"%s\"}' ORDER BY id DESC LIMIT 1" % tag)[0][0]   # this run's (a rerun leaves earlier ones)
    ends = [r[0] for r in sql("SELECT dst FROM link WHERE src = '%s' AND kind = 150" % hub2)]
    want = sorted(visible_as(R2, ends))
    out, cur, calls = [], None, 0
    while calls < 500:
        q = {"node": hub2, "kind": 150, "lim": 20, "cap": 50}
        if cur: q["cursor"] = cur
        st, b = client.call("GET", "/v1/walk?" + urlencode(q), tok=tr2); calls += 1
        if st != 200: break
        out += [r["id"] for r in b["results"]]; cur = b.get("cursor")
        if not cur: break
    stray = [x for x in out if x not in set(want)]
    C.add("cut path (%s): cap 50 over %d calls equals brute force in order (%d of %d), no row twice, no hidden row returned"
          % (tag, calls, len(out), len(want)), st == 200 and out == want and len(set(out)) == len(out) and not stray,
          {"got": len(out), "want": len(want), "dups": len(out) - len(set(out)), "stray": stray[:3]})
cut_case("live", False)
cut_case("expired", True)
C.done("walk")
