"""Worker identities: the worker reads each automation's triggers AS that automation's
own identity (run_as), never as the operator, run for real in the worker (Worker.triggers, fire) against an in-memory stand-in of
brain-api's stream window, get_node, walk and write with per-caller visibility. The operator here sees only its own nodes (the
automations' list, the automations, the queue): it is a member of neither group, as deployed, and every Billing and
Meetings event still queues its work item. while behind, the next full window is read in the same tick until WINDOWS_S. The database's own visibility (core_stream filters core_may_see as the caller) is proven
on the stand by an end-to-end run with the operator out of both groups.

  python3 core/tests/api/runs/test_identity.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import keys
from core.api.records import limits
from core.api.records import nodes as records_nodes
from core.api.runs import loading
from core.api.runs import state
from core.api.runs import triggers
from core.api.runs import worker
from core.tests.api.stand_in import stand_in
import json, os, sys, types

ROOT = BRAIN
sys.path.insert(0, os.path.join(BRAIN, "shared", "stand")); from fixtures.limits import limits_record   # noqa: E402 (brain/shared/stand/)
loading.LIMS, loading.CEILS, _ = limits.check(limits_record())

OP = "99999999-9999-4999-8999-999999999999"
OK = [0]; BAD = []
def check(name, c, got=None):
    if c: OK[0] += 1
    else: BAD.append("%s: %s" % (name, json.dumps(got, default=str)[:600]))
def u(i): return "%08x-0000-4000-8000-%012x" % (i, i)


class Fail(Exception):
    def __init__(s, status, msg=""): super().__init__(msg); s.status = status


COLL = keys.key_id(OP, "worker:automations"); QUEUE = keys.key_id(OP, "worker:queue")
WID = keys.key_id(OP, "core:worker")                          # the worker's identity, the operator's seed key core:worker
A_BILL, A_MEET, A_LATE = u(0xA1), u(0xA2), u(0xA3)
I_BILL, I_MEET, I_LATE = [keys.key_id(OP, "automation-identity:%s" % a) for a in (A_BILL, A_MEET, A_LATE)]
S_BILL, S_MEET = u(0x51), u(0x52)                                 # billing:accounts, meetings:scope
BA, MT, HID, OPONLY = u(0xB1), u(0xC1), u(0xD1), u(0xE1)          # a BillingAccount, a Meeting, one I_BILL may not see, one only OP sees

NODES = {}                                                        # id -> {body, by, in: [scope]}
SEES = {OP: {COLL, QUEUE, A_BILL, A_MEET, A_LATE, OPONLY}, I_BILL: {BA, S_BILL}, I_MEET: {MT, S_MEET}, I_LATE: {MT, S_MEET}}
EVENTS = []                                                       # {id, seq, node, body, source, by}
CUR = {"seq": 0}; LOG = {"window": [], "get": [], "walk": [], "writes": []}


def add(nid, body, by=OP, scope=None): NODES[nid] = {"id": nid, "body": json.dumps(body), "rev": 1, "by": by, "in": [scope] if scope else []}
def ev(node, body, source="core", by=OP):
    CUR["seq"] += 1; EVENTS.append({"id": 1000 + CUR["seq"], "seq": CUR["seq"], "node": node, "body": body, "source": source, "by": by, "at": "t"})


def automation(aid, run_as, scope, trigger, name):
    return {"kind": "Automation", "name": name, "run_as": run_as, "scope": scope, "trigger": trigger,
            "steps": [{"action": "write_fact", "on": "record", "body": {"kind": "seen"}}]}


def mark(caller): return str(CUR["seq"]), "t"
def top(caller, lo, lim):                                         # a window's top with about lim facts above lo, never past now
    seqs = sorted(e["seq"] for e in EVENTS if e["seq"] > int(lo))
    if len(seqs) <= lim: return str(CUR["seq"]), "t", False
    return str(seqs[lim - 1]), "t", True                          # more: it stopped before now
def window(caller, lo, hi, t, after, nodes, lim):
    LOG["window"].append((caller, nodes))
    return [e for e in EVENTS if int(lo) < e["seq"] <= int(hi) and e["id"] > after and (nodes is None or e["node"] in nodes)
            and e["node"] in SEES.get(caller, set())][:lim]
def get_node(caller, nid, q=None):
    LOG["get"].append((caller, nid))
    if nid not in NODES or nid not in SEES.get(caller, set()): raise Fail(404)
    return dict(NODES[nid])
def walk(caller, q):
    nid = q["node"][0]; LOG["walk"].append((caller, nid))
    if nid == COLL and q["dir"] == ["in"]:
        if caller != OP: raise Fail(404)
        return {"results": [{"id": a} for a in AUTOS]}
    if nid not in SEES.get(caller, set()): raise Fail(404)
    return {"results": [{"id": x} for x in NODES[nid]["in"] if x in SEES.get(caller, set())]}
def write(caller, ops, pre=None, post=None):
    LOG["writes"].append((caller, ops)); return [{}]


AUTOS = [A_BILL, A_MEET]
add(A_BILL, automation(A_BILL, I_BILL, S_BILL, {"on": "change", "kind": "BillingAccount", "field": "connected"}, "carryover-adopt"))
add(A_MEET, automation(A_MEET, I_MEET, S_MEET, {"on": "create", "kind": "Meeting"}, "meeting-file"))
add(A_LATE, automation(A_LATE, I_LATE, S_MEET, {"on": "create", "kind": "Meeting"}, "a later one"))
add(BA, {"kind": "BillingAccount", "connected": True}, scope=S_BILL)
add(MT, {"kind": "Meeting"}, scope=S_MEET)
add(HID, {"kind": "BillingAccount", "connected": True}, scope=S_BILL)
add(OPONLY, {"kind": "BillingAccount", "connected": True}, scope=S_BILL)
for x in (S_BILL, S_MEET, COLL, QUEUE): add(x, {"kind": "Collection"})

loading.setups = lambda op: {}; loading.live_ids = lambda op: frozenset(); loading.listed = lambda n: True   # every automation here is installed (a live Setup holds its identity)
stand_in(types.SimpleNamespace(get_node=get_node, write=write, Fail=Fail, seedkeys=keys, op_writer=lambda by: by == OP,
                            AGENT=types.SimpleNamespace(v=None), reads=types.SimpleNamespace(walk=walk),
                            flow=types.SimpleNamespace(mark=mark, top=top, window=window, cut=lambda *a: None)))
w = worker.Worker(OP); w.wid, w.since = WID, "2026-12-01T00:00:00+00:00"   # what on() sets from the core's core_worker() and that node's `at`
def queued(): return [(o[0]["body"]["automation"], o[0]["body"]["input"]["node"], o[0]["key"]) for c, o in LOG["writes"] if o and o[0].get("op") == "node" and (o[0].get("body") or {}).get("kind") == "Work"]
def reset(): [LOG[k].clear() for k in LOG]

w.triggers()                                                      # the first window: from now (empty), the list read as the operator
check("the first tick reads the automations' list as the operator and queues nothing", set(w.autos) == {A_BILL, A_MEET} and queued() == [], (list(w.autos), queued()))

reset()
ev(BA, {"op": "node.edit", "prev": json.dumps({"kind": "BillingAccount", "connected": False})})
ev(MT, {"op": "node.create"})
ev(HID, {"op": "node.edit", "prev": json.dumps({"kind": "BillingAccount", "connected": False})})
ev(OPONLY, {"op": "node.edit", "prev": json.dumps({"kind": "BillingAccount", "connected": False})})
w.triggers()
q = queued()
check("Billing: the change on the BillingAccount its identity may see queues one item, read as its own identity", (A_BILL, BA, "work:%s/change/%d" % (A_BILL, EVENTS[0]["id"])) in q, q)
check("Meetings: the Meeting created in its scope queues one item, read as its own identity", (A_MEET, MT, "work:%s/create/%d" % (A_MEET, EVENTS[1]["id"])) in q, q)
check("exactly those two items: a node run_as may not see, or only the operator sees, queues nothing", len(q) == 2 and all(n not in (HID, OPONLY) for _, n, _ in q), q)
check("every trigger window is read as an automation identity; the operator reads only its own config (worker:automations, the automations, and «all» for the Setups landed on it)",
      {c for c, n in LOG["window"] if n is None} == {I_BILL, I_MEET} and all(set(n) <= {COLL, loading.EVERYONE, A_BILL, A_MEET, A_LATE} for c, n in LOG["window"] if c == OP and n),
      LOG["window"])
check("the operator reads no trigger node and walks no scope", not [x for x in LOG["get"] if x[0] == OP and x[1] in (BA, MT, HID, OPONLY)]
      and not [x for x in LOG["walk"] if x[0] == OP and x[1] != COLL], (LOG["get"], LOG["walk"]))
def place_write(o): return bool(o) and (o[0].get("key") == "worker:place" or (o[0].get("op") == "fact" and (o[0].get("body") or {}).get("kind") == "stream_place"))
check("the work items are the worker's bookkeeping (written as the worker's identity, in worker:queue); W2: every other write is the stream place",
      LOG["writes"] and all(c == WID for c, o in LOG["writes"])
      and all(any(x.get("op") == "link" and x.get("dst") == QUEUE for x in o) for c, o in LOG["writes"] if not place_write(o))
      and len([o for c, o in LOG["writes"] if not place_write(o)]) == 2, [(c, o[0].get("op"), o[0].get("key")) for c, o in LOG["writes"]])

# an identity whose scope it may not see: nothing fires (the scope is walked as run_as)
reset(); SEES[I_MEET] = {MT}
ev(MT, {"op": "node.create"}); w.triggers()
check("an identity that may not see its scope: nothing queued", queued() == [], queued())
SEES[I_MEET] = {MT, S_MEET}

# an automation written in the same window as its trigger: the window's list re-read before any event is matched; nothing lost
reset(); AUTOS.append(A_LATE)
ev(COLL, {"op": "link.add", "lid": 1, "kind": 5, "side": "dst"})
ev(MT, {"op": "node.create"})
w.triggers()
q = queued()
check("an automation written in the same window as its trigger: its identity reads that window too, and the event fires it", A_LATE in w.autos and (A_LATE, MT, "work:%s/create/%d" % (A_LATE, EVENTS[-1]["id"])) in q, (list(w.autos), q))

# paging: one identity's part bigger than a page; every page read, the other identity's part read too, at most READS_PER_TICK a tick
reset(); state.LIM, state.READS_PER_TICK = 3, 2; triggers.WINDOWS_S = 0.0       # no time for a second window in a tick: one a tick, as before
for _ in range(7): ev(BA, {"op": "node.edit", "prev": json.dumps({"kind": "BillingAccount", "connected": False})})
ev(MT, {"op": "node.create"})
w.triggers(); first = len(queued()); more = w.more
w.triggers(); w.triggers()
q = queued()
check("a window of 7 Billing events and 1 Meeting: every one queued, page by page across ticks (the cap leaves s.more)",
      more and first < 8 and len([x for x in q if x[0] == A_BILL]) == 7 and len([x for x in q if x[0] in (A_MEET, A_LATE)]) == 2 and w.win["hi"] is None, (first, more, len(q), w.win))
reset(); w.triggers()
check("the window drained: the next one starts at its top, nothing queued twice", queued() == [], queued())
# behind (each window closes full), with time left in the tick the next windows are read in the same tick
reset(); triggers.WINDOWS_S = 5.0
for _ in range(7): ev(BA, {"op": "node.edit", "prev": json.dumps({"kind": "BillingAccount", "connected": False})})
ev(MT, {"op": "node.create"})
w.triggers(); q = queued()
check("behind, with time left: the full windows are read in one tick, all queued once, in fact id order, caught up (no s.more)",
      len([x for x in q if x[0] == A_BILL]) == 7 and len([x for x in q if x[0] in (A_MEET, A_LATE)]) == 2 and len(set(q)) == len(q)
      and [int(k.rsplit("/", 1)[1]) for _, _, k in q] == sorted(int(k.rsplit("/", 1)[1]) for _, _, k in q) and not w.more and w.win["hi"] is None, (len(q), w.more, w.win))
triggers.WINDOWS_S = -1.0
for _ in range(7): ev(BA, {"op": "node.edit", "prev": json.dumps({"kind": "BillingAccount", "connected": False})})
reset(); w.triggers(); one = len(queued()); more = w.more; w.triggers(); w.triggers(); w.triggers()
check("the tick's time used up: one window, s.more set, the rest read on the next ticks", 0 < one < 7 and more and len(queued()) == 7, (one, more, len(queued())))
triggers.WINDOWS_S = 5.0

# order across identities: items are queued in fact id order, as one stream read them (account-open's account before
# charge-close's Charge in it), also across pages and ticks
reset(); state.LIM, state.READS_PER_TICK = 2, 3
for i in range(3):
    ev(MT, {"op": "node.create"}); ev(BA, {"op": "node.edit", "prev": json.dumps({"kind": "BillingAccount", "connected": False})})
for _ in range(4): w.triggers()
order = [int(k.rsplit("/", 1)[1]) for _, _, k in queued()]
check("items are queued in fact id order across identities, pages and ticks", order == sorted(order) and len(order) == 9, order)

# worker refs: a work item is the worker's bookkeeping; it carries references only, never a copy of the trigger fact or an earlier body
ins = [o[0]["body"]["input"] for c, o in LOG["writes"] if o and o[0].get("op") == "node" and (o[0].get("body") or {}).get("kind") == "Work"]
check("work items carry references only (node, event, on): no fact, no prev", ins and all(set(x) == {"node", "event", "on"} for x in ins), ins[:2])
# the run reads the trigger fact as run_as: seen -> (its body, who wrote it); not seen or not that id -> (None, None)
FACTS = {(I_BILL, BA): [{"id": 1050, "by": "writer-7", "body": {"op": "node.edit", "prev": "{}"}}]}
def get_node2(caller, nid, q=None):
    if q and "facts_before" in q:
        if nid not in SEES.get(caller, set()): raise Fail(404)
        b = int(q["facts_before"][0]); fs = [f for f in FACTS.get((caller, nid), []) if f["id"] < b]
        return {"id": nid, "facts": fs[-1:]}
    return get_node(caller, nid, q)
records_nodes.get_node = get_node2
check("the run reads the trigger fact as run_as", w.trigger_fact(I_BILL, BA, 1050) == ({"op": "node.edit", "prev": "{}"}, "writer-7") and w.trigger_fact(I_MEET, BA, 1050) == (None, None)
      and w.trigger_fact(I_BILL, BA, 1051) == (None, None) and w.trigger_fact(I_BILL, BA, None) == (None, None))
records_nodes.get_node = get_node

print("worker identity: %d ok, %d bad" % (OK[0], len(BAD)))
for b in BAD: print("BAD", b)
sys.exit(1 if BAD else 0)
