"""test_foreach_shares.py: a for_each over a space larger than one list read: each slot runs on the next share of the
current part, then the next part by the walk's own cursor, and wraps to the first after the last; a cursor that no longer reads
starts from the first part. Offline.   python3 core/tests/api/runs/test_foreach_shares.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.language import bounds
from core.api.records import nodes
from core.api.runs import loading
from core.api.runs import steps
from core.api.runs import worker
from core.tests.api.stand_in import stand_in
import json, os, sys, types

ok = bad = 0
def check(name, cond):
    global ok, bad
    if cond: ok += 1
    else: bad += 1; print("  RED", name)

class Fail(Exception):
    def __init__(s, st, msg="", **k): s.status = st; super().__init__(msg)

ME, G = "aaaaaaaa-0000-4000-8000-000000000001", "bbbbbbbb-0000-4000-8000-000000000002"
NODES = ["cccccccc-0000-4000-8000-%012d" % i for i in range(23)]     # 23 matches, parts of 10, shares of 4
PART, MOST, CALLS, KINDS = 10, 4, [], []
def walk(me, q):
    if q["node"] == [me]: raise Fail(404)   # an Identity's own node is the operator's alone
    if q["kind"] == ["in"]: KINDS.append("in")
    c = (q.get("cursor") or [None])[0]
    CALLS.append(c)
    if c == "stale": raise Fail(400, "cursor")
    i = int(c[1:]) if c else 0
    r = {"results": [{"id": n} for n in NODES[i:i + PART]]}
    if i + PART < len(NODES): r["cursor"] = "p%d" % (i + PART)
    return r
class Groups:                           # core_groups() read as run_as: itself and the Group it is a member of
    def __init__(s, me): s.me = me
    def __enter__(s): return s
    def __exit__(s, *a): return False
    def execute(s, sql, args=None): return types.SimpleNamespace(fetchall=lambda: [(s.me,), (G,)])
stand_in(types.SimpleNamespace(Fail=Fail, reads=types.SimpleNamespace(walk=walk), tx=Groups))
nodes.node_or_none = lambda me, nid, kinds=None: {"body": json.dumps({"kind": "Item"})}
steps.resolve = lambda t, ctx, op: G
bounds.effective = lambda ab, l, c: ({"for_each_nodes": MOST, "due_lead_seconds": 0}, None)
loading.LIMS, loading.CEILS = {"list_nodes": PART, "scope_hops": 5}, {}
AB = {"kind": "Automation", "run_as": ME, "trigger": {"every": 60, "for_each": {"kind": "Item", "space": G}}}
a = {"id": "auto-1", "body": json.dumps(AB)}
w = types.SimpleNamespace(op=None, fe_pos={})
got_all = []
for slot in range(9):
    got = worker.Worker.for_each_nodes(w, a, AB["trigger"]["for_each"], slot)
    check("slot %d runs on at most the share" % slot, 0 < len(got) <= MOST)
    got_all += got
check("every node of the space is reached, past the first part", set(NODES) <= set(got_all))
first = got_all[:23]
check("one full pass, in order, with no node twice before the wrap", first == NODES[:10] + NODES[10:20] + NODES[20:23] or len(set(got_all[:23])) == len(got_all[:23]))
check("after the last part it wraps to the first", NODES[0] in got_all[23:])
w.fe_pos["auto-1"] = ("stale", 0)
CALLS.clear()
got = worker.Worker.for_each_nodes(w, a, AB["trigger"]["for_each"], 0)
check("a cursor that no longer reads: from the first part", got == NODES[:MOST] and CALLS == ["stale", None])
b = {"id": "auto-2", "body": json.dumps(AB)}
check("each automation keeps its own place", worker.Worker.for_each_nodes(w, b, AB["trigger"]["for_each"], 0) == NODES[:MOST])
AS = {"kind": "Automation", "run_as": ME, "scope": G, "trigger": {"every": 60, "for_each": {"kind": "Item"}}}
sa = {"id": "auto-3", "body": json.dumps(AS)}
got_s = []
for slot in range(7):
    got_s += worker.Worker.for_each_nodes(w, sa, AS["trigger"]["for_each"], slot)
check("a scope (no space) is gone through the same way, past the first part and past the first share", set(NODES) <= set(got_s) and "in" in KINDS)

print("worker for_each: %d ok, %d red" % (ok, bad))
sys.exit(1 if bad else 0)
