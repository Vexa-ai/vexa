"""kind_node.py · shared by reading/kind_probe.py and speed/dense_kind.py: one node of 40,000 facts, 30 of a rare kind first and then half of one
dense kind, and the buffers a read of the node by one kind touches."""
import json, re
from lib import *


def kind_node(db):
    """a fresh database with the node: (superuser connection, core_app connection, world, the owner, a reader who may only see, the node)"""
    su, app = fresh_db(db); w = World(db, su, app)
    A = w.person(9801, "owner"); R = w.person(9802, "reader")
    mk = lambda who, body: w.run(who, "SELECT core_node_new(%s)::text", (json.dumps(body),))[0][0]
    N = mk(A, {"kind": "Card"}); w.link(A, R, N, SEE)
    su.execute("SET session_replication_role = replica")
    su.execute("""INSERT INTO fact (node, body, source, by) SELECT %s, jsonb_build_object('kind', 'early', 'i', i), 'plain', %s FROM generate_series(1, 30) i""", (N, A))
    su.execute("""INSERT INTO fact (node, body, source, by)
                  SELECT %s, jsonb_build_object('kind', CASE WHEN i %% 2 = 0 THEN 'mark' || (i %% 500) ELSE 'run' END, 'i', i),
                         CASE WHEN i %% 7 = 0 THEN 'core' ELSE 'plain' END, %s FROM generate_series(1, 39970) i ORDER BY i""", (N, A))
    su.execute("SET session_replication_role = origin"); su.execute("ANALYZE fact")
    return su, app, w, A, R, N


def buffers(su, A, N, kinds, flim):
    """(buffers of the second read, its plan): the node's facts of these kinds, read by the owner"""
    with As(su, A) as c:
        c.execute("SELECT facts FROM core_nodes_read(ARRAY[%s]::uuid[], NULL, %s::text[], %s, 0, NULL, NULL, NULL, NULL, 0, false, false, false, NULL, NULL, NULL, 0)", (N, kinds, flim)).fetchall()   # warm
        plan = "\n".join(r[0] for r in c.execute("EXPLAIN (ANALYZE, BUFFERS) SELECT facts FROM core_nodes_read(ARRAY[%s]::uuid[], NULL, %s::text[], %s, 0, NULL, NULL, NULL, NULL, 0, false, false, false, NULL, NULL, NULL, 0)", (N, kinds, flim)).fetchall())
    m = re.search(r"Buffers: shared hit=(\d+)(?: read=(\d+))?", plan)
    return int(m.group(1)) + int(m.group(2) or 0) if m else None, plan
