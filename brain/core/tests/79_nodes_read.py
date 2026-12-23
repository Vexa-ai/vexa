"""The one read of many nodes (core/sql/65-nodes-read.sql, schema step 55, Speed P3): GET /v1/nodes?ids= reads all its nodes with
core_nodes_read (and their far nodes with core_nodes_far) instead of NODE_ONE (and step 31's far read) once per node. Each compared
with what it replaces, both read from core/api as served, for every caller over every kind of access (direct grant, nested group,
collection, ended grant, a grant held by an ended group, change, hidden, no caller; every batch mixing seen and unseen ids):
  core_nodes_read(ids, ...) = NODE_ONE for each id, the ids the caller may not see absent; every pieces' limit and cursor, ended links
                              and grants, grants through collections, links to nodes the caller may or may not see, ended nodes
  core_nodes_far(nodes, far, ...) = step 31's far read (NODE_ENDS_FN) of each node's far nodes, every cap, kinds and scan
  PUBLIC may not execute either; core_link_win and core_grants_of are not core_app's."""
import ast, json, os, time
from lib import *

API = os.path.join(REPO, "core", "api")
def sql_consts(f, names):
    """the module's top-level string constants `names`, as served: built the way the module builds them (concatenation, replace)"""
    env = {}
    for n in ast.parse(open(os.path.join(API, f)).read()).body:
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name) and n.targets[0].id in names:
            env[n.targets[0].id] = eval(compile(ast.Expression(n.value), f, "eval"), {"__builtins__": {"len": len}}, env)
    return env
SRV = sql_consts("server.py", {"NODE_LINKS_WINDOW", "NODE_METER", "NODE_FILED", "NODE_REST", "NODE_ONE", "NODES_READ", "NODES_FAR", "NODE_ENDS_FN"})

su, app = fresh_db("core_nodes_read"); w = World("core_nodes_read", su, app); C = Checks()
A = w.person(9801, "owner"); B = w.person(9802, "member"); X = w.person(9803, "outsider"); D = w.person(9804, "ended holder")
E = w.person(9805, "changer"); Z = w.person(9806, "a few grants")
mk = lambda who, body: w.run(who, "SELECT core_node_new(%s)::text", (json.dumps(body),))[0][0]
G = mk(A, {"kind": "Group"}); G2 = mk(A, {"kind": "Group"})
w.join(A, B, G2); w.link(A, G2, G, MEMBER)                                       # B is in G2, G2 is in G
COL = mk(A, {"kind": "Collection"}); w.link(A, G, COL, SEE); w.link(A, E, COL, CHANGE)
ns = [mk(A, {"kind": "Card", "i": i}) for i in range(16)]
far = [mk(A, {"kind": ("Feature" if i % 2 else "Note"), "i": i, "t": "y" * (40 * i)}) for i in range(10)]
xs = [mk(X, {"kind": "Feature", "x": i}) for i in range(3)]                     # the outsider's own: never seen by the others
su.execute("SET session_replication_role = replica")
for i, n in enumerate(ns):
    if i % 4 == 0: w.link(A, G, n, SEE)
    elif i % 4 == 1: w.link(A, n, COL, IN)
    elif i % 4 == 2: w.link(A, D, n, SEE, "2100-01-01T00:00:00Z")
    if i % 3 == 0: w.link(A, E, n, CHANGE)
    if i % 5 == 0: w.link(A, Z, n, SEE)
    for j in range(12):
        su.execute("INSERT INTO fact (node, body, source, by) VALUES (%s, %s, %s, %s)",
                   (n, json.dumps({"kind": ("event", "state", "note")[j % 3], "j": j}), ("plain", "core", "confirm", "worker")[j % 4], A))
for i, f in enumerate(far):
    if i % 3: w.link(A, G, f, SEE)
    for j in range(4):
        su.execute("INSERT INTO fact (node, body, source, by) VALUES (%s, %s, %s, %s)", (f, json.dumps({"kind": ("event", "state")[j % 2], "j": j}), "plain", A))
