"""A node read that names fact kinds probes the kind index (core/sql/reading/one-record.sql). core_node_page with kinds runs
its fact page as a one-shot plan for those values: a kind the node holds few facts of is read through fact_kind_newest (node, kind, at,
id), a kind it holds many of from fact_pkey (node, id) newest first. The answers are the reference statement's (reading/page
compares them for every caller, kinds, before and limit); here: one node of 40,000 facts, the answers the same for a rare kind at the
far end, a dense kind, two kinds, before and an absent kind, read by the owner and by a reader who may only see (fact_see's change-only
filter), and the read of a rare kind touches a few buffers, not the node's facts. The cost of a dense kind is speed/dense_kind.py."""
import json
from lib import *
from kind_node import kind_node, buffers

su, app, w, A, R, N = kind_node("core_kind_probe"); C = Checks()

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

rare, plan = buffers(su, A, N, ["early"], 1)
C.add("a rare kind behind 40,000 newer facts is read in a few buffers (the kind index), not by walking the node's facts", rare is not None and rare < 60, (rare, plan[:400]))

# the same facts from the read of several nodes, and the newest fact of a kind that a condition is judged on
MANY = """SELECT facts FROM core_nodes_read(ARRAY[%(n)s]::uuid[], %(before)s::bigint, %(kinds)s::text[], %(flim)s, NULL, NULL, NULL, NULL, NULL, 1,
          false, false, false, NULL, NULL, NULL, 1)"""
for who, name in ((A, "the owner"), (R, "a reader who may only see")):
    for what, kinds, before, flim in cases:
        a = {"n": N, "before": before, "kinds": kinds, "flim": flim}
        got, ref = read(who, MANY, a), read(who, REF, a, su)
        C.add("%s, %s: several nodes in one call give the same facts" % (name, what), got == ref, (got[:200], ref[:200]))
NEWEST = "SELECT core_rec_facts('{}'::jsonb, %(n)s, ARRAY['run', 'early', 'nope'], %(chg)s, ARRAY(SELECT r.source FROM core_reserved_source r)) -> 'facts'"
for chg in (True, False):
    got = su.execute(NEWEST, {"n": N, "chg": chg}).fetchone()[0]
    ref = {k: su.execute("""SELECT f.body->'i' FROM fact f WHERE f.node = %s AND f.body->>'kind' = %s
                              AND (%s OR NOT core_fact_change_only(f.source, f.body, ARRAY(SELECT r.source FROM core_reserved_source r)))
                            ORDER BY f.at DESC, f.id DESC LIMIT 1""", (N, k, chg)).fetchone()[0] for k in ("run", "early")}
    C.add("the newest fact of each kind for a condition, %s" % ("all facts" if chg else "without the change-only ones"), {k: v["i"] for k, v in got.items()} == ref, (got, ref))

# a kind the node has 20,000 facts of: its newest is read without reading them all. Among many records of a few facts each,
# as in a real database: the planner then takes this node for one of them
su.execute("SET session_replication_role = replica")
su.execute("""INSERT INTO fact (node, body, source, by) SELECT n, jsonb_build_object('kind', CASE WHEN i %% 4 = 0 THEN 'run' ELSE 'mark' || i END), 'plain', %s
              FROM (SELECT gen_random_uuid() n, g FROM generate_series(1, 30000) g) x, generate_series(1, 4) i""", (A,))
su.execute("SET session_replication_role = origin"); su.execute("ANALYZE fact")
def touched(sql, a):
    with As(su, A) as c:
        c.execute(sql, a).fetchall()   # warm
        p = c.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql, a).fetchone()[0][0]["Plan"]
    return p["Shared Hit Blocks"] + p["Shared Read Blocks"]
one = {"n": N, "before": None, "kinds": ["run"], "flim": 1, "chg": True}
common = {name: touched(sql, one) for name, sql in (("core_node_page", PAGE), ("core_nodes_read", MANY), ("core_rec_facts", NEWEST))}
for name, most in (("core_node_page", 120), ("core_nodes_read", 160), ("core_rec_facts", 40)):
    C.add("%s reads the newest of 20,000 facts of a kind in at most %d buffers" % (name, most), common[name] <= most, common)
su.close(); app.close()
finish("kind_probe", C, "kind probe: a node read naming fact kinds answers as the reference statement does and reads a rare kind through the kind index (%s buffers behind 40,000 facts)" % rare,
       {"rare_buffers": rare, "common_buffers": common}, "one node of 40,000 facts")
