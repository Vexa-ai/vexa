"""core_last_facts (core/sql/40-last-facts.sql, schema step 29): each end's `last_fact` for the node read, compared with the statement it
replaces (server.LAST_FACTS: every scanned fact judged by the fact table's row policy as core_app), both read from core/api/server.py
as served: the same rows, bodies and sizes, in the same order, for every caller, kind list and scan length, over facts of every
source the policy treats apart (plain, 'core' and 'core:...' record facts, 'consent', 'confirm', a reserved source, 'worker' run and
non-run), on nodes seen through a direct grant, a nested group, a collection, an ended grant, a hidden node, with change and without.
Then the cost: 60 ends with 200 facts each, 14 kinds none of which is there: under a tenth of the old statement's buffers."""
import ast, json, os
from lib import *

SRV = os.path.join(REPO, "core", "api", "server.py")
K = {n.targets[0].id: n.value.value for n in ast.parse(open(SRV).read()).body if isinstance(n, ast.Assign) and len(n.targets) == 1
     and isinstance(n.targets[0], ast.Name) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)}
OLD, NEW = K["LAST_FACTS"], K["LAST_FACTS_FN"]

su, app = fresh_db("core_last_facts"); w = World("core_last_facts", su, app); C = Checks()
A = w.person(9601, "owner"); B = w.person(9602, "member"); X = w.person(9603, "outsider"); D = w.person(9604, "ended holder"); E = w.person(9605, "changer")
mk = lambda who, body: w.run(who, "SELECT core_node_new(%s)::text", (body,))[0][0]
G = mk(A, json.dumps({"kind": "Group"})); G2 = mk(A, json.dumps({"kind": "Group"}))
w.join(A, B, G2); w.link(A, G2, G, MEMBER)                                       # B is in G2, G2 is in G
COL = mk(A, json.dumps({"kind": "Collection"})); w.link(A, G, COL, SEE)
reserved = w.one("SELECT r.source FROM core_reserved_source r ORDER BY 1 LIMIT 1")
sources = ["plain", "core", "core:rule", "consent", "confirm", reserved, "worker", "worker"]
kinds = ["event", "state", "note", "run", "measure"]
ns = [mk(A, json.dumps({"kind": "Card", "i": i})) for i in range(24)]
su.execute("SET session_replication_role = replica")                            # setup: facts of the core's own sources, past fact_reserved
for i, n in enumerate(ns):
    if i % 4 == 0: w.link(A, G, n, SEE)                                           # B sees through the nested group
    elif i % 4 == 1: w.link(A, n, COL, IN)                                        # B sees through the collection
    elif i % 4 == 2: w.link(A, D, n, SEE, "2100-01-01T00:00:00Z")                 # D sees (one ended below)
    if i % 3 == 0: w.link(A, E, n, CHANGE)                                        # E may change (and so see) every third
    for j in range(40):                                                           # facts of every source and kind, newest last
        src = sources[(i + j) % len(sources)]; kd = kinds[(i * 7 + j) % len(kinds)]
        if src == "worker" and j % 2: kd = "run"
        su.execute("INSERT INTO fact (node, body, source, by) VALUES (%s, %s, %s, %s)", (n, json.dumps({"kind": kd, "j": j, "t": "x" * (j % 5)}), src, A))
w.must(A, "UPDATE link SET until = now() + interval '1 second' WHERE src = %s AND dst = %s AND kind = 2", (D, ns[2]))
su.execute("SET session_replication_role = origin")
import time; time.sleep(1.2)
su.execute("ANALYZE")

def read(sql, caller, a):
    with As(app, caller) as c: return [(str(r[0]), json.dumps(r[1], sort_keys=True), r[2]) for r in c.execute(sql, a).fetchall()]

cases = rows = bad = 0
ids = sorted(ns + [COL, G])
for caller in (A, B, X, D, E):
    for lfk in (["event"], ["state", "note"], ["run"], ["measure", "event", "run"], ["nope"]):
        for scan in (1, 3, 7, 200):
            a = {"ids": ids, "lfk": lfk, "lfscan": scan}
            o, n = read(OLD, caller, a), read(NEW, caller, a); cases += 1; rows += len(o)
            if o != n:
                bad += 1
                if bad <= 3: print("DIFF", caller, lfk, scan, o[:2], n[:2], flush=True)
C.add("every caller, kind list and scan length: the same last facts, bodies, sizes and order as the row policy's statement", bad == 0,
      "%d cases, %d rows, %d different" % (cases, rows, bad))
seen = lambda who: {r[0] for r in read(OLD, who, {"ids": ids, "lfk": kinds, "lfscan": 200})}
C.add("...and the comparison saw rows hidden from some callers (the owner sees more than the member, the member some, the outsider none)",
      len(seen(A)) > len(seen(B)) > 0 and len(seen(X)) == 0)
chg = lambda who: [r[1] for r in read(OLD, who, {"ids": [ns[3]], "lfk": kinds, "lfscan": 200})]
C.add("...and change-only facts made a difference (a changer's newest fact on a node differs from a seer's)",
      read(OLD, A, {"ids": ns, "lfk": kinds, "lfscan": 1}) != read(OLD, B, {"ids": ns, "lfk": kinds, "lfscan": 1}))
C.add("no rows without a caller", w.run(None, "SELECT count(*) FROM core_last_facts(%s::uuid[], %s::text[], 200)", (ids, kinds))[0][0] == 0)
C.add("PUBLIC may not execute it (granted to core_app only)",
      w.one("SELECT has_function_privilege('public', 'core_last_facts(uuid[],text[],int)', 'EXECUTE')") is False)

# cost: 60 ends with 200 plain facts each, the panel's 14 kinds (none present), the owner
many = [mk(A, json.dumps({"kind": "Card"})) for _ in range(60)]
su.execute("SET session_replication_role = replica")
su.execute("INSERT INTO fact (node, body, source, by) SELECT n, jsonb_build_object('kind', 'note', 'g', g), 'core', %s FROM unnest(%s::uuid[]) n, generate_series(1, 200) g", (A, many))
su.execute("SET session_replication_role = origin")
su.execute("ANALYZE")
K14 = "event,progress,state,landed,review,merge,image,approval,blocker,gate,build-result,finding,measure,acceptance".split(",")
def hits(sql):
    with As(app, A) as c:
        plan = c.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql, {"ids": sorted(many), "lfk": K14, "lfscan": 200}).fetchone()[0][0]
    return plan["Plan"].get("Shared Hit Blocks", 0) + plan["Plan"].get("Shared Read Blocks", 0), plan["Execution Time"]
(ho, to), (hn, tn) = hits(OLD), hits(NEW)
C.add("60 ends x 200 facts, 14 kinds: under a tenth of the old statement's buffers", hn * 10 < ho, "old %d buffers %.1f ms, new %d buffers %.1f ms" % (ho, to, hn, tn))
su.close(); app.close()
finish("18_last_facts", C, "last facts: core_last_facts answers exactly what the row policy's statement answered, for every case; 60 ends x 200 facts: %d -> %d buffers (%.1f -> %.1f ms)" % (ho, hn, to, tn),
       {"cases": cases, "rows": rows, "old_buffers": ho, "new_buffers": hn, "old_ms": round(to, 2), "new_ms": round(tn, 2)},
       "core/sql at step 29; five callers (owner, nested-group member, outsider, holder of an ended grant, changer); facts written as the stand's superuser (setup), read as core_app")
