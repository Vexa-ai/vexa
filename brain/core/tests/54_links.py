"""links and grants listed as the walls show them (core/sql/46-links.sql, schema step 35), the walls themselves (08-walls.sql: the link
rows a caller can SELECT as core_app) as the oracle, on the core-company fixture plus owned_by links, a group holder with nested members,
an unreadable holder and an ended grant. The API's kind words (server.py KINDS, kind_of, kind_written) are loaded by ast.
1. Kind 6: owned_by, 6 and "6" read as 6; a kind-6 link lands with change on the source and sight of the target, and is refused without
   either; core_link_list lists it out from the source and in at the target; count and walk read it; ending it needs change on the source.
2. Kind 7 (keeps, since C9): keeps, 7 and "7" read as 7 and kind_written lets each through; a kind-7 link lands with change on the
   source and on the target, and is refused with see only on the target or without change on the source; core_link_list lists it out
   from the source and in at the target; ending it needs change on the source or on the target, and see on both ends ends nothing.
3. For every node, caller, kind (member, see, change, same-as, in, owned_by, 7, 100) and ended flag: core_link_list equals the link rows
   the caller can SELECT, less ended grants unless asked, in the window's order (out before in, then kind, then the other side's id).
4. Grants: core_grant_list equals the grant rows the caller can SELECT on x (and with via on each collection x is in that it may see),
   live unless asked; a changer of x gets every grant, holders it cannot read with readable false; core_grant_hidden is the rest,
   counted by kind and holder kind; a collection it may not see adds no row and no count.
5. Paging: links read on across a page ending on an owned_by link, grants across a see and a change grant from one holder: whole.
6. Defaults: no kind and no flag answers today's links (core_node_links) and today's grant rows less ended grants.
7. Cost: with COPY_DSN, core_link_list and core_grant_list on the node with the most grants, beside today's reads (not run otherwise).
8. The people behind a group holder: for a group G with a grant on x, core_link_list(G, member) as each caller equals the member rows
   into G it can SELECT; G's changer gets every member, unreadable ones readable false; a nested group is a group, and its own read
   lists its members; a caller that may not see G gets nothing."""
import ast, json, os, time
from lib import *

SRV = os.path.join(REPO, "core", "api", "server.py")
tree = ast.parse(open(SRV).read())


class Fail(Exception):
    def __init__(s, status, msg, **extra): s.status, s.msg, s.extra = status, msg, extra


ns = {"Fail": Fail}
exec(compile(ast.Module(body=[n for n in tree.body if (isinstance(n, ast.FunctionDef) and n.name in ("kind_of", "kind_written")) or
                              (isinstance(n, ast.Assign) and len(n.targets) == 1 and getattr(n.targets[0], "id", None) in ("KINDS", "KIND_WORDS"))],
                        type_ignores=[]), SRV, "exec"), ns)

su, app = fresh_db("core_links"); fixture("core-company", "core_links"); w = World("core_links", su, app); C = Checks()
cast = dict(su.execute("SELECT name, id::text FROM fx.cast").fetchall()); ROOT = cast["root"]
people = ["root", "admin_a", "admin_b", "outsider", "contractor"] + ["member_%d" % p for p in range(10, 22)]
mk = lambda who, body: w.run(who, "SELECT core_node_new(%s)::text", (body,))[0][0]
def rows(caller, sql, a=None):
    with As(app, caller) as c: return c.execute(sql, a).fetchall()
def may_see(caller, x): return rows(caller, "SELECT core_may_see(%s)", (x,))[0][0]

# the world: Ana owns a page and an owner; Ben is a stranger whose grant on the page Ana cannot read; a group with a nested group
A = w.person(9601, "Ana"); B = w.person(9602, "Ben"); M = w.person(9603, "Mo")
pg = mk(A, json.dumps({"kind": "Page"})); own = mk(A, json.dumps({"kind": "Company"})); other = mk(B, json.dumps({"kind": "Company"}))
G = mk(A, json.dumps({"kind": "Group", "name": "g"})); G2 = mk(A, json.dumps({"kind": "Group", "name": "g2"}))
w.join(A, M, G2); w.link(A, G2, G, MEMBER); w.join(A, B, G)                   # Mo in G2 in G; Ben in G
w.link(A, G, pg, SEE); w.link(A, cast["member_10"], pg, SEE)
w.must(A, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 3, '2000-01-01T00:00:00Z')", (cast["member_11"], pg))   # an ended change grant

