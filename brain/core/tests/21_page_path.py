"""The page path (core/sql/43-page-path.sql, schema step 31, corefast.2): each new read compared with the statement it replaces, both read
from core/api as served, for every caller over every kind of access (direct grant, nested group, collection, ended grant, change, hidden,
no caller) and facts of every source fact_see treats apart (plain, 'core', 'core:...', 'consent', 'confirm', a reserved source, a worker's
run and non-run):
  core_node_page   = the head (core_may_see, core_may_change) + NODE_FACTS as core_app (fact_see per row), every kinds/before/limit
  core_node_ends   = NODE_ENDS + LAST_FACTS as core_app (the ends, the body cap, each end's last fact), every kinds/scan/cap
  core_stream      = the window's facts read as core_app under fact_see, in id order, every after/nodes/limit
  core_declared    = mcp.DECLARED as core_app, on the rows brain-api keeps (landed on the caller's side, or the operator's parent)
  /v1/count        = the statement before corefast.2 (core_may_see_any on every other end), both directions, ended and live grants
  core_access      = core_may_see / core_may_change per id; PUBLIC and core_app may not execute it."""
import ast, json, os, time
from lib import *

API = os.path.join(REPO, "core", "api")
def consts(f):
    return {n.targets[0].id: n.value.value for n in ast.parse(open(os.path.join(API, f)).read()).body if isinstance(n, ast.Assign)
            and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)}
SRV, MCP = consts("server.py"), consts("mcp.py")
HEAD = "SELECT v.id::text, v.body, v.rev, v.by::text, v.at, core_may_change(v.id) FROM node v WHERE v.id = %(n)s AND core_may_see(v.id)"
OLD_COUNT = ("SELECT count(*) FROM link l WHERE l.{b} = %(n)s AND l.kind = %(k)s AND l.{a} = ANY ((SELECT core_may_see_any(ARRAY("
             "SELECT x.{a} FROM link x WHERE x.{b} = %(n)s AND x.kind = %(k)s)))::uuid[])")
COUNT_FAST = SRV["COUNT_FAST"]
def new_count(d):
    if d == "in": return SRV["COUNT_SQL"].format(a="src", b="dst", fast="false", fastx="false")
    return SRV["COUNT_SQL"].format(a="dst", b="src", fast=COUNT_FAST.format(t="l"), fastx=COUNT_FAST.format(t="x"))

su, app = fresh_db("core_page_path"); w = World("core_page_path", su, app); C = Checks()
A = w.person(9701, "owner"); B = w.person(9702, "member"); X = w.person(9703, "outsider"); D = w.person(9704, "ended holder"); E = w.person(9705, "changer")
mk = lambda who, body: w.run(who, "SELECT core_node_new(%s)::text", (json.dumps(body),))[0][0]
G = mk(A, {"kind": "Group"}); G2 = mk(A, {"kind": "Group"})
w.join(A, B, G2); w.link(A, G2, G, MEMBER)                                       # B is in G2, G2 is in G
COL = mk(A, {"kind": "Collection"}); w.link(A, G, COL, SEE)
reserved = w.one("SELECT r.source FROM core_reserved_source r ORDER BY 1 LIMIT 1")
sources = ["plain", "core", "core:rule", "consent", "confirm", reserved, "worker", "worker"]
kinds = ["event", "state", "note", "run", "measure"]
ns = [mk(A, {"kind": "Card", "i": i}) for i in range(24)]
su.execute("SET session_replication_role = replica")
for i, n in enumerate(ns):
    if i % 4 == 0: w.link(A, G, n, SEE)
    elif i % 4 == 1: w.link(A, n, COL, IN)
    elif i % 4 == 2: w.link(A, D, n, SEE, "2100-01-01T00:00:00Z")
    if i % 3 == 0: w.link(A, E, n, CHANGE)
    for j in range(40):
        src = sources[(i + j) % len(sources)]; kd = kinds[(i * 7 + j) % len(kinds)]
        if src == "worker" and j % 2: kd = "run"
        su.execute("INSERT INTO fact (node, body, source, by) VALUES (%s, %s, %s, %s)", (n, json.dumps({"kind": kd, "j": j, "t": "x" * (j % 5)}), src, A))
su.execute("SET session_replication_role = origin")
PAGE = mk(A, {"kind": "Document", "name": "page"})
for n in ns: w.link(A, PAGE, n, 100)
w.link(A, G, PAGE, SEE); w.link(A, D, PAGE, SEE); w.link(A, E, PAGE, SEE)
w.must(A, "UPDATE link SET until = now() + interval '1 second' WHERE src = %s AND dst = %s AND kind = 2", (D, ns[2]))
time.sleep(1.2); su.execute("ANALYZE")
CALLERS = (A, B, X, D, E, G, None)

def rows(sql, caller, a, f=lambda r: r):
    with As(app, caller) as c: return [f(r) for r in c.execute(sql, a).fetchall()]
