"""foreach_deep.py: a for_each over a scope meets a record six collections below it, and not one the scope does not hold or one that
ended; over a space it meets the records the Group holds with change, also after the Group has ended. A fresh database; the worker's
for_each_list is called in-process from core/api as run_as, over a pool of core_app connections, as server.main() makes it.
Stand-in: fresh_db makes no Limits record, so budget.limit answers fixed numbers, and the worker's LIMS and CEILS are the seeded
Limits record's."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.limits import budget
from core.api.records import keys
from core.api.limits import limits
from core.api.request import postgres
from core.api.runs import loading
from core.api.runs import worker
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import json, types
from psycopg_pool import ConnectionPool
from lib import *
import harness   # its dsn reaches the copy fresh_db made under the runner
sys.path.insert(0, os.path.join(BRAIN, "shared", "stand")); from fixtures.limits import limits_record   # noqa: E402 (brain/shared/stand/)
J = json.dumps

DB = "core_foreach_deep"
su, app = fresh_db(DB); w = World(DB, su, app); C = Checks()
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
OP = w.person(9701, "operator"); su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
WK = w.run(OP, "SELECT core_key_id('core:worker')::text")[0][0]
w.run(WK, "SELECT core_node_self(%s)", (J({"kind": "Identity", "name": "Worker"}),)); w.run_owner(OP, "SELECT core_worker_ensure()")
R = w.person(9702, "run as")
postgres.pool = ConnectionPool(harness.dsn(DB, "core_app", APP_PW), min_size=1, max_size=4, open=True, kwargs={"prepare_threshold": 0})
keys.OPERATOR = OP
LIMITS = {"list_nodes": 100, "find_scan": 1000, "find_sort_nodes": 5000, "grants_read": 1000, "get_bytes": 16777216, "tool_get_bytes": 40000}
budget.limit = lambda name: LIMITS[name]
loading.LIMS, loading.CEILS, _ = limits.check(limits_record())

def mk(body): return w.run(OP, "SELECT core_node_new(%s)::text", (J(body),))[0][0]
def end(n): return w.run(OP, "SELECT core_end(%s, 'person')", (n,))[0][0]
def listing(fe, slots=1):
    s, a = types.SimpleNamespace(op=OP, fe_pos={}), {"id": "deep-%s" % fe.get("space", "scope"),
                                                     "body": J({"kind": "Automation", "run_as": R, "scope": COL, "trigger": {"every": 60, "for_each": fe}})}
    out = []
    for k in range(slots):
        got, why = worker.Worker.for_each_list(s, a, fe, k)
        if why: return why
        out += got
    return out

COL = mk({"kind": "Collection", "name": "scope"}); w.link(OP, R, COL, SEE)
G = mk({"kind": "Group", "name": "space"}); w.link(OP, G, G, SEE); w.join(OP, R, G)
prev, chain = COL, []
for d in range(6): c = mk({"kind": "Collection", "name": "d%d" % (d + 1)}); w.link(OP, c, prev, IN); chain.append(c); prev = c
DEEP = mk({"kind": "Card", "title": "six collections down"}); w.link(OP, DEEP, chain[-1], IN)
NEAR = mk({"kind": "Card", "title": "in the scope"}); w.link(OP, NEAR, COL, IN)
GONE = mk({"kind": "Card", "title": "ended"}); w.link(OP, GONE, chain[2], IN); end(GONE)
OUT = mk({"kind": "Card", "title": "outside the scope"}); w.link(OP, R, OUT, SEE)
OTHER = mk({"kind": "Note", "title": "another kind"}); w.link(OP, OTHER, chain[0], IN)
got = listing({"kind": "Card"})
C.add("1 the scope's records of the kind are met at any depth: six collections down too, once each", isinstance(got, list) and sorted(got) == sorted([DEEP, NEAR]), got)
C.add("1 a record outside the scope, an ended one and another kind are not met", isinstance(got, list) and not {OUT, GONE, OTHER} & set(got), got)

H = mk({"kind": "Card", "title": "held"}); w.link(OP, G, H, CHANGE)
sp = listing({"kind": "Card", "space": G})
C.add("2 over a space: the records the Group holds with change", sp == [H], (sp, H))
end(G)
sp = listing({"kind": "Card", "space": G})
C.add("2 the Group ended: its space still runs for its member", sp == [H], (sp, H))

finish("foreach_deep", C, "a for_each meets its scope's records at any depth, and an ended group's space still runs for its members")