su.execute("SET session_replication_role = origin")
for i, n in enumerate(ns):
    for k in range(i % 6): w.link(A, n, far[(i + k) % len(far)], 100 + k % 2)
    if i % 2: w.link(A, far[i % len(far)], n, 104)                                # links in as well as out
w.link(A, X, ns[1], SEE)
for i, x in enumerate(xs): w.link(X, x, ns[1], 100 + i)                          # into a node X sees, from nodes only X sees
w.link(A, ns[3], COL, IN); w.link(A, far[1], COL, IN)
w.must(A, "UPDATE link SET until = now() + interval '1 second' WHERE src = %s AND dst = %s AND kind = 2", (D, ns[2]))
w.run(A, "SELECT core_end(%s, 'test')", (far[3],)); w.run(A, "SELECT core_end(%s, 'test')", (ns[7],))
G3 = mk(A, {"kind": "Group"}); w.join(A, Z, G3); w.link(A, G3, ns[5], SEE); w.link(A, G3, ns[6], CHANGE)
w.run(A, "SELECT core_end(%s, 'test')", (G3,))                                  # an ended holder: its grants stay, marked holder_ended (C16)
time.sleep(1.2); su.execute("ANALYZE")
CALLERS = (A, B, X, D, E, G, Z, None)
IDS = ns + [far[0], far[3], COL, G, xs[0], "00000000-0000-0000-0000-0000000000ee"]

def rows(sql, caller, a):
    with As(app, caller) as c: return c.execute(sql, a).fetchall()
J = lambda x: json.dumps(x, sort_keys=True, default=str)
bad = {}; cases = {}
def same(name, o, n, ctx):
    cases[name] = cases.get(name, 0) + 1
    if o != n:
        bad[name] = bad.get(name, 0) + 1
        if bad[name] <= 2: print("DIFF", name, ctx, str(o)[:300], "|", str(n)[:300], flush=True)

def params(**k):
    a = {"before": None, "kinds": None, "flim": 50, "lk": None, "ek": None, "la": None, "la_dir": None, "la_kind": None, "la_id": None,
         "llim": 500, "lend": False, "gvia": False, "gend": False, "ga_dst": None, "ga_holder": None, "ga_kind": None, "glim": 100}
    a.update(k); return a
P = [params(), params(flim=1, llim=1, glim=1), params(kinds=["state"], before=10**12), params(gvia=True), params(lend=True, gend=True),
     params(lk=100, ek=["Feature"]), params(llim=0, glim=0), params(la="x", la_dir="out", la_kind=100, la_id=far[2]),
     params(la="x", la_dir="in", la_kind=104, la_id=far[0]), params(ga_dst=ns[0], ga_holder=E, ga_kind=3, gvia=True),
     params(lk=104), params(ek=["Note", "Group"], llim=3), params(lk=2), params(lk=5, lend=True), params(lk=3, gvia=True)]
R = lambda r: tuple(J(x) for x in r)
SEEN = set(); MIX = {}
for caller in CALLERS:
    for a in P:
        o = {}
        for i in IDS:
            r = rows(SRV["NODE_ONE"], caller, dict(a, n=i))
            if r: o[str(r[0][0])] = R(r[0])
        n = {str(r[0]): R(r) for r in rows(SRV["NODES_READ"], caller, dict(a, ids=IDS + [IDS[0]]))}
        if a is P[0]: MIX[caller] = set(n)
        for v in n.values():
            ls, gs, gh = json.loads(v[7]), json.loads(v[8]), json.loads(v[11])
            SEEN |= {"links"} if ls else set(); SEEN |= {"ended link"} if any(x.get("ended") for x in ls) else set()
            SEEN |= {"unreadable link"} if any(x.get("readable") is False for x in ls) else set()
            SEEN |= {"ended holder"} if any(x.get("holder_ended") for x in gs) else set()
            SEEN |= {"grants"} if gs else set(); SEEN |= {"hidden grants"} if gh else set(); SEEN |= {"ended node"} if json.loads(v[12]) else set()
            SEEN |= {"meter"} if json.loads(v[9]) else set(); SEEN |= {"filed_in"} if json.loads(v[10]) else set()
        same("core_nodes_read", o, n, (caller, {k: v for k, v in a.items() if v not in (None, False)}))
