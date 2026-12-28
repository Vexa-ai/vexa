"""Whose access an install moves is what is found by asking every person about every record before and after it.
  1 releases drawn by chance over a brain with groups in groups and collections in collections: the rows, spread over groups and
    collections, name exactly the (person, record) pairs whose answer changed, in the direction it changed
  2 links that end count as well as links that come
  3 what every package brings is not said; the same record filed elsewhere or shared otherwise is
  4 only an operator asks"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import apply
from core.api.records import keys
from core.api.request import context
from core.api.request import postgres
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import json, os, random, sys

from psycopg_pool import ConnectionPool
from lib import *

C = Checks(); J = json.dumps; rnd = random.Random(3); DB = "core_whose_access"
w = World(DB); w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
# The question this test asks of the core, for one release: whose access it would move (the API asks core_release_access while it writes).
# It is made here, as the core's owner, for the test alone.
ACCESS = r"""CREATE FUNCTION core_apply_access(mgr text, items jsonb) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE d jsonb := public.core_apply_diff(mgr, items); adds jsonb; plain uuid[]; everyone CONSTANT uuid := public.core_all();
BEGIN
  SELECT coalesce(jsonb_agg(x.l), '[]') INTO adds FROM (
    SELECT jsonb_build_object('src', i->>'id', 'dst', l->>'dst', 'kind', l->'kind') AS l FROM jsonb_array_elements(d->'items') i, jsonb_array_elements(i->'links') l
    UNION ALL SELECT jsonb_build_object('src', g->>'holder', 'dst', i->>'id', 'kind', g->'kind') FROM jsonb_array_elements(d->'items') i, jsonb_array_elements(i->'grants') g) x;
  plain := ARRAY(SELECT (i->>'id')::uuid FROM jsonb_array_elements(d->'items') i
                  WHERE i->>'state' = 'create' AND i->>'kind' IN ('Setup', 'Kind', 'Type', 'Tool')
                    AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(i->'links') l WHERE l->>'kind' = '5'
                                      AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(d->'items') o WHERE o->>'id' = l->>'dst')));
  RETURN (SELECT coalesce(jsonb_agg(jsonb_build_object('who', m.who, 'record', m.record, 'key', k.key, 'was', m.was, 'now', m.now, 'beneath', m.beneath)
                                    ORDER BY k.o, m.record, m.who, m.now), '[]')
            FROM public.core_access_moves(adds, '[]') m
            LEFT JOIN LATERAL (SELECT items->((i.o - 1)::int)->>'key' AS key, i.o FROM jsonb_array_elements(d->'items') WITH ORDINALITY i(e, o) WHERE i.e->>'id' = m.record::text LIMIT 1) k ON true
           WHERE NOT (m.record = ANY (plain) AND ((m.who = everyone AND m.now = 'see') OR (m.who = public.core_operator_group() AND m.now = 'change'))));
