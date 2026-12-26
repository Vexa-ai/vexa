"""limits.py against its contract (shared/contracts/limits.v1) and its reads, offline with a stand-in server:
  every golden of limits.v1 gets the verdict it names from limits.check(), its values read over every name at its floor; read() trusts only a record whose current revision the
  operator wrote; a busy read (503) is raised, never read as "no record"; get() raises Missing without a valid record; and the
  worker starts nothing without a valid record (Worker.on), says so once in its log, and shows limits 0 in its counters."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import limits
from core.api.runs import state
from core.api.runs import worker
from core.tests.api.stand_in import stand_in
import glob, io, json, os, sys, types
HERE = os.path.join(BRAIN, "core", "api"); 

LV1 = HERE + "/../../shared/contracts/limits.v1"
marks = []
def ok(name, cond, detail=""):
    marks.append(bool(cond)); print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  " + str(detail)[:300]))

# 1. every golden: the code gives the verdict the golden names, its values read over every name at its floor, so a golden states the
#    shape whichever names the core reads (a name missing is refused by its own check, which comes with the first name)
FLOORS = dict(limits.NAMES)
def over(b): return dict(b, values=dict(FLOORS, **b["values"])) if isinstance(b, dict) and isinstance(b.get("values"), dict) else b
for g in sorted(glob.glob(LV1 + "/golden/*.json")):
    d = json.load(open(g)); v, c, why = limits.check(over(d["value"]))
    ok("1 %s: %s" % (os.path.basename(g), d["verdict"]), (v is not None) == (d["verdict"] == "accept"), why)

# 2. read() and get(), against a stand-in server
class Fail(Exception):
    def __init__(s, status): s.status = status
NID = "00000000-0000-0000-0000-00000000000a"
st = {"seen": True, "body": json.dumps({"kind": "Limits", "values": FLOORS}), "op": True, "fail": None}
def pub_node(nid):
    if st["fail"]: raise Fail(st["fail"])
    return st["seen"], "writer", st["body"]
stand_in(types.SimpleNamespace(seedkeys=types.SimpleNamespace(sid=lambda k: NID), pub_node=pub_node, op_member=lambda by: by == "writer" and st["op"], Fail=Fail))
ABSENT = {k: dv for k, (_, dv) in limits.OPTIONAL.items()}   # a name a record may lack reads as its value when absent
v, c, why = limits.read(); ok("2 the operator's record is valid", v == dict(FLOORS, **ABSENT) and c == {} and why is None, (v, why))
st["op"] = False; v, c, why = limits.read(); ok("2 a revision someone else wrote is not trusted", v is None and "operator" in why, why)
st.update(op=True, seen=False); v, c, why = limits.read(); ok("2 no record: why names the key", v is None and limits.KEY in why, why)
st.update(seen=True, body="{"); v, c, why = limits.read(); ok("2 a body that is not JSON: why says so", v is None and "JSON" in why, why)
st.update(body=json.dumps({"kind": "Limits", "values": FLOORS}), fail=503)
try: limits.read(); ok("2 busy (503) is raised", False)
except Fail: ok("2 busy (503) is raised", True)
st["fail"] = 404; v, c, why = limits.read(); ok("2 another refusal: why carries its status", v is None and "404" in why, why)
st.update(fail=None, seen=False)
try: limits.get("x"); ok("2 get() without a record raises Missing", False)
except limits.Missing: ok("2 get() without a record raises Missing", True)

# 2b. the record a fresh install writes (core/bootstrap.sql)
_seed = json.loads(open(os.path.join(BRAIN, "core", "bootstrap.sql")).read().split("$limits$")[1])
v, c, why = limits.check(_seed); ok("2b the record a fresh install writes is valid and holds every name", why is None and set(v) >= set(FLOORS) | set(ABSENT), why)
ok("2b its get_bytes holds the largest read the installer asks for", v and v["get_bytes"] >= 16 << 20, v and v["get_bytes"])

# 4. the byte names: the tool door's default is at most get_bytes
v, c, why = limits.check({"kind": "Limits", "values": dict(FLOORS, get_bytes=40000, tool_get_bytes=40001)})
ok("4 tool_get_bytes above get_bytes is refused", v is None and "tool_get_bytes" in why, why)

# 3. the worker starts nothing without a valid record (worker_on is a core setting since step 54)
stand_in(types.SimpleNamespace(seedkeys=types.SimpleNamespace(key_id=lambda op, k: k, sid=lambda k: NID), pub_node=pub_node, op_member=lambda by: by == "writer" and st["op"], core_setting={"worker_on": True}.get,
                            Fail=Fail))
w = worker.Worker(NID); w.op_ok = True
log, out = io.StringIO(), sys.stdout
sys.stdout = log; a, b = w.on(), w.on(); sys.stdout = out
ok("3 no record: the worker starts nothing, twice", a is False and b is False)
ok("3 said once in the log", log.getvalue().count("NOT RUNNING") == 1, log.getvalue())
ok("3 limits 0 in the counters", state.C["limits"] == 0, state.C)
st["seen"] = True
sys.stdout = log; a = w.on(); sys.stdout = out
ok("3 the record back: the worker runs, limits 1 in the counters", a is True and state.C["limits"] == 1, (a, state.C))
print("limits: %d of %d" % (sum(marks), len(marks)))
sys.exit(0 if all(marks) else 1)