# 1. kind 6
words = [ns["kind_of"](x) for x in ("owned_by", 6, "6")]
C.add("1. owned_by, 6 and \"6\" read as kind 6 (kind_of)", words == [6, 6, 6], words)
r1 = w.act(A, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 6)", (pg, own))
r2 = w.act(B, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 6)", (pg, other))           # Ben may not change the page
r3 = w.act(A, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 6)", (pg, other))           # Ana may not see Ben's company
C.add("...a kind-6 link lands with change on the source and sight of the target; without change, or without sight, it is refused",
      r1 == "done" and r2.startswith("refused") and r3.startswith("refused"), (r1, r2, r3))
out = rows(A, "SELECT id::text, kind, dir FROM core_link_list(%s, 6, NULL, NULL, NULL, NULL, 100, false)", (pg,))
inn = rows(A, "SELECT id::text, kind, dir FROM core_link_list(%s, 6, NULL, NULL, NULL, NULL, 100, false)", (own,))
C.add("...listed out from the source and in at the target", out == [(own, 6, "out")] and inn == [(pg, 6, "in")], (out, inn))
cnt = rows(A, "SELECT count(*) FROM link WHERE src = %s AND kind = 6", (pg,))[0][0]
stp = rows(A, "SELECT node::text FROM core_walk_step(%s, 6::smallint, true, NULL, 10, 100) WHERE seen", (pg,))
C.add("...count and walk read it", cnt == 1 and stp == [(own,)], (cnt, stp))
e1 = w.act(B, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 6", (pg, own))
e2 = w.act(A, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 6", (pg, own))
w.link(A, pg, own, 6)
C.add("...ending it needs change on the source (Ben: nothing ended; Ana: ended)", e1 != "done" and e2 == "done", (e1, e2))

# 2. kind 7 (keeps, since C9): added with change on both ends, ended with change on either end
words = [ns["kind_of"](x) for x in ("keeps", 7, "7")]
ref = []
for k in (7, "7", "keeps"):
    try: ns["kind_written"](k); ref.append(None)
    except Fail as e: ref.append(e.status)
C.add("2. keeps, 7 and \"7\" read as kind 7, and kind_written lets each through", words == [7, 7, 7] and ref == [None, None, None], (words, ref))
seen = mk(B, json.dumps({"kind": "Note"})); w.link(B, A, seen, SEE)               # Ana sees Ben's note, may not change it
k1 = w.act(A, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 7)", (pg, own))
k2 = w.act(A, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 7)", (pg, seen))          # see only on the target
k3 = w.act(B, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 7)", (pg, other))         # Ben may not change the page
C.add("...a kind-7 link lands with change on the source and on the target; with see only on the target, or without change on the source, it is refused",
      k1 == "done" and k2.startswith("refused") and k3.startswith("refused"), (k1, k2, k3))
out = rows(A, "SELECT id::text, kind, dir FROM core_link_list(%s, 7, NULL, NULL, NULL, NULL, 100, false)", (pg,))
inn = rows(A, "SELECT id::text, kind, dir FROM core_link_list(%s, 7, NULL, NULL, NULL, NULL, 100, false)", (own,))
C.add("...listed out from the source and in at the target", out == [(own, 7, "out")] and inn == [(pg, 7, "in")], (out, inn))
w.link(A, M, own, SEE)                                                               # Mo sees both ends (the page through G2 in G)
w.link(A, B, own, CHANGE)                                                            # Ben changes the target only
held = lambda: rows(A, "SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 7", (pg, own))[0][0]
gone = "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 7"
e1 = w.act(M, gone, (pg, own)); h1 = held()                                         # Mo: see on both ends
e2 = w.act(B, gone, (pg, own)); h2 = held()                                          # Ben: change on the target
w.link(A, pg, own, 7); w.link(A, M, pg, CHANGE); e3 = w.act(M, gone, (pg, own)); h3 = held()   # Mo: change on the source
C.add("...ending it needs change on the source or on the target: see on both ends ends nothing; change on either end ends it",
      e1 != "done" and h1 == 1 and e2 == "done" and h2 == 0 and e3 == "done" and h3 == 0, (e1, h1, e2, h2, e3, h3))
w.unlink(A, M, pg, CHANGE); w.unlink(A, B, own, CHANGE); w.unlink(A, M, own, SEE); w.unlink(B, A, seen, SEE)

# a few kind-100 links among the fixture's nodes, some to nodes a caller cannot see
m10 = cast["member_10"]; hid = mk(A, json.dumps({"kind": "Note"}))
for who, s, d in [(m10, cast["page_10_0"], cast["page_10_1"]), (m10, cast["page_10_0"], cast["handbook"]), (m10, cast["page_10_1"], pg),
                  (A, pg, hid), (A, hid, pg), (A, pg, pg)]:
    w.act(who, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 100) ON CONFLICT DO NOTHING", (s, d))

# 3. every node x caller x kind x ended against the walls
callers = [cast[p] for p in people] + [A, B, M]
nodes = [r[0] for r in su.execute("SELECT DISTINCT x::text FROM (SELECT src x FROM link UNION SELECT dst FROM link) s").fetchall()]
def walls(caller, x, k, ended):
    rs = rows(caller, "SELECT src::text, dst::text, kind, until FROM link WHERE (src = %s OR dst = %s) AND kind = %s", (x, x, k))
    live = lambda u: ended or k not in (2, 3) or u is None or u > NOW()
    o = sorted((d, k, "out") for s, d, kk, u in rs if s == x and live(u))
    i = sorted((s, k, "in") for s, d, kk, u in rs if d == x and live(u))
    return o + i
NOW = lambda: su.execute("SELECT now()").fetchone()[0]
calls = diff = 0; ex = []
for caller in callers:
    for x in nodes:
        seen = may_see(caller, x)
        for k in (1, 2, 3, 4, 5, 6, 7, 100):
            for ended in (False, True):
                got = [(str(i), kk, d) for i, kk, d in rows(caller, "SELECT id, kind, dir FROM core_link_list(%s, %s, NULL, NULL, NULL, NULL, 1000, %s)", (x, k, ended))]
                want = walls(caller, x, k, ended) if seen else []
                calls += 1
                if got != want:
                    diff += 1
                    if len(ex) < 3: ex.append((people[callers.index(caller)] if callers.index(caller) < len(people) else caller[:8], x[:8], k, ended, got[:2], want[:2]))
C.add("3. every node, caller, kind (1..7, 100) and ended flag: core_link_list equals the rows the walls let the caller SELECT, in the window's order",
      diff == 0, "%d calls, %d different: %s" % (calls, diff, ex))

# 4. grants
def holder_kind(h):
    if su.execute("SELECT 1 FROM core_identity WHERE id = %s", (h,)).fetchone(): return "person"
    return "group" if su.execute("SELECT 1 FROM closure WHERE anc = %s AND kind = 1", (h,)).fetchone() else "other"
gd = 0; gcalls = 0; chg_ok = True; gex = []
for caller in callers:
    for x in nodes:
        if not may_see(caller, x): continue
        for via in (False, True):
            for ended in (False, True):
                tg = [x] + ([r[0] for r in su.execute("SELECT anc::text FROM closure WHERE node = %s AND kind = 5", (x,)).fetchall() if may_see(caller, r[0])] if via else [])
                allg = su.execute("SELECT dst::text, src::text, kind, until FROM link WHERE dst = ANY(%s::uuid[]) AND kind IN (2, 3)", (tg,)).fetchall()
                allg = [g for g in allg if ended or g[3] is None or g[3] > NOW()]
                vis = {(d, s, k) for d, s, k, u in rows(caller, "SELECT dst::text, src::text, kind, until FROM link WHERE dst = ANY(%s::uuid[]) AND kind IN (2, 3)", (tg,))
                       if ended or u is None or u > NOW()}
                got = [(str(d), str(h), k, r) for d, h, k, r in rows(caller, "SELECT dst, holder, kind, readable FROM core_grant_list(%s, %s, %s, NULL, NULL, NULL, 1000)", (x, via, ended))]
                want = sorted((d, s, k, may_see(caller, s)) for d, s, k, u in allg if (d, s, k) in vis)
                hid = {(k, hk): n for k, hk, n in rows(caller, "SELECT kind, holder_kind, n FROM core_grant_hidden(%s, %s, %s)", (x, via, ended))}
                hw = {}
                for d, s, k, u in allg:
                    if (d, s, k) not in vis: hw[(k, holder_kind(s))] = hw.get((k, holder_kind(s)), 0) + 1
                gcalls += 1
                if got != want or hid != hw:
                    gd += 1
                    if len(gex) < 3: gex.append((caller[:8], x[:8], via, ended, got[:2], want[:2], hid, hw))
                if not via and rows(caller, "SELECT core_may_change(%s)", (x,))[0][0] and (len(got) != len(allg) or hid): chg_ok = False
C.add("4. grants: core_grant_list equals the grant rows the walls let the caller SELECT (via and ended both ways), readable as core_may_see; core_grant_hidden counts the rest by kind and holder kind",
      gd == 0, "%d calls, %d different: %s" % (gcalls, gd, gex))
st = rows(cast["member_10"], "SELECT holder::text, readable FROM core_grant_list(%s, false, false, NULL, NULL, NULL, 100)", (pg,))
sa = rows(A, "SELECT holder::text, readable FROM core_grant_list(%s, false, false, NULL, NULL, NULL, 100)", (pg,))
C.add("...a changer gets every grant on x (holders it cannot read with readable false), a see-only reader only what the walls show",
      chg_ok and any(r is False for h, r in sa) and len(sa) > len(st), (sa, st))

# 5. paging
w.link(A, pg, own, 101); w.link(A, pg, mk(A, json.dumps({"kind": "Company"})), 6)
full = rows(A, "SELECT id::text, kind, dir FROM core_link_list(%s, NULL, NULL, NULL, NULL, NULL, 1000, false)", (pg,))
full6 = rows(A, "SELECT id::text, kind, dir FROM core_link_list(%s, 6, NULL, NULL, NULL, NULL, 1000, false)", (pg,))
def page_links(k, lim):
    got, cur = [], (None, None, None)
    while True:
        r = rows(A, "SELECT id::text, kind, dir FROM core_link_list(%s, %s, NULL, %s, %s, %s, %s, false)", (pg, k, cur[0], cur[1], cur[2], lim))
        got += r
        if len(r) < lim: return got
        cur = (r[-1][2], r[-1][1], r[-1][0])
w.link(A, cast["member_12"], pg, SEE); w.link(A, cast["member_12"], pg, CHANGE)
gfull = rows(A, "SELECT dst::text, holder::text, kind FROM core_grant_list(%s, false, false, NULL, NULL, NULL, 1000)", (pg,))
gp, cur = [], (None, None, None)
while True:
    r = rows(A, "SELECT dst::text, holder::text, kind FROM core_grant_list(%s, false, false, %s, %s, %s, 1)", (pg,) + cur); gp += r
    if not r: break
    cur = r[-1]
C.add("5. paging: owned_by links read one at a time, and every link two at a time, are whole; grants one at a time across a see and a change from one holder are whole",
      page_links(6, 1) == full6 and len(full6) == 2 and page_links(None, 2) == full and gp == gfull and
      sum(1 for d, h, k in gfull if h == cast["member_12"]) == 2, (len(full6), len(full), len(gfull)))

# 6. defaults
dd = 0
for caller in callers[:8]:
    for x in nodes:
        a1 = rows(caller, "SELECT id, kind, dir FROM core_link_list(%s, NULL, NULL, NULL, NULL, NULL, 1000, false)", (x,))
        a2 = rows(caller, "SELECT id, kind, dir FROM core_node_links(%s, NULL, NULL, NULL, NULL, NULL, 1000)", (x,))
        g1 = sorted((str(h), k) for h, k in rows(caller, "SELECT holder, kind FROM core_grant_list(%s, false, false, NULL, NULL, NULL, 1000)", (x,)))
        g2 = sorted((str(s), k) for s, k, u in rows(caller, "SELECT src, kind, until FROM link WHERE dst = %s AND kind BETWEEN 2 AND 3", (x,)) if u is None or u > NOW())
        dd += a1 != a2 or (may_see(caller, x) and g1 != g2)
C.add("6. defaults: no kind and no flag answer today's links (core_node_links) and today's grant rows less ended ones", dd == 0, "%d different" % dd)
C.add("...the ended change grant is left out by default and listed with ended", (cast["member_11"], 3) not in
      [(str(h), k) for h, k in rows(A, "SELECT holder, kind FROM core_grant_list(%s, false, false, NULL, NULL, NULL, 100)", (pg,))] and (cast["member_11"], 3) in
      [(str(h), k) for h, k in rows(A, "SELECT holder, kind FROM core_grant_list(%s, false, true, NULL, NULL, NULL, 100)", (pg,))])

# 7. cost on a copy (only with COPY_DSN)
cost = None
if os.environ.get("COPY_DSN"):
    import psycopg
    with psycopg.connect(os.environ["COPY_DSN"]) as cp:
        x = cp.execute("SELECT dst FROM link WHERE kind IN (2, 3) GROUP BY dst ORDER BY count(*) DESC LIMIT 1").fetchone()[0]
        op = cp.execute("SELECT core_operator()").fetchone()[0]
        with cp.transaction():
            cp.execute("SET LOCAL ROLE core_app"); cp.execute("SELECT set_config('core.caller', %s, true)", (str(op),))
            t = time.perf_counter(); cp.execute("SELECT count(*) FROM core_grant_list(%s, false, false, NULL, NULL, NULL, 1000)", (x,)); new = time.perf_counter() - t
            t = time.perf_counter(); cp.execute("SELECT count(*) FROM link WHERE dst = %s AND kind BETWEEN 2 AND 3", (x,)); old = time.perf_counter() - t
        cost = {"node": str(x), "grants_ms": round(new * 1000, 2), "today_ms": round(old * 1000, 2)}
C.add("7. cost on a copy: %s" % ("measured" if cost else "not run (COPY_DSN unset)"), True, cost)

# 8. the people behind a group holder
md = 0; mcalls = 0
for caller in callers:
    for g in (G, G2):
        got = [(str(i), r) for i, k, d, r in rows(caller, "SELECT id, kind, dir, readable FROM core_link_list(%s, 1, NULL, NULL, NULL, NULL, 1000, false)", (g,)) if d == "in"]
        want = sorted((s, may_see(caller, s)) for s, d, k, u in rows(caller, "SELECT src::text, dst::text, kind, until FROM link WHERE dst = %s AND kind = 1", (g,))) if may_see(caller, g) else []
        mcalls += 1; md += got != want
inG = [(str(i), r) for i, k, d, r in rows(A, "SELECT id, kind, dir, readable FROM core_link_list(%s, 1, NULL, NULL, NULL, NULL, 1000, false)", (G,)) if d == "in"]
inG2 = [str(i) for i, k, d in rows(A, "SELECT id, kind, dir FROM core_link_list(%s, 1, NULL, NULL, NULL, NULL, 1000, false)", (G2,)) if d == "in"]
C.add("8. members into a group, as each caller: exactly the member rows the walls let it SELECT; one that may not see the group gets nothing", md == 0, "%d calls, %d different" % (mcalls, md))
C.add("...G's changer gets every member (Ben, unreadable to Ana: readable false); the nested group is listed, and its own read lists Mo",
      set(inG) >= {(B, False), (G2, True)} and inG2 == [M], (inG, inG2))
su.close(); app.close()
finish("54_links", C, "links and grants as the walls show them: %d link windows and %d grant reads equal the walls' rows" % (calls, gcalls),
       {"link_calls": calls, "grant_calls": gcalls, "member_calls": mcalls, "cost": cost},
       "core-company plus owned_by links, a nested group, an unreadable holder and an ended grant; core_app through the walls; COPY_DSN unset unless named")
