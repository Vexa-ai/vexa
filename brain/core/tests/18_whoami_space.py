"""whoami's space and count's other ends (core/api/server.py SPACE and count): the statements as served against plain ones that say
the same (core_may_see on every granted node, whole bodies grouped before LIMIT; core_may_see once per counted link), for
callers holding grants directly, through a nested group, through a collection, an ended grant, none; then a caller holding 10,000
grants: the space within a time bound and under a fifth of the plain statement's time. Read as core_app, as brain-api reads.
The plain statement orders as the space does: held directly first, then the newest grant first (the grant link's seq), not by id."""
import ast, json, os, time
from lib import *
from api_text import api_text

K = {n.targets[0].id: n.value.value for n in ast.parse(api_text("request", "records")).body if isinstance(n, ast.Assign) and len(n.targets) == 1
     and isinstance(n.targets[0], ast.Name) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)}
NEW = K["SPACE"]
OLD = ("SELECT z.id, z.b, z.mine FROM (SELECT n.id, left(n.body, 200) AS b, min(CASE WHEN l.src = %(me)s::uuid THEN 0 ELSE 1 END) AS mine,"
       " max(l.seq) AS s FROM node n JOIN link l ON l.dst = n.id AND l.kind IN (2, 3) AND l.src = ANY(%(h)s::uuid[])"
       " WHERE core_may_see(n.id) GROUP BY n.id, n.body ORDER BY mine, s DESC LIMIT 100) z ORDER BY z.mine, z.s DESC")
src = api_text("request", "records")
C = Checks()
C.add("count reads the other ends with one core_may_see_any, never core_may_see per link", "AND core_may_see(src)" not in src and "AND core_may_see(dst)" not in src and "core_may_see_any(ARRAY(" in src)
def count_new(d):
    a, b = ("src", "dst") if d == "in" else ("dst", "src")
    return ("SELECT count(*) FROM link l WHERE l.%s = %%(n)s AND l.kind = %%(k)s AND l.%s = ANY ((SELECT core_may_see_any(ARRAY("
            "SELECT x.%s FROM link x WHERE x.%s = %%(n)s AND x.kind = %%(k)s)))::uuid[])" % (b, a, a, b))
COUNT_OLD = {"in": "SELECT count(*) FROM link WHERE dst = %(n)s AND kind = %(k)s AND core_may_see(src)",
             "out": "SELECT count(*) FROM link WHERE src = %(n)s AND kind = %(k)s AND core_may_see(dst)"}

su, app = fresh_db("core_whoami_space"); w = World("core_whoami_space", su, app)
A = w.person(9701, "owner"); B = w.person(9702, "member"); X = w.person(9703, "outsider"); D = w.person(9704, "ended holder")
mk = lambda who, body: w.run(who, "SELECT core_node_new(%s)::text", (body,))[0][0]
G = mk(A, json.dumps({"kind": "Group"})); G2 = mk(A, json.dumps({"kind": "Group"}))
w.join(A, B, G2); w.link(A, G2, G, MEMBER)
COL = mk(A, json.dumps({"kind": "Collection"})); w.link(A, G, COL, SEE)
ns = [mk(A, json.dumps({"kind": "Card", "i": i, "t": "x" * (i * 13 % 300)})) for i in range(150)]
for i, n in enumerate(ns):
    if i % 3 == 0: w.link(A, G, n, SEE)
    elif i % 3 == 1: w.link(A, n, COL, IN)
    if i % 5 == 0: w.link(A, D, n, SEE, "2100-01-01T00:00:00Z")
    if i % 7 == 0: w.link(A, B, n, SEE)
    w.link(A, ns[(i * 11) % 150], n, 120)
for n in ns[:15:5]: w.must(A, "UPDATE link SET until = now() + interval '1 second' WHERE src = %s AND dst = %s AND kind = 2", (D, n))
w.must(A, "UPDATE link SET until = now() + interval '1 second' WHERE src = %s AND dst = %s AND kind = 2", (G, ns[3]))
time.sleep(1.2); su.execute("ANALYZE")

def h(c, who):
    g = [str(r[0]) for r in c.execute("SELECT unnest(core_groups())").fetchall()]
    return {"me": who, "h": [who] + [x for x in g if x not in (who, ALL)], "gone": False}   # ended=0, as served by default
def space(sql, who):
    with As(app, who) as c:
        c.execute("SET LOCAL jit = off")
        return [(str(r[0]), r[1], r[2]) for r in c.execute(sql, h(c, who)).fetchall()]
bad = rows = 0
for who in (A, B, X, D):
    o, n = space(OLD, who), space(NEW, who); rows += len(o); bad += o != n
    if o != n: print("DIFF space", who, o[:2], n[:2], flush=True)
C.add("whoami space: the same 100 nodes, bodies and order as the plain statement for every caller", bad == 0, "%d callers, %d rows" % (4, rows))
L = [len(space(OLD, x)) for x in (A, B, X)]
C.add("...and the callers saw different spaces (owner > member > outsider)", L[0] > L[1] > L[2], "owner %d, member %d, outsider %d" % tuple(L))
cb = cases = 0
for who in (A, B, X, D):
    for nd in [A, G, COL] + ns[:12]:
        for k in (1, 2, 3, 5, 120):
            for d in ("in", "out"):
                with As(app, who) as c:
                    o = c.execute(COUNT_OLD[d], {"n": nd, "k": k}).fetchone()[0]; m = c.execute(count_new(d), {"n": nd, "k": k, "gone": False}).fetchone()[0]
                cases += 1; cb += o != m
C.add("count: the same number as the plain statement, every caller, node, kind and direction", cb == 0, "%d cases" % cases)

# a caller holding 10,000 grants directly
w.run(A, "SELECT count(*) FROM (SELECT core_node_new('{\"kind\":\"Note\"}') FROM generate_series(1, 10000)) s")
su.execute("ANALYZE")
held = w.one("SELECT count(*) FROM link WHERE src = %s AND kind IN (2, 3)", (A,))
def timed(sql, jit):
    with As(app, A) as c:
        if not jit: c.execute("SET LOCAL jit = off")
        a = h(c, A); t = time.perf_counter(); r = c.execute(sql, a).fetchall(); return (time.perf_counter() - t) * 1000, r
(to, ro), (tn, rn) = timed(OLD, True), min(timed(NEW, False) for _ in range(3))
C.add("10,000-grant caller: the same space", [tuple(map(str, x)) for x in ro] == [tuple(map(str, x[:3])) for x in rn], "%d grants held" % held)
C.add("10,000-grant caller: the space in under 500 ms and under a fifth of the plain statement", tn < 500 and tn * 5 < to, "plain %.0f ms, served %.0f ms" % (to, tn))
su.close(); app.close()
finish("18_whoami_space", C, "whoami space and count: the same answers as the plain statements; a 10,000-grant caller's space %.0f -> %.0f ms" % (to, tn),
       {"rows": rows, "count_cases": cases, "grants": held, "old_ms": round(to), "new_ms": round(tn)},
       "four callers (owner, nested-group member, outsider, holder of ended grants); core_app through the walls; the plain statement with the server's default jit, the served one with jit off as served")
