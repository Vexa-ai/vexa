"""A require step may name a fact kind: value null passes only when the node has no fact of
that kind run_as may read, "exists" only when it has one; read as run_as, writing nothing. A field require is as before.
No stand: the worker's own step over fakes."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.language import check as language_check
from core.api.language import forms
from core.api.records import nodes
from core.api.runs import outcomes
from core.api.runs import steps
from core.api.runs import worker
from core.tests.api.stand_in import stand_in
import os, sys, types

ok, writes, kinds_read = [True], [], []
class Fail(Exception):
    def __init__(s, status): s.status = status
stand_in(types.SimpleNamespace(Fail=Fail, write=lambda caller, ops, pre=None: [{"id": "n"}], AGENT=types.SimpleNamespace(v=None)))
steps.act = lambda caller, ops, cause=None, pre=None: writes.append((caller, ops)) or [{"id": "n"}]
NODE = "00000000-0000-4000-8000-0000000000aa"
STORE = {}            # node -> (readers of it, body, [(fact body, readers of the fact)])
def read(caller, nid, kinds=None):
    kinds_read.append(kinds)
    if nid not in STORE or caller not in STORE[nid][0]: return None
    may, body, facts = STORE[nid]
    return {"id": nid, "body": body, "facts": [{"id": i + 1, "body": b} for i, (b, readers) in enumerate(facts)
                                               if caller in readers and (not kinds or b.get("kind") in kinds)]}
nodes.node_or_none = read

def check(name, cond, got=None):
    ok[0] = ok[0] and bool(cond); print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: %r" % (got,)))

s = object.__new__(worker.Worker); s.op, s.wid = "op", "wid"
AB = {"run_as": "me", "steps": []}
def run(st, facts=(), may=("me",), body=None):
    """-> 'pass' (the step returned), or the class name of what it raised; and the writes it made"""
    STORE[NODE] = (set(may), body or {"kind": "Record", "state": "ended"}, list(facts))
    del writes[:]; del kinds_read[:]
    ctx = {"node": NODE, "run_as": "me", "lim": {}}                 # the chain: the worker's own fresh one
    try: s.step(0, dict(st, action="require", on="record"), ctx, AB, "aut", "item", {}); r = "pass"
    except outcomes.NothingDone as e: r = "NothingDone:" + str(e)
    except outcomes.Refused as e: r = "Refused:" + str(e)
    return r, list(writes)

ME = {"me"}
NONE = {"fact": "result", "value": None}
HAS = {"fact": "result", "value": "exists"}
r, w = run(NONE, [({"kind": "other"}, ME)])
check("no fact of the kind (another kind is there): value null passes, nothing written", r == "pass" and w == [], (r, w))
check("it reads only facts of that kind, as run_as", kinds_read == [["result"]], kinds_read)
r, w = run(NONE, [({"kind": "result", "text": "x"}, ME)])
check("a fact of the kind is there: value null stops, nothing done, nothing written", r.startswith("NothingDone:") and outcomes.NOTHING in r and w == [], (r, w))
r, w = run(HAS, [({"kind": "result"}, ME)])
check("value exists: a fact of the kind is there, passes", r == "pass" and w == [], (r, w))
r, w = run(HAS, [])
check("value exists: none is there, stops, nothing written", r.startswith("NothingDone:") and w == [], (r, w))
r, w = run(HAS, [({"kind": "result"}, {"other"})])
check("value exists: a fact run_as may not read is not there for it, stops", r.startswith("NothingDone:") and w == [], (r, w))
r, w = run(NONE, [], may=("other",))
check("run_as may not see the node: refused, nothing written", r.startswith("Refused:") and not r.startswith("NothingDone") and w == [], (r, w))
r, w = run(HAS, [({"kind": "result"}, ME)], may=("other",))
check("run_as may not see the node (value exists): refused", r.startswith("Refused:") and w == [], (r, w))
# a field require is as before
r, w = run({"field": "state", "value": "ended"})
check("a field require that is true passes, reading no fact kinds", r == "pass" and w == [] and kinds_read == [None], (r, w, kinds_read))
r, w = run({"field": "state", "value": "open"})
check("a field require that is not true stops", r.startswith("NothingDone:") and w == [], (r, w))
r, w = run({"field": "n", "value": 1}, body={"kind": "Record", "n": True})
check("a field require stays type-strict (true is not 1)", r.startswith("NothingDone:"), r)
# the checker
for st, want in ((NONE, True), (HAS, True), ({"fact": "result", "value": "missing"}, False), ({"fact": "result", "field": "x", "value": None}, False)):
    try: language_check._step(dict(st, action="require", on="record"), "step"); got = True
    except forms.Bad: got = False
    check("the checker: %r -> %s" % (st, want), got == want)
print("require fact: %s" % ("ok" if ok[0] else "FAILED")); sys.exit(0 if ok[0] else 1)
