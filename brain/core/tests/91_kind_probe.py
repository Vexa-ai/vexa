"""A node read that names fact kinds probes the kind index (schema step 69, core/sql/43-page-path.sql). core_node_page with kinds runs
its fact page as a one-shot plan for those values: a kind the node holds few facts of is read through fact_kind_newest (node, kind, at,
id), a kind it holds many of from fact_pkey (node, id) newest first, as before. The answers are the reference statement's (21_page_path
compares them for every caller, kinds, before and limit); here: one node of 40,000 facts, the answers the same for a rare kind at the
far end, a dense kind, two kinds, before and an absent kind, read by the owner and by a reader who may only see (fact_see's change-only
filter), and the read of a rare kind touches a few buffers, not the node's facts."""
import json, re
from lib import *

su, app = fresh_db("core_kind_probe"); w = World("core_kind_probe", su, app); C = Checks()
A = w.person(9801, "owner"); R = w.person(9802, "reader")
mk = lambda who, body: w.run(who, "SELECT core_node_new(%s)::text", (json.dumps(body),))[0][0]
N = mk(A, {"kind": "Card"}); w.link(A, R, N, SEE)
su.execute("SET session_replication_role = replica")
su.execute("""INSERT INTO fact (node, body, source, by) SELECT %s, jsonb_build_object('kind', 'early', 'i', i), 'plain', %s FROM generate_series(1, 30) i""", (N, A))
su.execute("""INSERT INTO fact (node, body, source, by)
              SELECT %s, jsonb_build_object('kind', CASE WHEN i %% 2 = 0 THEN 'mark' || (i %% 500) ELSE 'run' END, 'i', i),
                     CASE WHEN i %% 7 = 0 THEN 'core' ELSE 'plain' END, %s FROM generate_series(1, 39970) i ORDER BY i""", (N, A))
su.execute("SET session_replication_role = origin"); su.execute("ANALYZE fact")

PAGE = "SELECT facts FROM core_node_page(%(n)s, %(before)s::bigint, %(kinds)s::text[], %(flim)s)"
REF = """SELECT coalesce(json_agg(f ORDER BY f.id DESC), '[]') FROM (SELECT f.id, f.body, f.source, f.by, f.at FROM fact f
          WHERE f.node = %(n)s AND (%(before)s::bigint IS NULL OR f.id < %(before)s) AND (%(kinds)s::text[] IS NULL OR f.body->>'kind' = ANY (%(kinds)s))
            AND (core_may_change(%(n)s) OR NOT core_fact_change_only(f.source, f.body, ARRAY(SELECT r.source FROM core_reserved_source r)))
          ORDER BY f.id DESC LIMIT %(flim)s) f"""
def read(caller, sql, a, c0=None):
    with As(c0 or app, caller) as c: return json.dumps(c.execute(sql, a).fetchone()[0], sort_keys=True, default=str)
mid = w.one("SELECT id FROM fact WHERE node = %s ORDER BY id DESC OFFSET 20000 LIMIT 1", (N,))
cases = [("a rare kind at the far end, limit 1", ["early"], None, 1), ("a rare kind, limit 50", ["early"], None, 50),
         ("a dense kind, limit 200", ["run"], None, 200), ("two kinds", ["early", "mark7"], None, 100),
         ("a dense kind below before", ["run"], mid, 50), ("a rare kind below before", ["mark8"], mid, 10),
         ("an absent kind", ["nope"], None, 50), ("a kind of change-only facts (core)", ["mark14"], None, 20), ("no kinds", None, None, 50)]
for who, name in ((A, "the owner"), (R, "a reader who may only see")):
    for what, kinds, before, flim in cases:
        a = {"n": N, "before": before, "kinds": kinds, "flim": flim}
        got, ref = read(who, PAGE, a), read(who, REF, a, su)   # the reference as the owner role, the caller set (fact_see by hand)
        C.add("%s, %s: the same facts as the reference statement" % (name, what), got == ref and (kinds == ["nope"] or got != "[]"), (got[:200], ref[:200]))

def buffers(kinds, flim):
    with As(su, A) as c:
        c.execute("SELECT * FROM core_node_page(%s, NULL, %s::text[], %s)", (N, kinds, flim)).fetchall()   # warm
        plan = "\n".join(r[0] for r in c.execute("EXPLAIN (ANALYZE, BUFFERS) SELECT * FROM core_node_page(%s, NULL, %s::text[], %s)", (N, kinds, flim)).fetchall())
    m = re.search(r"Buffers: shared hit=(\d+)(?: read=(\d+))?", plan)
    return int(m.group(1)) + int(m.group(2) or 0) if m else None, plan
rare, plan = buffers(["early"], 1)
C.add("a rare kind behind 40,000 newer facts is read in a few buffers (the kind index), not by walking the node's facts", rare is not None and rare < 60, (rare, plan[:400]))
dense, plan = buffers(["run"], 200)
C.add("a dense kind's newest 200 stay a short walk of fact_pkey", dense is not None and dense < 80, (dense, plan[:400]))
su.close(); app.close()
finish("91_kind_probe", C, "kind probe: a node read naming fact kinds answers as before and reads a rare kind through the kind index (%s buffers behind 40,000 facts; a dense kind %s)" % (rare, dense),
       {"rare_buffers": rare, "dense_buffers": dense}, "core/sql at step 69; one node of 40,000 facts")