J = lambda x: json.dumps(x, sort_keys=True, default=str)
bad = {}; cases = {}
def same(name, o, n, ctx):
    cases[name] = cases.get(name, 0) + 1
    if o != n:
        bad[name] = bad.get(name, 0) + 1
        if bad[name] <= 2: print("DIFF", name, ctx, str(o)[:200], "|", str(n)[:200], flush=True)

# core_node_page
for caller in CALLERS:
    for node in ns + [PAGE, COL, G]:
        for kd in (None, ["event"], ["run", "note"], ["nope"]):
            for before, flim in ((None, 50), (None, 1), (10**12, 7), (None, 200)):
                a = {"n": node, "before": before, "kinds": kd, "flim": flim}
                h = rows(HEAD, caller, a)
                o = (h[0] + (J(rows(SRV["NODE_FACTS"], caller, a)[0][0]),)) if h else None
                p = rows(SRV["NODE_PAGE"], caller, a)
                n = (str(p[0][0]), p[0][1], p[0][2], str(p[0][3]), p[0][4], p[0][5], J(p[0][6])) if p else None
                same("core_node_page", o, n, (caller, node, kd, before, flim))
# core_node_ends
ids = sorted(ns + [COL, G, PAGE])
for caller in CALLERS:
    for lfk in (None, ["event"], ["state", "note"], ["run"], ["nope"]):
        for scan in (1, 7, 200):
            for cap in (8 << 20, 400, 0):
                o = rows(SRV["NODE_ENDS"], caller, {"ids": ids, "cap": cap}, lambda r: (str(r[0]), r[1], r[2], str(r[3]), r[4]))
                got = sorted(r[0] for r in o if r[1] is not None)
                ol = rows(SRV["LAST_FACTS"], caller, {"ids": got, "lfk": lfk, "lfscan": scan}, lambda r: (str(r[0]), J(r[1]), r[2])) if lfk and got else []
                ne = rows(SRV["NODE_ENDS_FN"], caller, {"ids": ids, "cap": cap, "lfk": lfk, "lfscan": scan})
                same("core_node_ends: ends", sorted(o), sorted((str(r[0]), r[1], r[2], str(r[3]), r[4]) for r in ne), (caller, cap))
                same("core_node_ends: last facts", ol, sorted((str(r[0]), J(r[5]), r[6]) for r in ne if r[5] is not None and r[1] is not None), (caller, lfk, scan, cap))
                if lfk:
                    oo = rows(SRV["LAST_FACTS"], caller, {"ids": ids, "lfk": lfk, "lfscan": scan}, lambda r: (str(r[0]), J(r[1]), r[2]))
                    nn = rows(SRV["LAST_FACTS_FN"], caller, {"ids": ids, "lfk": lfk, "lfscan": scan}, lambda r: (str(r[0]), J(r[1]), r[2]))
                    same("core_last_facts (re-bodied)", oo, nn, (caller, lfk, scan))
# core_stream: the whole history as one window, as core_app under fact_see
hi = w.one("SELECT pg_snapshot_xmin(pg_current_snapshot())::text::numeric"); lo = w.one("SELECT min(tx)::text::numeric FROM fact")
TRUTH = """SELECT f.id, f.node::text, f.body, f.source, f.by::text, f.at FROM fact f WHERE f.tx >= %(lo)s::text::xid8 AND f.tx < %(hi)s::text::xid8
  AND f.id > coalesce(%(after)s, 0) AND (%(nodes)s::uuid[] IS NULL OR f.node = ANY (%(nodes)s::uuid[])) ORDER BY f.id LIMIT %(lim)s"""
NEWS = "SELECT id, node::text, body, source, by::text, at FROM core_stream(%(lo)s, %(hi)s, now(), %(after)s, %(nodes)s::uuid[], %(lim)s)"
fid0 = w.one("SELECT min(id) FROM fact WHERE node = %s", (ns[5],))
for caller in CALLERS:
    for nodes in (None, ns[:6], [ns[3], X, PAGE]):
        for after, lim in ((None, 1000), (0, 7), (fid0, 100), (None, 1)):
            a = {"lo": lo, "hi": hi, "after": after, "nodes": nodes, "lim": lim}
            same("core_stream", rows(TRUTH, caller, a, lambda r: r[:2] + (J(r[2]),) + r[3:]), rows(NEWS, caller, a, lambda r: r[:2] + (J(r[2]),) + r[3:]), (caller, nodes is None, after, lim))