END$$;"""
w.su.execute("SET ROLE core_owner"); w.su.execute(ACCESS); w.su.execute("RESET ROLE")
OP = w.person(9961, J({"kind": "Person", "name": "operator"})); w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
postgres.pool = ConnectionPool(dsn(DB, "core_app", APP_PW), min_size=1, max_size=2, open=True, kwargs={"prepare_threshold": 0}); keys.OPERATOR = OP
people = [w.person(9962 + i, J({"kind": "Person", "name": "p%d" % i})) for i in range(6)]
new = lambda body: w.run(OP, "SELECT core_node_new(%s)::text", (J(body),))[0][0]
groups = [new({"kind": "Group", "name": "g%d" % i}) for i in range(5)]
for g in groups:
    for p in rnd.sample(people, 2): w.join(OP, p, g)
w.link(OP, groups[0], groups[1], MEMBER); w.link(OP, groups[2], groups[3], MEMBER)
rooms = [new({"kind": "Collection", "name": "c%d" % i}) for i in range(6)]
for a, b in ((0, 1), (1, 2), (3, 4)): w.link(OP, rooms[a], rooms[b], IN)
notes = [new({"kind": "Note", "name": "n%d" % i}) for i in range(8)]
for n in notes: w.link(OP, n, rnd.choice(rooms), IN)
holders = people + groups + [ALL]
for _ in range(16): w.act(OP, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING", (rnd.choice(holders[:-1]), rnd.choice(rooms + notes), rnd.choice((SEE, CHANGE))))

RANK = {"nothing": 0, "see": 2, "change": 3}
def sight(records):
    out = {}
    for p in people:
        for r in records:
            see, change = w.run(p, "SELECT core_may_see(%s), core_may_change(%s)", (r, r))[0]; out[p, r] = 3 if change else 2 if see else 0
    return out
side = lambda: {p: {p, ALL} | {r[0] for r in w.rows("SELECT anc::text FROM closure WHERE node = %s AND kind = 1", (p,))} for p in people}

def check(rows, before, after, sides, below):
    """every pair that moved is covered by a row on it or on a record it is filed in, and every row's change is what its holder's own rank does"""
    said = {}
    for r in rows:
        if "member" in (r["was"], r["now"]): continue
        said.setdefault(r["record"], []).append(r)
    missed = []
    for (p, x), now in after.items():
        was = before.get((p, x), 0)
        if was == now: continue
        up = RANK
        hit = any(r["who"] in sides[p] and (up[r["now"]] - up[r["was"]]) * (now - was) > 0 for y in {x} | below.get(x, set()) for r in said.get(y, []))
        if not hit: missed.append((p, x, was, now))
    return missed

def exact(rows, adds, ends):
    """each row, against the holder's strongest right on the record worked out by the owner's own reading after the write"""
    return [r for r in rows if "member" not in (r["was"], r["now"]) and
            (w.one("SELECT coalesce(max(kind), 0) FROM core_apply_reach(%s) WHERE src = %s", (r["record"], r["who"])) != RANK[r["now"]])]

bad, wrong, n = [], [], 0
for v in range(14):
    mgr = "P%d" % (v % 2); setup = {"key": "setup:%s:%d" % (mgr, v), "body": {"kind": "Setup", "name": mgr, "version": v + 1, "shape": "Setup/1"}, "links": [], "grants": []}
    recs = []
    for i in range(6):
        d = {"key": "%s:r%d" % (mgr, i), "body": {"kind": rnd.choice(["Collection", "Note"]) if i > 2 else "Collection", "name": "r%d" % i}, "links": [{"kind": 5, "dst_key": setup["key"]}], "grants": []}
        if i and rnd.random() < .5: d["links"].append({"kind": 5, "dst_key": "%s:r%d" % (mgr, rnd.randrange(min(i, 3)))})
        if rnd.random() < .4: d["links"].append({"kind": 5, "dst": rnd.choice(rooms)})
        for h in rnd.sample(holders, rnd.randrange(3)): d["grants"].append({"kind": rnd.choice((SEE, CHANGE)), "holder": h})
        recs.append(d)
    items = [setup] + recs
    rows = w.run_owner(OP, "SELECT core_apply_access(%s, %s)", (mgr, J(items)))[0][0]
    diff = w.run(OP, "SELECT core_apply_diff(%s, %s)", (mgr, J(items)))[0][0]
    ids = [x["id"] for x in diff["items"]]; there = [x for x in ids if w.rows("SELECT 1 FROM node WHERE id = %s", (x,))]
    before = sight(there + rooms + notes)
    names = {2: "see", 3: "change", 5: "in"}
    spoken = [dict(d, links=[dict(x, kind=names[x["kind"]]) for x in d["links"]], grants=[dict(x, kind=names[x["kind"]]) for x in d["grants"]]) for d in items]
    context.AGENT.dry = True
    try: plan = apply.run(OP, {"manager": mgr, "setup": spoken[0], "desired": spoken[1:]})
    finally: context.AGENT.dry = False
    apply.run(OP, {"manager": mgr, "setup": spoken[0], "desired": spoken[1:], "expect": plan["plan_sha256"]}); n += 1
    after = sight(ids + rooms + notes)
    below = {}
    for a, b in w.rows("SELECT node::text, anc::text FROM closure WHERE kind = 5"): below.setdefault(a, set()).add(b)
    bad += check(rows, before, after, side(), below); wrong += exact(rows, None, None)
C.add("1 after %d installs, every person whose sight or change moved was said" % n, not bad and n == 14, bad[:3])
C.add("1 and every row says what the holder has afterwards", not wrong, wrong[:3])

# 2
live = [{"src": a, "dst": b, "kind": k} for a, b, k in w.rows("SELECT src::text, dst::text, kind FROM link WHERE kind IN (2, 3, 5) AND by = %s AND src <> %s", (OP, OP))]
lost = [x for x in rnd.sample(live, 12) if x["kind"] != 5 or x["src"] in set(rooms + notes)]
rows = [dict(zip(("who", "record", "was", "now", "beneath"), r)) for r in w.rows("SELECT who::text, record::text, was, now, beneath FROM core_access_moves('[]', %s)", (J(lost),))]
every = [r[0] for r in w.rows("SELECT id::text FROM node WHERE body LIKE '%%Collection%%' OR body LIKE '%%Note%%'")]
before = sight(every); below = {}
for a, b in w.rows("SELECT node::text, anc::text FROM closure WHERE kind = 5"): below.setdefault(a, set()).add(b)
for x in lost: w.unlink(OP, x["src"], x["dst"], x["kind"])
C.add("2 the same for links that end", not check(rows, before, sight(every), side(), below) and not exact(rows, None, None) and any(RANK.get(r["now"], 9) < RANK.get(r["was"], 0) for r in rows), rows[:3])

# 3
G = w.one("SELECT core_operator_group()::text")
if G is None:
    G = w.run(OP, "SELECT id::text FROM core_node_key('operator:group', %s)", (J({"kind": "Group", "name": "operators"}),))[0][0]; w.link(OP, OP, G, MEMBER); G = w.one("SELECT core_operator_group()::text") or G
def rows_for(mgr, *recs):
    s = {"key": "setup:%s/1" % mgr, "body": {"kind": "Setup", "name": mgr, "version": 1, "shape": "Setup/1"}, "links": [], "grants": usual}
    return w.run_owner(OP, "SELECT core_apply_access(%s, %s)", (mgr, J([s] + list(recs))))[0][0]
usual = [{"kind": SEE, "holder": ALL}] + ([{"kind": CHANGE, "holder": G}] if G else [])
tool = lambda **k: dict({"key": "tool:Q/t", "body": {"kind": "Tool", "name": "t"}, "links": [{"kind": 5, "dst_key": "setup:Q/1"}], "grants": usual}, **k)
others = lambda rows: [r for r in rows if r["who"] != OP]
C.add("3 what every package brings is not said", others(rows_for("Q", tool())) == [], rows_for("Q", tool()))
C.add("3 a tool one more person changes is said", [(r["who"], r["now"]) for r in others(rows_for("Q", tool(grants=usual + [{"kind": CHANGE, "holder": people[0]}])))] == [(people[0], "change")], "")
C.add("3 a tool filed elsewhere is said", len(others(rows_for("Q", tool(links=[{"kind": 5, "dst": rooms[0]}])))) > 0, "")
C.add("3 a record of another sort that all see is said", [(r["who"], r["now"]) for r in others(rows_for("Q", tool(body={"kind": "Page", "name": "t"}))) if r["who"] == ALL] == [(ALL, "see")], "")
# 4
C.add("4 only an operator asks", w.act(people[0], "SELECT core_apply_access('Q', '[]')", c=w.su).startswith("refused"), "")
C.add("4 and the API's login may not call it", w.one("SELECT has_function_privilege('core_app', 'core_apply_access(text,jsonb)', 'EXECUTE')") is False, "")
finish("whose_access", C, "whose access an install moves is said, and nothing else")
