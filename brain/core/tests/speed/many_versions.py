"""The tools a caller is offered do not cost more with a poor plan: a brain keeps every version of a setup (core/sql/packages/tools.sql).
VERSIONS versions (1,500 unless set) of 30 setups. Of the first 18 setups each version holds 12 records and no tool; the others share 500 tools,
each filed in every version since the one that brought it.
  1 core_declared offers the tools of the newest version of each setup and no other;
  2 with no hash and no merge join, as a plan that guesses few rows would have it, it takes at most twice the time, 50 ms more."""
import json, os, statistics, time
from lib import *

w = World("core_many_versions"); C = Checks(); N = int(os.environ.get("VERSIONS", "1500")); NAMES, PLAIN, TOOLS = 30, 18, 500
OP = w.person(9700, json.dumps({"kind": "Person", "name": "operator"})); w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
person = w.person(9701, json.dumps({"kind": "Person", "name": "p"}))
with w.su.transaction():
    w.su.execute("SET LOCAL session_replication_role = replica")
    w.su.execute("CREATE TEMP TABLE v AS SELECT gen_random_uuid() AS id, 's' || g %% %s AS name, 1 + g / %s AS version FROM generate_series(0, %s) g", (NAMES, NAMES, N - 1))
    w.su.execute("CREATE TEMP TABLE t AS SELECT gen_random_uuid() AS id, 's' || %s + g %% %s AS name, 1 + g %% %s AS since, g FROM generate_series(0, %s) g", (PLAIN, NAMES - PLAIN, N // NAMES, TOOLS - 1))
    w.su.execute("CREATE TEMP TABLE r AS SELECT gen_random_uuid() AS id, v.id AS setup FROM v, generate_series(1, 12) WHERE substr(v.name, 2)::int < %s", (PLAIN,))
    w.su.execute("INSERT INTO node (id, body, by) SELECT id, '{\"kind\": \"View\"}', %s FROM r", (OP,))
    w.su.execute("INSERT INTO node (id, body, by) SELECT id, json_build_object('kind', 'Setup', 'name', name, 'version', version, 'rules', repeat('r', 1500))::text, %s FROM v", (OP,))
    w.su.execute("INSERT INTO node (id, body, by) SELECT id, json_build_object('kind', 'Tool', 'name', 't' || g)::text, %s FROM t", (OP,))
    w.su.execute("INSERT INTO node_head (node, kind, bytes, at, seq) SELECT n.id, b2_json(n.body)->>'kind', octet_length(n.body), n.at, n.seq FROM node n ON CONFLICT DO NOTHING")
    w.su.execute("INSERT INTO link (src, dst, kind, by) SELECT t.id, v.id, 5, %s FROM t JOIN v ON v.name = t.name AND v.version >= t.since", (OP,))
    w.su.execute("INSERT INTO link (src, dst, kind, by) SELECT id, setup, 5, %s FROM r", (OP,))
    w.su.execute("INSERT INTO link (src, dst, kind, by) SELECT %s, id, 2, %s FROM (SELECT id FROM v UNION ALL SELECT id FROM t) x", (ALL, OP))
    w.su.execute("INSERT INTO link (src, dst, kind, by) SELECT %s, id, 110, %s FROM v WHERE version = %s", (ALL, OP, N // NAMES))
    w.su.execute("INSERT INTO landed (scope, name, setup, version, by) SELECT %s, name, id, version, %s FROM v WHERE version = %s", (ALL, OP, N // NAMES))
w.su.execute("VACUUM ANALYZE")
newest = {str(r[0]) for r in w.rows("SELECT id FROM v WHERE version = %s", (N // NAMES,))}


def look(poor):
    """(tool ids, setup ids, median ms of 5) as an ordinary person"""
    with As(w.app, person) as c:
        c.execute("DISCARD PLANS")   # the connection keeps the plan of the look before
        for s in ("hashjoin", "mergejoin", "hashagg") if poor else (): c.execute("SET LOCAL enable_%s = off" % s)
        ms = []
        for _ in range(5):
            begun = time.perf_counter(); rows = c.execute("SELECT tid, sid FROM core_declared(NULL)").fetchall(); ms.append((time.perf_counter() - begun) * 1000)
    return {str(r[0]) for r in rows}, {str(r[1]) for r in rows}, round(statistics.median(ms), 1)


tools, setups, ms = look(False); again, _, ms_poor = look(True)
C.add("1 the %d tools of the newest versions, and of no other" % TOOLS, len(tools) == TOOLS and setups <= newest and again == tools, (len(tools), len(setups - newest)))
C.add("2 with a poor plan at most twice the time, 50 ms more", ms_poor <= 2 * ms + 50, {"ms": ms, "ms_poor_plan": ms_poor})
w.su.close(); w.app.close()
finish("many_versions", C, "a poor plan does not make the tools a caller is offered dear", {"ms": ms, "ms_poor_plan": ms_poor}, "%d versions of %d setups, %d tools" % (N, NAMES, TOOLS))