C.add("...the comparison saw links, ended links, unreadable links, grants, hidden grants, ended nodes and filed_in",
      {"links", "ended link", "unreadable link", "grants", "hidden grants", "ended node", "filed_in", "ended holder"} <= SEEN, sorted(SEEN))
C.add("...one batch mixed seen and unseen ids for every caller but none (the member, the outsider, the ended holder, a few grants)",
      all(0 < len(MIX.get(c, ())) < len(set(IDS)) for c in (A, B, X, D, E, Z)), {str(c)[:8]: len(MIX.get(c, ())) for c in CALLERS})
C.add("...the member sees through filing (in a Collection its group sees) and gets the same answer as the per-record read; a node it can't see is a 404 on both",
      {str(ns[1]), str(ns[9])} <= MIX[B] and str(ns[2]) not in MIX[B] and str(xs[0]) not in MIX[B], sorted(MIX[B])[:4])
# core_nodes_far: each node's far nodes, as step 31 reads them one node at a time
links = {}
for caller in CALLERS:
    for i in IDS:
        r = rows(SRV["NODE_ONE"], caller, dict(params(), n=i))
        if r and r[0][7]: links[(caller, str(r[0][0]))] = sorted({x["id"] for x in r[0][7]})
for caller in CALLERS:
    nodes = [n for (c, n) in links if c == caller]
    for lfk in (None, ["event"], ["state", "nope"]):
        for scan in (1, 200):
            for cap in (8 << 20, 300, 0):
                o = {n: [R(r) for r in rows(SRV["NODE_ENDS_FN"], caller, {"ids": links[(caller, n)], "cap": cap, "lfk": lfk, "lfscan": scan})] for n in nodes}
                got = {}
                for r in rows(SRV["NODES_FAR"], caller, {"nodes": [n for n in nodes for _ in links[(caller, n)]],
                                                          "far": [e for n in nodes for e in links[(caller, n)]], "cap": cap, "lfk": lfk, "lfscan": scan}):
                    got.setdefault(str(r[0]), []).append(R(r[1:]))
                same("core_nodes_far", {n: v for n, v in o.items() if v}, got, (caller, lfk, scan, cap))
for name in sorted(cases):
    C.add("%s: the same answer as what it replaces" % name, not bad.get(name), "%d cases, %d different" % (cases[name], bad.get(name, 0)))
C.add("the far comparison had far nodes for the owner and for others", sum(1 for (c, n) in links if c == A) > 5 and sum(1 for (c, n) in links if c == B) > 0)
for f in ("core_nodes_read(uuid[],bigint,text[],int,int,text[],text,smallint,uuid,int,boolean,boolean,boolean,uuid,uuid,smallint,int)",
          "core_nodes_far(uuid[],uuid[],bigint,text[],int)"):
    C.add("PUBLIC may not execute %s" % f.split("(")[0], w.one("SELECT has_function_privilege('public', %s, 'EXECUTE')", (f,)) is False)
for f in ("core_link_win(uuid,boolean,uuid,uuid[],int,text[],text,smallint,uuid,int,boolean)",
          "core_grants_of(uuid,uuid,uuid[],boolean,boolean,uuid,uuid,smallint,int)"):
    C.add("core_app may not execute %s (internal)" % f.split("(")[0], w.one("SELECT has_function_privilege('core_app', %s, 'EXECUTE')", (f,)) is False)
C.add("no answers without a caller", not rows(SRV["NODES_READ"], None, dict(params(), ids=IDS)))
su.close(); app.close()
finish("79_nodes_read", C, "nodes read: core_nodes_read and core_nodes_far answer exactly what NODE_ONE and step 31's far read answer one node at a time (%s)"
       % ", ".join("%s %d" % (k, v) for k, v in sorted(cases.items())), {"cases": cases, "different": bad},
       "core/sql at step 55; eight callers (owner, nested-group member, outsider, ended holder, changer, a group, a few grants, none)")