# /v1/count: owner's own grants out (live and ended), a group's grants, links in
w.link(A, A, ns[1], SEE); w.link(A, A, ns[2], SEE, "2100-01-01T00:00:00Z")
w.must(A, "UPDATE link SET until = now() + interval '1 second' WHERE src = %s AND dst = %s AND kind = 2", (A, ns[2])); time.sleep(1.2)
for caller in CALLERS:
    for node in (A, G, G2, D, E, PAGE, COL, ns[0]):
        for k in (SEE, CHANGE, 100, IN, MEMBER):
            for d, (aa, bb) in (("out", ("dst", "src")), ("in", ("src", "dst"))):
                a = {"n": node, "k": k, "gone": False}   # ended=0, as served by default
                same("/v1/count", rows(OLD_COUNT.format(a=aa, b=bb), caller, a), rows(new_count(d), caller, a), (caller, node, k, d))
# core_access = core_may_see / core_may_change, one id at a time
for caller in CALLERS:
    with As(su, caller) as c:   # core_access is not granted to core_app: read it as the owner role with the same caller
        c.execute("SET LOCAL ROLE core_owner")
        acc = {str(r[0]): r[1] for r in c.execute("SELECT id, chg FROM core_access(%s::uuid[])", (ids + [None, ids[0]],)).fetchall()}
    truth = {i: ch for i, s_, ch in rows("SELECT x::text, core_may_see(x), core_may_change(x) FROM unnest(%(i)s::uuid[]) x", caller, {"i": ids}) if s_}
    same("core_access", truth, acc, caller)
C.add("core_access is not executable by PUBLIC or core_app",
      not w.one("SELECT has_function_privilege('core_app', 'core_access(uuid[])', 'EXECUTE')"))

# core_declared: tools in setups and collections, landed on a group, on a person, on "all", the operator's parent, a shared collection
O = w.person(9706, "operator")
if not w.one("SELECT count(*) FROM core_operator_id"): su.execute("INSERT INTO core_operator_id (id) VALUES (%s)", (O,))
SH = mk(A, {"kind": "Collection", "name": "shared"}); w.link(A, G, SH, SEE)
par = {"landed_g": mk(A, {"kind": "Setup", "name": "lg", "version": 1}), "landed_a": mk(A, {"kind": "Collection", "name": "la", "version": 1}),
       "hidden": mk(A, {"kind": "Setup", "name": "h", "version": 1}), "op": mk(O, {"kind": "Setup", "name": "op", "version": 1}),
       "plain": mk(A, {"kind": "Setup", "name": "p", "version": 1})}
w.link(A, G, par["landed_g"], SEE); w.link(A, G, par["landed_g"], 110); w.link(A, par["landed_g"], SH, IN)
w.link(A, A, par["landed_a"], 110); w.link(A, G, par["plain"], SEE); w.link(A, G, par["hidden"], 110)
w.link(O, G, par["op"], SEE); w.link(O, E, par["op"], SEE)
for name, s in par.items():
    for t in range(3):
        owner = O if name == "op" else A
        T = mk(owner, {"kind": "Tool", "name": "%s_%d" % (name, t), "calls": []}); w.link(owner, T, s, IN)
        if t == 0: w.link(owner, G, T, SEE)
        if t == 1 and name != "hidden": w.link(owner, E, T, SEE)
DEC = lambda r: (str(r[0]), r[1], r[2], str(r[3]), r[4], r[5], r[6], r[7])
for caller in CALLERS:
    for sh in (SH, "00000000-0000-0000-0000-0000000000ff"):
        o = sorted(DEC(r) for r in rows(MCP["DECLARED"], caller, {"sh": sh}) if r[6] is not None or r[7])
        n = sorted(DEC(r) for r in rows(MCP["DECLARED_CALL"], caller, {"sh": sh}) if r[6] is not None or r[7])
        same("core_declared", o, n, (caller, sh))
C.add("...the tool list comparison had rows (the member sees landed tools, the changer the operator's)",
      len(rows(MCP["DECLARED_CALL"], B, {"sh": SH})) > 0 and len(rows(MCP["DECLARED_CALL"], E, {"sh": SH})) > 0)

for name in sorted(cases):
    C.add("%s: the same answer as the statement it replaces" % name, not bad.get(name), "%d cases, %d different" % (cases[name], bad.get(name, 0)))
for f in ("core_node_page(uuid,bigint,text[],int)", "core_node_ends(uuid[],bigint,text[],int)", "core_declared(uuid)"):
    C.add("PUBLIC may not execute %s" % f, w.one("SELECT has_function_privilege('public', %s, 'EXECUTE')", (f,)) is False)
C.add("no rows without a caller", not rows(SRV["NODE_PAGE"], None, {"n": PAGE, "before": None, "kinds": None, "flim": 5})
      and not rows(MCP["DECLARED_CALL"], None, {"sh": SH}))
su.close(); app.close()
finish("21_page_path", C, "page path: core_node_page, core_node_ends, core_stream, core_declared, core_access and /v1/count answer exactly what they replace (%s)"
       % ", ".join("%s %d" % (k, v) for k, v in sorted(cases.items())), {"cases": cases, "different": bad},
       "core/sql at step 31; seven callers (owner, nested-group member, outsider, ended holder, changer, a group, none); facts of every source")
