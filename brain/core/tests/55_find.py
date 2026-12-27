"""find (core/sql/reading/find.sql) through the door's own code: core/api/reads.py's find and walk, loaded by path (as
reading/conditions.py loads automations.py) and run against core_find, core_find_sorted and core_walk_step as core_app, with the server's
few helpers stood in by S below (tx is lib's As; limit answers the test's own numbers; list_orders answers a declared Type's fields).
1. Newest first is by seq: a keyed (v8) node made after a v7 node comes first, and keyed nodes made before it come after it though
   their ids sort above it; whoami's space (server.py SPACE) opens with the newest grant.
2. kind is exact (Card is not card); words and kind together.
3. A scan where every 7th candidate matches, three find_scan long, read with the cursor: every match once, none twice, in seq order. A
   node made between two calls comes in the next read from the top, never mid-way.
4. Sight: an expired grant's node never appears; `in` on an unseen collection answers 404; held_by by a non-member answers nothing; a
   member gets only live grants of held's kind.
5. order=at; order=record.published_at on a Type that lists it (Z, +01:00 and whole seconds in time order); an unlisted field is 400;
   above find_sort_nodes, 400 sort_ceiling where no index holds the order.
6. Then core_search_check() = 0, and the index holds exactly core_search_rebuilt().
7. Every writer under its race, two at a time on one pair: grant add and remove, `in` add and drop, a body edit; the index stays its rebuild.
8. walk: a caller that sees a node with links to nodes it may not see gets no `examined` and no other field that
   moves with the hidden links; the cursor still reads every visible result once.
9. A query with no searchable terms answers nothing: search's door with q !!! or ... answers an empty list, and
   with spaces only or the empty string 400 "q is required"; find with each answers nothing, by seq and sorted; and
   core_find, core_find_sorted and core_search with each of the four answer no id.
9b. A search by words answers no release of a package and no record of what is installed; its pages are full, and find still answers them.
10. An upgrade's gap (the upgrade writes no index entry; core_search_fill runs after it): the index as an older schema kept it (word
   entries without seq, no derived terms, no done mark). find (each order and scope above, read to the end), search and core_search answer as the filled
   index does, with nothing filled, half filled, and after writes in the gap (a body edit, grants and `in` added and dropped, a new
   node); core_search_fill as core_app then ends at the rebuild: check 0, done written, and one more call answers NULL."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import find as records_find
from core.api.records import search
from core.tests.api.stand_in import stand_in
import ast, importlib.util, json, os, sys, time, types, uuid
from lib import *
from api_text import api_text

SPACE = next(n.value.value for n in ast.parse(api_text("request", "records")).body if isinstance(n, ast.Assign) and len(n.targets) == 1
             and getattr(n.targets[0], "id", None) == "SPACE")

su, app = fresh_db("core_find"); w = World("core_find", su, app); C = Checks()


class Fail(Exception):
    def __init__(s, status, msg, **extra): s.status, s.msg, s.extra = status, msg, extra


LIM = {"list_nodes": 500, "find_scan": 50, "find_sort_nodes": 40, "get_bytes": 16777216}
ORDERS = {"Post": ["published_at"]}
def _int(q, k, lo, hi, default):
    v = (q.get(k) or [None])[0]
    return default if v in (None, "") else int(v)
stand_in(types.SimpleNamespace(Fail=Fail, U=lambda x, what="id": str(x), SEE="SELECT core_may_see(%s)", tx=lambda caller: As(app, caller),
                            limit=LIM.__getitem__, _int=_int, kind_of=int, KIND_NAMES={},
                            fit_items=lambda p, v, nxt, room, after, nkey=None: (v, nxt, 0, None), entry_bytes=lambda k, v: 0, _flag=lambda q, k: (q.get(k) or [None])[0] == "1",
                            seedkeys=types.SimpleNamespace(sid=lambda key: str(uuid.uuid5(uuid.NAMESPACE_URL, key))), vouches=lambda by: False, op_wrote=lambda by: False))  # owned_by: 73_owned_by
search.list_orders = lambda name: ORDERS.get(name, [])
def find(caller, **q): return records_find.find(caller, {k: [v] for k, v in q.items()})
def ids(caller, **q): return [r["id"] for r in find(caller, **q)["results"]]
def refused(fn):
    try: fn(); return None
    except Fail as e: return (e.status, e.extra.get("reason"))
mk = lambda who, body: w.run(who, "SELECT core_node_new(%s)::text", (body,))[0][0]
seq = lambda n: w.one("SELECT seq FROM node WHERE id = %s", (n,))

P = w.person(9801, "owner"); B = w.person(9802, "member"); X = w.person(9803, "outsider")

# 1. a keyed node made after a v7 node comes first; whoami's space opens with the newest grant
key = lambda i: str(w.run(P, "SELECT id FROM core_node_key(%s, %s)", ("k%d" % i, json.dumps({"kind": "Item", "n": i})))[0][0])
before = [key(i) for i in range(8)]
first = mk(P, json.dumps({"kind": "Item", "n": 100}))
after = [key(i) for i in range(8, 16)]
above = [k for k in before if k > first]
got = ids(P, kind="Item")
C.add("1. newest first is by seq: keyed nodes made after a v7 node come before it, those made before come after it though %d of them sort above it by id" % len(above),
      got == after[::-1] + [first] + before[::-1] and len(above) > 0, "%d results" % len(got))
gs = [mk(P, json.dumps({"kind": "Item", "g": i})) for i in range(3)]
for n in (gs[2], gs[0], gs[1]): w.link(P, B, n, SEE)
with As(app, B) as c: sp = [str(r[0]) for r in c.execute(SPACE, {"me": B, "h": [B], "gone": False}).fetchall()]
C.add("...whoami's space opens with the newest grant (granted 2, 0, 1: space 1, 0, 2)", sp[:3] == [gs[1], gs[0], gs[2]], sp[:3])

# 2. kind is exact; words and kind together
cu = mk(P, json.dumps({"kind": "Card", "t": "zebra one"})); cl = mk(P, json.dumps({"kind": "card", "t": "zebra two"})); cz = mk(P, json.dumps({"kind": "Card", "t": "lion"}))
C.add("2. kind is exact: Card lists the two Cards, card the one card", ids(P, kind="Card") == [cz, cu] and ids(P, kind="card") == [cl])
C.add("...words and kind together: zebra in Card is the one, zebra alone is both", ids(P, kind="Card", q="zebra") == [cu] and ids(P, q="zebra") == [cl, cu])

# 3. every 7th candidate matches, three find_scan long, read with the cursor
scan = LIM["find_scan"]; made = []
for i in range(3 * scan):
    made.append(mk(P, json.dumps({"kind": "Row", "m": i % 7 == 0})))
want = [n for i, n in enumerate(made) if i % 7 == 0][::-1]
wh = json.dumps({"all": [{"path": "record.m", "op": "eq", "value": True}]})
seen, cur, calls, early = [], None, 0, 0
late = None
while True:
    a = find(P, kind="Row", where=wh, lim="9", **({"cursor": cur} if cur else {})); calls += 1
    seen += [r["id"] for r in a["results"]]; early += (len(a["results"]) < 9 or not a["results"]) and "cursor" in a
    if calls == 2: late = mk(P, json.dumps({"kind": "Row", "m": True}))           # made between two calls
    cur = a.get("cursor")
    if not cur: break
C.add("3. scan %d, every 7th of %d matches, lim 9 through the cursor: every match once, none twice, newest first; every page but the last full, no short or empty page with a cursor" % (scan, 3 * scan),
      seen == want and early == 0, "%d calls (%d short with a cursor), %d matches" % (calls, early, len(seen)))
C.add("...a node made between two calls is not met mid-way; the next read from the top answers it first",
      late not in seen and ids(P, kind="Row", where=wh, lim="1") == [late])
up = []; cur = None
while True:
    a = find(P, kind="Row", where=wh, lim="7", desc="0", **({"cursor": cur} if cur else {})); up += [r["id"] for r in a["results"]]; cur = a.get("cursor")
    if not cur: break
C.add("...desc=0 reads the same set oldest first", up == list(reversed(want)) + [late])

# 3b. every row: N rows, a where that matches 1 in 13 and a held_by grant on only some of them, read page by page;
#     scans that judge no match (whole find_scan windows of misses) never answer an empty page with a cursor, and nothing is skipped or twice
H = mk(P, json.dumps({"kind": "Group"})); w.join(P, B, H); rows = []
for i in range(5 * scan):
    n = mk(P, json.dumps({"kind": "Acct", "bots": i % 13, "q": i}))
    rows.append(n)
    if i % 3 != 1: w.link(P, H, n, SEE)
wq = json.dumps({"all": [{"path": "record.bots", "op": "ge", "value": 12}]})
want3 = [n for i, n in enumerate(rows) if i % 13 == 12 and i % 3 != 1][::-1]
for lm in ("1", "2", "5", "50"):
    got3, cur, bad = [], None, 0
    while True:
        a = find(B, kind="Acct", where=wq, held_by=H, lim=lm, **({"cursor": cur} if cur else {}))
        got3 += [r["id"] for r in a["results"]]; cur = a.get("cursor")
        bad += bool(cur) and len(a["results"]) < int(lm)
        if not cur: break
    C.add("3b. lim %s: %d of %d rows match (where bots >= 12, held_by a group that holds 2 of 3): every one once, in order, no short or empty page with a cursor" % (lm, len(want3), len(rows)),
          got3 == want3 and bad == 0, "%d got, %d bad pages" % (len(got3), bad))
C.add("...a where that matches nothing: one empty page and no cursor", find(B, kind="Acct", where=json.dumps({"all": [{"path": "record.bots", "op": "ge", "value": 99}]}), held_by=H) == {"results": []})

# 4. sight
G = mk(P, json.dumps({"kind": "Group"})); w.join(P, B, G)
live = mk(P, json.dumps({"kind": "Doc", "x": 1})); gone = mk(P, json.dumps({"kind": "Doc", "x": 2})); ch = mk(P, json.dumps({"kind": "Doc", "x": 3}))
w.link(P, G, live, SEE); w.link(P, G, ch, CHANGE); w.link(P, B, gone, SEE)
w.must(P, "UPDATE link SET until = now() + interval '1 second' WHERE src = %s AND dst = %s AND kind = 2", (B, gone)); time.sleep(1.2)
C.add("4. an expired grant's node never appears", gone not in ids(B, kind="Doc") and set(ids(B, kind="Doc")) == {live, ch})
box = mk(P, json.dumps({"kind": "Collection"})); w.link(P, live, box, IN)
C.add("...in on a collection the caller may not see answers 404; its holder lists what is in it",
      refused(lambda: find(X, **{"in": box})) == (404, None) and ids(P, **{"in": box}) == [live])
C.add("...held_by by a non-member answers nothing", ids(X, held_by=G) == [])
C.add("...a member gets only live grants of held's kind", ids(B, held_by=G, held="see") == [live] and ids(B, held_by=G, held="change") == [ch]
      and set(ids(B, held_by=G)) == {live, ch})

# 5. orders
d1 = mk(P, json.dumps({"kind": "Note", "v": 1})); d2 = mk(P, json.dumps({"kind": "Note", "v": 2}))
rv = w.one("SELECT rev FROM node WHERE id = %s", (d1,)); w.run(P, "UPDATE node SET body = %s, rev = %s WHERE id = %s", (json.dumps({"kind": "Note", "v": 3}), rv + 1, d1))
C.add("5. order=at: the node written last comes first", ids(P, kind="Note", order="at") == [d1, d2] and ids(P, kind="Note") == [d2, d1])
pa = mk(P, json.dumps({"kind": "Post", "published_at": "2026-01-01T10:00:00Z"}))
pb = mk(P, json.dumps({"kind": "Post", "published_at": "2026-01-01T10:30:00+01:00"}))           # 09:30Z: before pa
pc = mk(P, json.dumps({"kind": "Post", "published_at": 1767265200}))                           # 2026-01-01T11:00:00Z
pd = mk(P, json.dumps({"kind": "Post"}))
C.add("...order=record.published_at on a Type that lists it: times in Z, +01:00 and whole seconds in time order, absent last",
      ids(P, kind="Post", order="record.published_at") == [pc, pa, pb, pd], ids(P, kind="Post", order="record.published_at"))
C.add("...desc=0 is the same order turned over", ids(P, kind="Post", order="record.published_at", desc="0") == [pd, pb, pa, pc],
      ids(P, kind="Post", order="record.published_at", desc="0"))
C.add("...an unlisted field is 400", refused(lambda: find(P, kind="Post", order="record.title")) == (400, None)
      and refused(lambda: find(P, kind="Note", order="record.published_at")) == (400, None))
for i in range(LIM["find_sort_nodes"]): mk(P, json.dumps({"kind": "Post", "i": i}))
C.add("...above find_sort_nodes (%d) candidates: 400 sort_ceiling, never a cut list" % LIM["find_sort_nodes"],
      refused(lambda: find(P, kind="Post", order="record.published_at")) == (400, "sort_ceiling") and len(ids(P, kind="Post", lim="5")) == 5)
C.add("...by time the kind is read in its order, and no ceiling is met: the newest five", ids(P, kind="Post", order="at", lim="5") == ids(P, kind="Post", lim="5"))

# 6. the index equals its rebuild
C.add("6. core_search_check() = 0 and the index holds exactly core_search_rebuilt()",
      w.one("SELECT core_search_check()") == 0 and w.one("SELECT count(*) FROM (SELECT key, term, seq, node FROM search_idx EXCEPT SELECT * FROM core_search_rebuilt()) x") == 0
      and w.one("SELECT count(*) FROM (SELECT * FROM core_search_rebuilt() EXCEPT SELECT key, term, seq, node FROM search_idx) x") == 0)

# 7. every writer under its race, two at a time on one pair
col = mk(P, json.dumps({"kind": "Collection"})); outs = []
for i in range(12):
    n = mk(P, json.dumps({"kind": "Item", "r": i, "t": "alpha beta"}))
    outs += w.race([(P, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (B, n)), (P, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)", (n, col))])
    outs += w.race([(P, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (json.dumps({"kind": "Item", "r": i, "t": "gamma"}), n)),
                    (P, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (G, n))])
    outs += w.race([(P, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 2", (B, n)), (P, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 5", (n, col))])
    outs += w.race([(P, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)", (n, col)), (P, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 2", (G, n))])
C.add("7. 48 races of two writers on one pair (grant add and remove, in add and drop, a body edit): the index equals its rebuild",
      w.one("SELECT core_search_check()") == 0, "%d ok, %d other: %s" % (outs.count("ok"), len(outs) - outs.count("ok"), [o for o in outs if o != "ok"][:3]))

# 8. walk: nothing moves with hidden links
H = mk(P, json.dumps({"kind": "Hub"})); w.link(P, B, H, SEE)
vis = []
for i in range(10):
    n = mk(P, json.dumps({"kind": "Item", "h": i})); w.link(P, H, n, 100)
    if i % 2 == 0: w.link(P, B, n, SEE); vis.append(n)
def walk_all(caller):
    pages, got, cur = [], [], None
    while True:
        a = search.walk(caller, {"node": [H], "kind": ["100"], "lim": ["2"], **({"cursor": [cur]} if cur else {})})
        pages.append({k: v for k, v in a.items() if k != "cursor"}); got += [r["id"] for r in a["results"]]; cur = a.get("cursor")
        if not cur: return pages, got
p1, g1 = walk_all(B)
for i in range(40): w.link(P, H, mk(P, json.dumps({"kind": "Item", "hidden": i})), 100)
p2, g2 = walk_all(B)
C.add("8. walk: the cursor reads every visible result once (5 of 10 linked nodes visible)", sorted(g1) == sorted(vis) and len(g1) == len(set(g1)))
C.add("...no answer has examined; the answers are the same with 5 or 45 hidden links", all(set(p) <= {"node", "kind", "dir", "results"} for p in p1 + p2) and p1 == p2,
      "%d pages, then %d" % (len(p1), len(p2)))
# 9. a query with no searchable terms answers nothing
NOWORD = ["!!!", "...", "   ", ""]
door = {t: refused(lambda t=t: search.search(P, {"q": [t]})) or search.search(P, {"q": [t]})["results"] for t in NOWORD}
C.add("9. search with q !!! or ... answers an empty list; spaces only or the empty string is 400 q is required",
      door["!!!"] == [] and door["..."] == [] and door["   "] == (400, None) and door[""] == (400, None), door)
C.add("...find with q !!!, ... or spaces only answers nothing, by seq and sorted",
      all(ids(P, q=t) == [] and ids(P, q=t, kind="Note", order="at") == [] for t in NOWORD[:3]))
# 9b. a search by words leaves out what the core writes of an installed package; every other record stays, whatever its kind is or is not
wanted = [mk(P, b if isinstance(b, str) else json.dumps(b)) for b in ({"kind": "Note", "t": "okapi"}, {"t": "okapi"}, {"kind": None, "t": "okapi"}, {"kind": 5, "t": "okapi"}, "okapi in plain text", '["okapi"]')]
packed = [mk(P, json.dumps({"kind": "Installed" if i == 0 else "PackageRelease", "t": "okapi %d" % i})) for i in range(18)]
said = [r["id"] for r in search.search(P, {"q": ["okapi"]})["results"]]
C.add("9b. search leaves out 17 releases and a record of what is installed, and answers the six others", sorted(said) == sorted(wanted), (len(said), len(wanted)))
some, cur = [], None
for _ in range(9):
    r = search.search(P, dict({"q": ["okapi"], "lim": ["2"]}, **({"cursor": [cur]} if cur else {}))); some.append([x["id"] for x in r["results"]]); cur = r.get("cursor")
    if not cur: break
C.add("...read on two at a time each page is full and the same six come once", [len(x) for x in some] == [2, 2, 2] and sorted(sum(some, [])) == sorted(wanted), [len(x) for x in some])
C.add("...find by the same words still answers all of them", set(ids(P, q="okapi", lim="50")) == set(wanted) | set(packed), len(ids(P, q="okapi", lim="50")))
FIND_ROWS = "SELECT count(*) FROM core_find(NULL, %s, NULL, NULL, NULL, NULL, false, NULL, false, 50, 50) WHERE id IS NOT NULL"
SORT_ROWS = "SELECT count(*) FROM core_find_sorted(NULL, %s, NULL, NULL, NULL, NULL, false, NULL, NULL, NULL, NULL, NULL, false, 50, 40)"
counts = {t: [w.run(P, q, (t,))[0][0] for q in (FIND_ROWS, SORT_ROWS, "SELECT count(*) FROM core_search(%s, 20)")] for t in NOWORD}
C.add("...core_find, core_find_sorted and core_search with each of the four answer no id", all(v == [0, 0, 0] for v in counts.values()), counts)
# 10. an upgrade's gap: the index as an older schema kept it; reads answer as the filled index; the fill ends at the rebuild
def every(caller, **q):
    out, cur = [], None
    for _ in range(500):
        try: a = find(caller, **q, **({"cursor": cur} if cur else {}))
        except Fail as e: return out + [(e.status, e.extra.get("reason"))]
        out += [r["id"] for r in a["results"]]; cur = a.get("cursor")
        if not cur: return out
    return out + ["no end"]
READS = [{}, {"kind": "Item"}, {"kind": "Card"}, {"kind": "Card", "q": "zebra"}, {"q": "zebra"}, {"q": "alpha beta"}, {"q": "gamma", "kind": "Item"},
         {"kind": "Row", "where": wh, "lim": "9"}, {"kind": "Doc"}, {"in": box}, {"in": col}, {"in": col, "kind": "Item"},{"held_by": G}, {"held_by": G, "held": "see"},
         {"kind": "Note", "order": "at"}, {"kind": "Item", "desc": "0", "lim": "7"}, {"kind": "Post", "order": "record.published_at"}, {"q": "zebra", "order": "at"}]
def answers():
    out = {}
    for c in (P, B, X):
        for i, q in enumerate(READS): out[(c, i)] = every(c, **q)
        for t in ("zebra", "gamma", "alpha"):
            out[(c, "s", t)] = [str(r[0]) for r in w.run(c, "SELECT core_search(%s, 50)", (t,))]
            out[(c, "door", t)] = [r["id"] for r in search.search(c, {"q": [t]})["results"]]
    return out
filled = answers()
w.su.execute("DELETE FROM search_idx WHERE left(term, 1) = %s", ("#",)); w.su.execute("UPDATE search_idx SET seq = NULL"); w.su.execute("DELETE FROM core_search_fill")
left = w.one("SELECT core_search_check()")
gap = answers()
C.add("10. the index as an older schema kept it (%d entries off their rebuild): every read answers as the filled index (%d reads, 3 callers)" % (left, len(filled)),
      left > 0 and gap == filled, [k for k in filled if gap.get(k) != filled[k]][:5])
nodes = w.one("SELECT count(*) FROM node"); FILL = "SELECT core_search_fill(%s)"
half = [w.run(P, FILL, (nodes // 4,))[0][0] for _ in range(2)]
C.add("...half filled (two calls of %d nodes as core_app), the reads are the same" % (nodes // 4),
      all(h is not None for h in half) and w.one("SELECT count(*) FROM search_idx WHERE seq IS NULL") > 0 and answers() == filled, half)
e1, e2, e3 = made[1], made[2], made[3]
rv = w.one("SELECT rev FROM node WHERE id = %s", (e1,)); w.run(P, "UPDATE node SET body = %s, rev = %s WHERE id = %s", (json.dumps({"kind": "Row", "m": True, "t": "zebra delta"}), rv + 1, e1))
w.link(P, B, e2, SEE); w.link(P, e3, col, IN); w.link(P, G, e1, SEE)
w.unlink(P, G, live, SEE); w.unlink(P, live, box, IN)
nw = mk(P, json.dumps({"kind": "Card", "t": "zebra new"}))
inwrites = answers()
n = 0
while w.run(P, FILL, (nodes // 4,))[0][0] is not None and n < 100: n += 1
done = answers()
C.add("...after writes in the gap (a body edit, grants and in added and dropped, a new node), reads answer as the index once filled",
      inwrites == done and nw in done[(P, READS.index({"kind": "Card"}))] and e1 in done[(B, READS.index({"q": "zebra"}))],
      [k for k in done if inwrites.get(k) != done[k]][:5])
C.add("...the fill ends at the rebuild: check 0, every entry has its seq, done written, one more call answers NULL",
      n < 100 and w.one("SELECT core_search_check()") == 0 and w.one("SELECT count(*) FROM search_idx WHERE seq IS NULL") == 0
      and w.one("SELECT count(*) FROM (SELECT key, term, seq, node FROM search_idx EXCEPT SELECT * FROM core_search_rebuilt()) x") == 0
      and w.rows("SELECT upto, done FROM core_search_fill") == [(None, True)] and w.run(P, FILL, (5,))[0][0] is None, n)
su.close(); app.close()
finish("55_find", C, "find: newest by seq, kind exact, cursor reads every match once, sight kept, orders and ceilings answered, the index its rebuild under races; walk hides the hidden",
       {"scan": scan, "matches_read": len(seen), "calls": calls, "races": len(outs) // 2},
       "core/sql with reading/find.sql; reads.find and reads.walk loaded by path with server helpers stood in; find_scan 50 and find_sort_nodes 40 (test numbers, the seeded values are 1000 and 5000); core_app through the walls")
