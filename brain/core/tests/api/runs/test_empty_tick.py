"""A for_each schedule slot that finds no node. It queues no item, so no item's run would ever
say the automation ran (the Data page read "never"). The slot files one done run on the automation itself: ok, items 0, wrote 0, no
item, the run fact's own shape; at most one an hour (W.EMPTY_RUN_SECONDS): none while the newest run fact is such an empty run younger
than that. A slot that queues items files no empty run, and its items' runs are filed as before, whatever the newest run was. Run for
real in the worker (Worker.schedules, empty_run, last_run) against in-memory stand-ins (get_node with facts newest first, walk, write).

  python3 core/tests/api/runs/test_empty_tick.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.language import check as language_check
from core.api.language import clock
from core.api.records import keys
from core.api.limits import limits
from core.api.runs import chain as runs_chain
from core.api.runs import loading
from core.api.runs import schedules
from core.api.runs import worker
from core.tests.api.stand_in import stand_in, library
import json, os, sys, types

ROOT = BRAIN
sys.path.insert(0, os.path.join(BRAIN, "shared", "stand")); from fixtures.limits import limits_record   # noqa: E402 (brain/shared/stand/)
loading.LIMS, loading.CEILS, _ = limits.check(limits_record())

OP = "99999999-9999-4999-8999-999999999999"; ME = "11111111-1111-4111-8111-111111111111"
OK = [0]; BAD = []
def check(name, c, got=None):
    if c: OK[0] += 1
    else: BAD.append("%s: %s" % (name, json.dumps(got, default=str)[:600]))
def u(i): return "%08x-0000-4000-8000-%012x" % (i, i)


class Fail(Exception):
    def __init__(s, status, msg=""): super().__init__(msg); s.status = status


WID = keys.key_id(OP, "core:worker"); SCOPE, AID = u(0x51), u(0xA1)
NODES, FACTS, IN_SCOPE, T = {}, {}, [], [1_800_000_000.0]
def add(nid, body): NODES[nid] = {"id": nid, "body": json.dumps(body), "rev": 1, "by": OP}; FACTS[nid] = []
def get_node(caller, nid, q=None):
    if nid not in NODES: raise Fail(404)
    ks = q["fact_kinds"][0].split(",") if q and "fact_kinds" in q else None
    return dict(NODES[nid], facts=[f for f in reversed(FACTS[nid]) if ks is None or f["body"].get("kind") in ks])
def walk(caller, q): return {"results": [{"id": x} for x in IN_SCOPE]}
def kept_at(wid, node, slot):
    """run_kept as the core keeps it (decision 9): the automation's newest run, read from its run facts"""
    rs = [f for f in FACTS.get(node, []) if f["body"].get("kind") == "run"]
    return max(rs, key=lambda f: f["id"]) if slot == "run" and rs else None
def find(caller, q): return {"results": [{"id": x, "left_out": True} for x in IN_SCOPE]}   # one page of the scope; each body read by get_node
def write(caller, ops, pre=None, post=None):
    for o in ops:
        if o["op"] == "fact": FACTS[o["node"]].append({"id": sum(map(len, FACTS.values())) + 1, "body": o["body"], "source": o["source"]})
    return [{"id": u(1000)} for _ in ops]


add(AID, {"kind": "Automation", "name": "t", "run_as": ME, "scope": SCOPE, "trigger": {"every": 60, "for_each": {"kind": "Thing"}},
          "steps": [{"action": "set_field", "on": "record", "field": "state", "value": "x"}]})
add(u(1), {"kind": "Thing"})
stand_in(types.SimpleNamespace(get_node=get_node, write=write, Fail=Fail, seedkeys=keys, op_writer=lambda by: by == OP,
                            AGENT=types.SimpleNamespace(v=None), reads=types.SimpleNamespace(walk=walk, find=find), flow=types.SimpleNamespace(kept_at=kept_at),
                            limits=types.SimpleNamespace(read=lambda: (loading.LIMS, loading.CEILS, None))))   # the seeded Limits record
import time as real_time
for folder in ("runs", "language"): library(folder, "time", types.SimpleNamespace(time=lambda: T[0], sleep=lambda x: None, monotonic=real_time.monotonic))
w = worker.Worker(OP); w.wid = WID; w.vals = {}; w.autos = {AID: NODES[AID]}
Q = []; w.enqueue = lambda a, key, inp, depth, chain=None: Q.append(key)
def runs(): return [f["body"] for f in FACTS[AID] if f["body"].get("kind") == "run"]
def tick(dt=60): T[0] += dt; w.schedules()

check("the constant is one hour", schedules.EMPTY_RUN_SECONDS == 3600)
w.schedules(); r = runs()
check("an empty tick files exactly one run fact", len(r) == 1 and not Q, (r, Q))
b = r[0] if r else {}
check("...done, ok, items 0, wrote 0, writes 0, no item, at = started = ended, rev",
      b.get("state") == "done" and b.get("ok") is True and b.get("items") == 0 and b.get("wrote") == 0 and b.get("writes") == 0
      and "item" not in b and b.get("at") == b.get("started") == b.get("ended") and b.get("rev") == 1 and "error" not in b and "reason" not in b, b)
check("...it fits automation.v1's run", language_check.check("automation.schema.json#/$defs/run", b) is None, language_check.check("automation.schema.json#/$defs/run", b))
check("...its at is the tick's time", clock.epoch(b.get("at")) == T[0], b)

for _ in range(59): tick()                                       # every slot of the next 59 minutes: still empty
check("a second empty tick within the hour files none", len(runs()) == 1, len(runs()))
tick()                                                           # 3600 s after the first
check("an empty tick an hour after files one more", len(runs()) == 2 and runs()[-1].get("items") == 0, runs()[-1:])

IN_SCOPE.append(u(1)); tick(); n = len(runs())                  # a node matches: the slot queues it, no empty run
check("a non-empty tick queues its item and files no empty run", len(Q) == 1 and n == 2, (Q, n))
item = u(0x77); add(item, {"kind": "Work"})
w.last_run(AID, {"automation_rev": 1}, item, "done", None, None, runs_chain.item_cause(AID, 1, item, 1))
check("its item's run is filed though the newest run fact was an empty one under an hour old", len(runs()) == 3 and runs()[-1].get("item") == item
      and "items" not in runs()[-1], runs()[-1:])
IN_SCOPE.clear(); tick()
check("an empty tick after a run with items files one again at once (the newest run is not an empty one)",
      len(runs()) == 4 and runs()[-1].get("items") == 0, runs()[-2:])
tick()
check("...and the next empty tick within the hour none", len(runs()) == 4, len(runs()))

IN_SCOPE.append(u(1)); tick(); tick(); tick()
check("non-empty ticks always queue (one item a slot), never an empty run", len(Q) == 4 and len(runs()) == 4, (Q, len(runs())))

# the contract: items is 0 only, on a done run with no item and wrote 0; a run with neither item nor items is refused
base = dict(b)
for bad, why in ((dict(base, items=1), "items 1"), (dict(base, item=u(9)), "item and items"), (dict(base, wrote=2), "wrote 2"),
                 (dict(base, state="refused", reason="x"), "refused"), ({k: v for k, v in base.items() if k != "items"}, "neither item nor items"),
                 (dict(base, items=False), "items false")):
    check("the contract refuses an empty run with %s" % why, language_check.check("automation.schema.json#/$defs/run", bad) is not None, bad)

print("worker empty tick: %d ok, %d bad" % (OK[0], len(BAD)))
for x in BAD: print("BAD", x)
sys.exit(1 if BAD else 0)
