"""Lapse halves reach their own holder only, and list reads leave ended nodes out. When a grant's end time passes, the clock call writes
the lapse as two halves with one lid: a `src` half on the holder's node and a `dst` half on the node the grant was on.
Checks 1-5: who reads the halves, and the lists that leave ended nodes out. Check 6: three holders with one end time, each reading its
own two halves, matched by lid. Checks 7-9: an automation identity that cannot see its own node, a member of a holder group, and the
fact page. A fresh database. A caller acts as core_app
with core.caller set, as brain-api does; the stand's superuser only sets up and counts. The doors (find, search, walk, the ordered
walk, get_node, get_nodes, count, whoami) and the worker's in_scope and for_each are called in-process from core/api, over a pool
of core_app connections, as server.main() makes it. The operator and the worker are made as lc.world() makes them.
Stand-in: fresh_db makes no Limits record (lc.world() does), so S.limit answers fixed numbers, and the worker's LIMS and CEILS are
the seeded Limits record's, as states/worker_identity_test.py sets them. fresh_db brings no "all"
(BOOTSTRAP_FIXTURE=1), so the setup makes it, as access/public.py does."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import budget
from core.api.records import find as records_find
from core.api.records import keys
from core.api.records import limits
from core.api.records import nodes
from core.api.records import search as records_search
from core.api.request import errors
from core.api.request import postgres
from core.api.runs import loading
from core.api.runs import worker
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import json, os, sys, time, types
from psycopg_pool import ConnectionPool
from lib import *
sys.path.insert(0, os.path.join(BRAIN, "shared", "stand")); from fixtures.limits import limits_record   # noqa: E402 (brain/shared/stand/)
J = json.dumps

DB = "core_end_lists"
su, app = fresh_db(DB); w = World(DB, su, app); C = Checks()
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))                  # "all", as access/public.py makes it
OP = w.person(9601, "operator"); su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
WK = w.run(OP, "SELECT core_key_id('core:worker')::text")[0][0]                      # the worker's identity at the operator's seed key
w.run(WK, "SELECT core_node_self(%s)", (J({"kind": "Identity", "name": "Worker"}),)); w.run_owner(OP, "SELECT core_worker_repair()")
P, Q, R, X, Y, Z = (w.person(9602 + i, "person %d" % i) for i in range(6))

postgres.pool = ConnectionPool(dsn(DB, "core_app", APP_PW), min_size=1, max_size=4, open=True, kwargs={"prepare_threshold": 0})
keys.OPERATOR = OP
LIMITS = {"list_nodes": 100, "find_scan": 1000, "find_sort_nodes": 5000, "grants_read": 1000, "get_bytes": 16777216, "tool_get_bytes": 40000}
budget.limit = lambda name: LIMITS[name]
loading.LIMS, loading.CEILS, _ = limits.check(limits_record())   # the seeded Limits record

def mk(who, body): return w.run(who, "SELECT core_node_new(%s)::text", (J(body),))[0][0]
def one(who, sql, p=None): return w.run(who, sql, p)[0][0]
def end(n, who=OP): return one(who, "SELECT core_end(%s, 'person')", (n,))
def see(who, x): return one(who, "SELECT core_may_see(%s)", (x,))
def ids(r): return [x["id"] for x in r["results"]]
def marked(items, n): return any(x["id"] == n and x.get("ended") is True for x in items)
def fail(f):
    try: f(); return None
    except errors.Fail as e: return (e.status, e.msg)
def stream(who):
    """every fact whose body has `lapsed` that core_stream(0, hi, NULL, after, NULL, 1000) answers the caller, read on with after"""
    hi = w.one("SELECT max(tx)::text::numeric + 1 FROM fact"); out, after = [], 0
    while True:
        r = w.run(who, "SELECT id, node::text, body FROM core_stream(0::numeric, %s::numeric, NULL::timestamptz, %s::bigint, NULL::uuid[], 1000)", (hi, after))
        out += [(n, b) for _, n, b in r if "lapsed" in b]
        if len(r) < 1000: return out
        after = r[-1][0]
def lapse_grants(holders, n):
    """each holder gets a see grant on n with one and the same end time, two seconds ahead; then the test waits past it"""
    u = w.one("SELECT now() + interval '2 seconds'")
    for h in holders: w.link(OP, h, n, SEE, u)
    return u
on_all = lambda: w.one("SELECT count(*) FROM fact WHERE node = %s AND body ? 'lapsed'", (ALL,))

# 1. N1: "all" holds a see grant on N1 whose end has passed; one clock call; no half on "all"'s node, N1 has its dst half
N1 = mk(OP, {"kind": "Card", "title": "n1"}); lapse_grants([ALL], N1); z_saw = see(Z, N1); time.sleep(2.5)
l1 = one(WK, "SELECT lapsed FROM core_lapse_due(500)")
dst1 = w.one("SELECT count(*) FROM fact WHERE node = %s AND source = 'core' AND body @> '{\"side\": \"dst\", \"lapsed\": true}'", (N1,))
C.add("1 one clock call: no clock fact on all's node, and N1 has its dst half", l1 >= 1 and on_all() == 0 and dst1 == 1, (l1, on_all(), dst1))
s_op, s_z = [b for n, b in stream(OP) if n == N1], stream(Z)
C.add("1 the stream as N1's change holder answers that half", len(s_op) == 1 and s_op[0].get("side") == "dst", s_op)
C.add("1 as a caller who saw N1 only through all: neither half", z_saw and not see(Z, N1) and not [x for x in s_z if x[0] in (N1, ALL)], s_z)

# 2. E, which P sees, filed in C, granted to P and found by its words, is ended: every list leaves it out; ended=1 marks it
one(OP, "SELECT core_node_key('type:Card', %s)", (J({"kind": "Type", "name": "Card", "list_orders": ["title"]}),))   # the vouched Type the ordered walk reads
COL = mk(OP, {"kind": "Collection", "name": "c"}); E = mk(OP, {"kind": "Card", "title": "quokka e"}); L = mk(OP, {"kind": "Card", "title": "quokka l"})
K = mk(OP, {"kind": "Card", "title": "k under e"})
for n in (COL, E, L): w.link(OP, P, n, SEE)
w.link(OP, E, COL, IN); w.link(OP, L, COL, IN); w.link(OP, K, E, IN)
FINDS = {"kind": {"kind": ["Card"]}, "words": {"q": ["quokka"]}, "in": {"in": [COL]}, "held_by": {"held_by": [P]}, "order=at": {"kind": ["Card"], "order": ["at"]}}
find = lambda q, x={}: records_find.find(P, dict(q, **x))
search = lambda x={}: records_search.search(P, dict({"q": ["quokka"]}, **x))
walk = lambda d, x={}: records_search.walk(P, dict({"node": [COL], "kind": ["in"], "dir": ["in"], "depth": [str(d)]}, **x))
ordered = lambda x={}: records_search.walk(P, dict({"node": [COL], "kind": ["in"], "dir": ["in"], "type": ["Card"], "order": ["title"]}, **x))
links = lambda x={}: nodes.get_node(P, COL, dict({"link_kind": ["in"]}, **x))["links"]   # get_node lists kinds >= 100 by default: the in links are asked for
count = lambda x={}: nodes.count(P, dict({"node": [COL], "kind": ["in"], "dir": ["in"]}, **x))["count"]
space = lambda x=None: nodes.whoami(P, x)["space"]
pre = ({k: E in ids(find(q)) for k, q in FINDS.items()}, E in ids(search()), K in ids(walk(2)), E in ids(ordered()),
       E in [x["id"] for x in links()], count(), E in [x["id"] for x in space()])
C.add("2 before the end every read answers E (K through E at depth 2)", all(pre[0].values()) and all(pre[1:4]) and pre[4] and pre[5] == 2 and pre[6], pre)
end(E)
hid = {k: E not in ids(find(q)) and L in ids(find(q)) for k, q in FINDS.items()}
C.add("2 find by kind, words, in=C, held_by and order=at leaves E out and still answers L", all(hid.values()), hid)
C.add("2 search, walk from C, the ordered walk leave E out; depth 2 does not reach K through E",
      E not in ids(search()) and L in ids(search()) and E not in ids(walk(1)) and L in ids(walk(1))
      and not {E, K} & set(ids(walk(2))) and E not in ids(ordered()) and L in ids(ordered()))
C.add("2 get_node(C)'s links, count of C's in links and whoami's space leave E out",
      E not in [x["id"] for x in links()] and L in [x["id"] for x in links()] and count() == 1 and E not in [x["id"] for x in space()], count())
G = {"ended": ["1"]}
C.add("2 ended=1: every find answers E with ended: true", all(marked(find(q, G)["results"], E) for q in FINDS.values()))
C.add("2 ended=1: search, walk (and K at depth 2), the ordered walk, links and whoami's space mark E; count counts it",
      marked(search(G)["results"], E) and marked(walk(1, G)["results"], E) and K in ids(walk(2, G)) and marked(ordered(G)["results"], E)
      and marked(links(G), E) and count(G) == 2 and marked(space(G), E), count(G))

# 3. a cut across an ended node: live, ended, live, one at a time
C3 = mk(OP, {"kind": "Collection", "name": "c3"}); w.link(OP, P, C3, SEE)
A3, B3, D3 = (mk(OP, {"kind": "Card", "title": "c3 %s" % t}) for t in "abd")
for n in (A3, B3, D3): w.link(OP, n, C3, IN)
end(B3)
def calls(call, nxt):
    """each answer of a read, following its cursor (at most 6)"""
    out, cur = [], None
    for _ in range(6):
        r = call(cur); out.append(r)
        cur = r.get(nxt)
        if not cur: break
    return out
fp = calls(lambda c: records_find.find(P, dict({"in": [C3], "lim": ["1"]}, **({"cursor": [c]} if c else {}))), "cursor")
fl = [x for p in fp for x in ids(p)]
C.add("3 find lim=1 over live, ended, live answers the two live ones, one per call", sorted(fl) == sorted([A3, D3]) and [len(ids(p)) for p in fp][:2] == [1, 1], fl)
wp = calls(lambda c: records_search.walk(P, dict({"node": [C3], "kind": ["in"], "dir": ["in"], "lim": ["1"]}, **({"cursor": [c]} if c else {}))), "cursor")
wl = [x for p in wp for x in ids(p)]
C.add("3 walk lim=1 the same: the two live ones, never the ended one", sorted(wl) == sorted([A3, D3]), wl)
lp = calls(lambda c: nodes.get_node(P, C3, dict({"links_limit": ["1"], "link_kind": ["in"]}, **({"links_after": [c]} if c else {}))), "links_next")
ll = [[x["id"] for x in p["links"]] for p in lp]
C.add("3 get_node's links lim=1: the two live ones, and links_next set on an answer whose only link was dropped",
      sorted(sum(ll, [])) == sorted([A3, D3]) and any(not p["links"] and p.get("links_next") for p in lp), ll)

# 4. ended=2 on each door answers 400 "ended is 1 or 0"
BAD = {"ended": ["2"]}
doors = {"find": lambda: records_find.find(P, BAD), "search": lambda: search(BAD), "walk": lambda: walk(1, BAD), "ordered walk": lambda: ordered(BAD),
         "count": lambda: count(BAD), "whoami": lambda: nodes.whoami(P, BAD), "get-node": lambda: nodes.get_node(P, COL, BAD),
         "get-nodes": lambda: nodes.get_nodes(P, dict({"ids": [COL]}, **BAD))}
got = {k: fail(f) for k, f in doors.items()}
C.add("4 ended=2 answers 400, ended is 1 or 0, on find, search, walk, the ordered walk, count, whoami, get-node and get-nodes",
      all(v == (400, "ended is 1 or 0") for v in got.values()), got)

# 5. the worker: in_scope through an ended collection; for_each over an ended group's space still runs for its members
S5, M5 = mk(OP, {"kind": "Collection", "name": "s5"}), mk(OP, {"kind": "Collection", "name": "m5"}); N5 = mk(OP, {"kind": "Card", "title": "n5"})
w.link(OP, M5, S5, IN); w.link(OP, N5, M5, IN); w.link(OP, Q, S5, SEE); end(M5)
plain = S5 in ids(records_search.walk(Q, {"node": [N5], "kind": ["in"], "dir": ["out"], "depth": ["5"]}))
C.add("5 in_scope answers true through the ended collection (a walk without ended=1 stops at it)",
      worker.Worker.in_scope(None, Q, N5, S5) is True and not plain, plain)
G5 = mk(OP, {"kind": "Group", "name": "g5"}); w.link(OP, G5, G5, SEE); w.join(OP, R, G5)
T5 = mk(OP, {"kind": "Card", "title": "t5"}); w.link(OP, G5, T5, CHANGE); end(G5)
AB5 = {"kind": "Automation", "name": "t5", "run_as": R, "for_each": {"kind": "Card", "space": G5}}   # A.effective reads its needs (none)
fe = worker.Worker.for_each_nodes(types.SimpleNamespace(op=OP, fe_pos={}), {"id": R, "body": J(AB5)}, AB5["for_each"])
mine = ids(records_search.walk(R, {"node": [R], "kind": ["member"], "dir": ["out"], "depth": ["5"]}))
C.add("5 for_each over the ended group's space runs for its member (a membership walk without ended=1 leaves the group out)",
      fe == [T5] and G5 not in mine, (fe, mine))

# 6. three holders, one end time: X, Y and "all" each hold see on N with the same until; one clock call
N = mk(OP, {"kind": "Card", "title": "n6"}); lapse_grants([X, Y, ALL], N); x_saw = see(X, N); time.sleep(2.5)
l6 = one(WK, "SELECT lapsed FROM core_lapse_due(500)")
C.add("6 one clock call wrote the three lapses; X saw N before and no longer does", l6 >= 3 and x_saw and see(X, N) is False, l6)
def own(who):
    """the caller's lapse halves: exactly its src half on its own node and the dst half on N with that half's lid"""
    s = stream(who); src = [b for n, b in s if n == who and b.get("side") == "src"]; dst = [b for n, b in s if n == N and b.get("side") == "dst"]
    return len(s) == 2 and len(src) == 1 and len(dst) == 1 and dst[0]["lid"] == src[0]["lid"], s
for who, nm in ((X, "X"), (Y, "Y")):
    ok6, s6 = own(who)
    C.add("6 as %s: exactly its own two halves (src on its node, dst on N with the same lid), never all's or the other's dst half" % nm, ok6, s6)
so = stream(OP); dsts = [b for n, b in so if n == N and b.get("side") == "dst"]
C.add("6 as the operator (changer of N): all three dst halves on N, one end time, and no src half on X's or Y's node",
      len(dsts) == 3 and len({b["until"] for b in dsts}) == 1 and not [n for n, b in so if n in (X, Y)], dsts)
C.add("6 no lapse fact on all's node at all (N1)", on_all() == 0, on_all())

# 7-9: one end time u for the three grants below, then one clock call
AI = mk(OP, {"kind": "Identity", "name": "automation t7"})               # an operator-made automation identity: no grant on its own node
G8 = mk(OP, {"kind": "Group", "name": "g8"}); M8 = w.person(9620, "member 8"); w.join(OP, M8, G8)
H9 = w.person(9621, "holder 9")
N7, N8, N9 = (mk(OP, {"kind": "Card", "title": t}) for t in ("n7", "n8", "n9"))
w.link(OP, H9, N9, SEE)                                                    # H9 keeps a lasting see on N9
u = w.one("SELECT now() + interval '2 seconds'")
w.link(OP, AI, N7, SEE, u); w.link(OP, G8, N8, SEE, u); w.link(OP, H9, N9, CHANGE, u)
pre7 = (see(AI, AI), see(AI, N7), see(M8, N8), one(H9, "SELECT core_may_change(%s)", (N9,))); time.sleep(2.5)
l7 = one(WK, "SELECT lapsed FROM core_lapse_due(500)")
C.add("7-9 one clock call wrote the three lapses; before it AI saw N7 (never its own node), M8 saw N8, H9 could change N9",
      l7 >= 3 and pre7 == (False, True, True, True), (l7, pre7))
def halves(who, holder, n):
    """the caller's stream: the src half on holder's node and the dst half on n, with the same lid"""
    s = stream(who); src = [b for x, b in s if x == holder and b.get("side") == "src"]; dst = [b for x, b in s if x == n and b.get("side") == "dst"]
    return len(src) == 1 and len(dst) == 1 and src[0]["lid"] == dst[0]["lid"], s
ok7, s7 = halves(AI, AI, N7)
C.add("7 an automation identity that cannot see its own node reads its src half there through core_stream, and the dst half on N7",
      ok7 and not see(AI, AI) and not see(AI, N7), s7)
ok8, s8 = halves(M8, G8, N8)
C.add("8 a member of the holder group reads the group's src half and the dst half on N8 (same lid)", ok8, s8)
C.add("8 a caller outside the group reads neither", not [x for x, b in stream(Z) if x in (G8, N8)])
def page_halves(who, n):
    """the lapse halves core_node_page answers the caller on n's fact page (NULL: the page answers nothing)"""
    r = w.run(who, "SELECT facts FROM core_node_page(%s, NULL, NULL, 100)", (n,))
    if not r: return None
    fs = r[0][0] or []
    return [f for f in fs if isinstance(f.get("body"), dict) and f["body"].get("lapsed")]
ph, po = page_halves(H9, N9), page_halves(OP, N9)
ok9, s9 = halves(H9, H9, N9)
C.add("9 the fact page of N9: H9 (see only, its change lapsed) gets no lapse half, the operator (change holder) gets the dst half",
      ph == [] and po is not None and len(po) == 1 and po[0]["body"]["side"] == "dst", (ph, po))
C.add("9 H9 still reads its own two halves through core_stream", ok9, s9)

postgres.pool.close(); su.close(); app.close()
finish("ended_left_out", C, "a lapse half reaches only its own holder (matched by lid); list reads leave ended nodes out unless ended=1")
