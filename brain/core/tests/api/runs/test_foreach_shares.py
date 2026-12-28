"""test_foreach_shares.py: a for_each slot reads one page of find: the kind, in the scope or held by the space, oldest first, list_nodes
records, no condition; the worker's own check picks, at most the share. Each slot goes on share by share in the page, then at the next
page by find's cursor, and after the last page from the first again. A cursor that no longer reads, or a place of another form, starts
from the first. Offline.   python3 core/tests/api/runs/test_foreach_shares.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.language import automation_limits
from core.api.records import nodes
from core.api.runs import loading
from core.api.runs import step_kinds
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
NODES = ["cccccccc-0000-4000-8000-%012d" % i for i in range(23)]     # 23 records, shares of 4
PART, MOST, CALLS, ENDED = 10, 4, [], {"cccccccc-0000-4000-8000-000000000007"}
def find(me, q):
    CALLS.append(dict(q))
    c = (q.get("cursor") or [None])[0]
    if c == "stale": raise Fail(400, "cursor")
    i, lim = int(c[1:]) if c else 0, int(q["lim"][0])
    live = [n for n in NODES if n not in ENDED] if "ended" not in q else NODES
    r = {"results": [{"id": n, "body": {"kind": "Item", "mode": "file" if n in FILE else "x"}} for n in live[i:i + lim]]}
    if i + lim < len(live): r["cursor"] = "p%d" % (i + lim)
    return r
FILE = set(NODES)
class Groups:                           # core_groups() read as run_as: itself and the Group it is a member of
    def __init__(s, me): s.me = me
    def __enter__(s): return s
    def __exit__(s, *a): return False
    def execute(s, sql, args=None): return types.SimpleNamespace(fetchall=lambda: [(s.me,), (G,)])
stand_in(types.SimpleNamespace(limit=lambda n: loading.LIMS[n], Fail=Fail, reads=types.SimpleNamespace(find=find), tx=Groups))
nodes.node_or_none = lambda me, nid, kinds=None: {"body": json.dumps({"kind": "Item"})}
step_kinds.resolve = lambda t, ctx, op: G
automation_limits.effective = lambda ab, l, c: ({"for_each_nodes": MOST, "due_lead_seconds": 0}, None)
loading.LIMS, loading.CEILS = {"list_nodes": PART, "get_bytes": 65536}, {}
AB = {"kind": "Automation", "run_as": ME, "trigger": {"every": 60, "for_each": {"kind": "Item", "space": G}}}
a = {"id": "auto-1", "body": json.dumps(AB)}
w = types.SimpleNamespace(op=None, fe_pos={})
LIVE = [n for n in NODES if n not in ENDED]
got_all = []
for slot in range(12):
    got = worker.Worker.for_each_nodes(w, a, AB["trigger"]["for_each"], slot)
    check("slot %d runs on at most the share" % slot, 0 < len(got) <= MOST)
    got_all += got
check("one slot is one find", len(CALLS) == 12)
q0 = CALLS[0]
check("the find names the kind, the space with change, oldest first and the share", q0.get("kind") == ["Item"] and q0.get("held_by") == [G]
      and q0.get("held") == ["change"] and q0.get("desc") == ["0"] and q0.get("lim") == [str(PART)] and "in" not in q0 and "where" not in q0)
check("one full round meets every record once, in order, and no ended one", got_all[:len(LIVE)] == LIVE)
check("after the last record it starts from the first again", got_all[len(LIVE):len(LIVE) + MOST] == LIVE[:MOST])
w.fe_pos["auto-1"] = ("find:stale", 0)
CALLS.clear()
got = worker.Worker.for_each_nodes(w, a, AB["trigger"]["for_each"], 0)
check("a cursor that no longer reads: from the first", got == LIVE[:MOST] and [c.get("cursor") for c in CALLS] == [["stale"], None])
for old in (("sealed-walk-cursor", 3), (None, 2), ("x", "y", 1), ["find:", 0], "find:p4", ("find:", -1), ("find:", "2")):
    w.fe_pos["auto-1"] = old; CALLS.clear()
    got = worker.Worker.for_each_nodes(w, a, AB["trigger"]["for_each"], 0)
    check("a place of another form (%r) reads as from the first, with no error" % (old,), got == LIVE[:MOST] and CALLS[0].get("cursor") is None)
w.fe_pos["auto-1"] = ["find:p8", 0]   # as restore_each rebuilds it from an item's input (a JSON list)
check("a place rebuilt from an item's input goes on there", worker.Worker.for_each_nodes(w, a, AB["trigger"]["for_each"], 0) == LIVE[8:12])
w.fe_pos["auto-1"] = ["find:p8", 4]
check("...and at its offset in that page", worker.Worker.for_each_nodes(w, a, AB["trigger"]["for_each"], 0) == LIVE[12:16])
b = {"id": "auto-2", "body": json.dumps(AB)}
check("each automation keeps its own place", worker.Worker.for_each_nodes(w, b, AB["trigger"]["for_each"], 0) == LIVE[:MOST])
AS = {"kind": "Automation", "run_as": ME, "scope": G, "trigger": {"every": 60, "for_each": {"kind": "Item"}}}
sa = {"id": "auto-3", "body": json.dumps(AS)}
got_s = []; CALLS.clear()
for slot in range(7):
    got_s += worker.Worker.for_each_nodes(w, sa, AS["trigger"]["for_each"], slot)
check("a scope (no space) is read in it, at any depth, the same way", got_s == LIVE and CALLS[0].get("in") == [G] and "held_by" not in CALLS[0])
ONE = NODES[:1]; NODES[:] = ONE; ENDED.clear()
s1 = {"id": "auto-4", "body": json.dumps(AS)}
check("a kind with one record is met at every slot", all(worker.Worker.for_each_nodes(w, s1, AS["trigger"]["for_each"], k) == ONE for k in range(5)))
WH = {"all": [{"path": "record.mode", "op": "eq", "value": "file"}]}
FILE.clear(); FILE.add(ONE[0]); NODES[:] = ["dddddddd-0000-4000-8000-%012d" % i for i in range(25)] + ONE
AW = dict(AS, trigger={"every": 60, "for_each": {"kind": "Item", "when": WH}}); aw = {"id": "auto-5", "body": json.dumps(AW)}; CALLS.clear()
gw = [worker.Worker.for_each_nodes(w, aw, AW["trigger"]["for_each"], k) for k in range(4)]
check("a when never goes to the find: each slot reads a page of the kind, and the worker's check alone picks",
      all("where" not in c and c.get("lim") == [str(PART)] for c in CALLS) and gw == [[], [], ONE, []])

print("worker for_each: %d ok, %d red" % (ok, bad))
sys.exit(1 if bad else 0)
