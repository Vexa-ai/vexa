"""Schedule-restart: slots and run_failed are a worker process's memory; after a restart (every
roll) the first tick rebuilds a schedule's retry state from its newest run fact (its slot, state and time), so a refused or failed slot
keeps retrying on its trigger.retry cadence; a done slot is not run again; an item already queued at the slot's key runs once (the key's
dedupe: not zero, not two); a schedule with no run facts is queued as before. a for_each schedule's slot and its place in
the listing (fe_pos) are rebuilt the same way from its newest run fact's item (input.fe), so a restart neither lists it again in a slot
already queued nor starts it from the first share; one stopped halfway lists the same share again and queues only its rest. Run for real in the worker (Worker.schedules, restore,
enqueue) against in-memory stand-ins (get_node with facts, write with keyed nodes and a queue).

  python3 core/tests/api/runs/test_restart.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.language import clock
from core.api.records import keys
from core.api.records import limits
from core.api.records import nodes
from core.api.request import context
from core.api.runs import chain
from core.api.runs import loading
from core.api.runs import schedules
from core.api.runs import worker
from core.api.records import find as records_find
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


WID = keys.key_id(OP, "core:worker"); QUEUE = keys.key_id(OP, "worker:queue")
DAY, HOUR = 86400, 3600
NODES, FACTS, DONE, T = {}, {}, set(), [1_800_000_000.0 - 1_800_000_000.0 % DAY + 12 * HOUR + 38 * 60]   # 12:38Z of a day


def add(nid, body, by=OP): NODES[nid] = {"id": nid, "body": json.dumps(body), "rev": 1, "by": by}
def get_node(caller, nid, q=None):
    if nid not in NODES: raise Fail(404)
    kinds = set(q["fact_kinds"][0].split(",")) if q and q.get("fact_kinds") else None
    fs = [f for f in reversed(FACTS.get(nid, [])) if kinds is None or f["body"].get("kind") in kinds]   # newest first
    return dict(NODES[nid], facts=fs)
def write(caller, ops, pre=None, post=None):
    out, made = [], {}
    for o in ops:
        if o["op"] == "node":
            nid = keys.key_id(caller, o["key"])
            if nid in NODES: return [{"id": nid, "existing": True}]           # a key already there: nothing written
            made[o.get("as")] = nid; add(nid, o["body"], caller); out.append({"id": nid})
        elif o["op"] == "link": out.append({"id": u(9000 + len(out))})
        elif o["op"] == "fact": FACTS.setdefault(o["node"], []).append({"id": len(FACTS) + 1, "body": o["body"]}); out.append({"id": 1})
    return out
loading.setups = lambda op: {}; loading.live_ids = lambda op: frozenset(); loading.listed = lambda n: True
stand_in(types.SimpleNamespace(limit=lambda n: loading.LIMS[n], get_node=get_node, write=write, Fail=Fail, seedkeys=keys, op_writer=lambda by: by == OP,
                            AGENT=types.SimpleNamespace(v=None)))
import time as real_time
for folder in ("runs", "language"): library(folder, "time", types.SimpleNamespace(time=lambda: T[0], sleep=lambda x: None, monotonic=real_time.monotonic))
import datetime
clock.now_text = lambda: datetime.datetime.fromtimestamp(T[0], datetime.timezone.utc).isoformat().replace("+00:00", "Z")   # the run fact's at


def reader(aid, retry=HOUR, **tr):
    add(aid, {"kind": "Automation", "name": "StripeReader", "run_as": ME, "scope": u(0x51), "trigger": dict({"every": DAY, "retry": retry}, **tr),
              "steps": [{"action": "set_field", "on": "record", "field": "state", "value": "x"}]})
    return NODES[aid]
def item_of(aid, key): return keys.key_id(WID, "work:%s/%s" % (aid, key))
def items(aid): return sorted(n for n, x in NODES.items() if nodes.body_of(x).get("kind") == "Work" and nodes.body_of(x).get("automation") == aid)
def runnable(aid): return [n for n in items(aid) if n not in DONE]       # what the queue will still hand out: one run each
def fresh_worker(*autos):
    w = worker.Worker(OP); w.wid = WID; w.vals = {}; w.autos = {a["id"]: a for a in autos}; return w
def ran(w, aid, iid, state, at):
    """the item ran in the old process: its run fact on the automation (as last_run files it), then done"""
    if iid not in NODES: BAD.append("ran: no item %s was queued" % iid); return
    context.LOCAL.item = None; T0 = T[0]; T[0] = at
    w.last_run(aid, nodes.body_of(NODES[iid]), iid, state, None if state == "done" else "the read was refused (broker)", None,
               chain.item_cause(aid, 1, iid, 1)); T[0] = T0; DONE.add(iid)
slot = int(T[0] // DAY)

# 1. a refused slot, then a restart (the old memory gone): it retries within the hour, on the same hourly cadence, under its own key
A1 = u(0xA1); a1 = reader(A1)
old = fresh_worker(a1); old.schedules(); i1 = item_of(A1, "every/%d/%d" % (DAY, slot))
check("the slot's item is queued once by the old worker", items(A1) == [i1], items(A1))
ran(old, A1, i1, "refused", T[0])                                        # refused at 12:38 by the old broker
T[0] += 20 * 60; new = fresh_worker(a1); new.schedules()                  # restarted at 12:58 (a roll)
check("after the restart the slot is known again, its failure at its own time", new.slots.get(A1) == (DAY, slot)
      and abs(new.run_failed.get(A1, 0) - (T[0] - 20 * 60)) < 1, (new.slots, new.run_failed))
check("no retry before an hour has passed since the refused run", runnable(A1) == [], items(A1))
T[0] += 40 * 60 + 5; new.schedules()                                       # 13:38:05
r1 = item_of(A1, "every/%d/%d/retry/%d" % (DAY, slot, int(T[0] // HOUR)))
check("within the hour of the refused run: one retry, under the retry key", runnable(A1) == [r1], (items(A1), r1))
new.schedules(); T[0] += 60; new.schedules()
check("the retry is queued once, not each tick", runnable(A1) == [r1], items(A1))
ran(new, A1, r1, "refused", T[0])                                         # the retry is refused too: the next one an hour on
T[0] += HOUR + 5; new.schedules()
check("refused again: the next retry an hour on", len(runnable(A1)) == 1 and len(items(A1)) == 3, items(A1))
ran(new, A1, (runnable(A1) or [u(0)])[0], "done", T[0]); T[0] += 2 * HOUR; new.schedules()
check("once a retry is done no further retry in the slot", len(items(A1)) == 3 and runnable(A1) == [], items(A1))
# a restart late in the slot, more than an hour after the refused run: the retry goes at once
A1b = u(0xA9); a1b = reader(A1b); T[0] = slot * DAY + 12 * HOUR
fresh_worker(a1b).schedules(); i = item_of(A1b, "every/%d/%d" % (DAY, slot)); ran(old, A1b, i, "failed", T[0])
T[0] += 3 * HOUR; fresh_worker(a1b).schedules()
check("restarted three hours after a failed run: one retry on the first tick", len(runnable(A1b)) == 1 and len(items(A1b)) == 2, items(A1b))

# 2. a done slot, then a restart: no rerun, no retry
A2 = u(0xA2); a2 = reader(A2); T[0] = slot * DAY + 9 * HOUR
fresh_worker(a2).schedules(); i2 = item_of(A2, "every/%d/%d" % (DAY, slot)); ran(old, A2, i2, "done", T[0])
T[0] += HOUR; w2 = fresh_worker(a2)
for k in range(5): w2.schedules(); T[0] += HOUR
check("restart after a done slot: no rerun, no retry, the slot marked", items(A2) == [i2] and runnable(A2) == [] and w2.slots.get(A2) == (DAY, slot)
      and A2 not in w2.run_failed, (items(A2), w2.slots, w2.run_failed))
# an older slot's failure is not this slot's: the slot is queued as before
T[0] = (slot + 1) * DAY + 60; w2b = fresh_worker(a2); ran(old, A2, i2, "failed", slot * DAY + 23 * HOUR); w2b.schedules()
check("an older slot's failed run: the new slot is queued as usual, no retry of the old one", len(items(A2)) == 2 and len(runnable(A2)) == 1
      and A2 not in w2b.run_failed, (items(A2), w2b.run_failed))

# 3. an item already queued at the slot's key (not yet run, or a lease that died with the old process): one run, not zero, not two
A3 = u(0xA3); a3 = reader(A3); T[0] = slot * DAY + 6 * HOUR
fresh_worker(a3).schedules(); i3 = item_of(A3, "every/%d/%d" % (DAY, slot))
T[0] += 60; w3 = fresh_worker(a3)
for k in range(3): w3.schedules(); T[0] += HOUR
check("restart with the slot's item still queued: exactly one item to run", runnable(A3) == [i3] and items(A3) == [i3], items(A3))
ran(w3, A3, i3, "done", T[0]); T[0] += HOUR; w3.schedules(); fresh_worker(a3).schedules()
check("...and once it ran, neither the same worker nor another restart queues it again", items(A3) == [i3] and runnable(A3) == [], items(A3))
# the same with the queued item refused after the restart: its retry follows on the new worker's own memory
A3b = u(0xA8); a3b = reader(A3b); T[0] = slot * DAY + 6 * HOUR
fresh_worker(a3b).schedules(); i = item_of(A3b, "every/%d/%d" % (DAY, slot)); T[0] += 60; w3b = fresh_worker(a3b); w3b.schedules()
ran(w3b, A3b, i, "refused", T[0]); T[0] += HOUR + 5; w3b.schedules()
check("the queued item refused after the restart: one retry an hour on", len(items(A3b)) == 2 and len(runnable(A3b)) == 1, items(A3b))

# 4. a schedule with no run facts: unchanged (queued once on the first tick, nothing rebuilt); one without retry: no read at all
A4, A5 = u(0xA4), u(0xA5); a4 = reader(A4); a5 = reader(A5, retry=None); T[0] = slot * DAY + 15 * HOUR
reads = []; real_get = nodes.get_node
nodes.get_node = lambda caller, nid, q=None: (reads.append(nid), real_get(caller, nid, q))[1]
w4 = fresh_worker(a4, a5); w4.schedules()
check("no run facts: the slot is queued once, as before, and no failure is invented",
      items(A4) == [item_of(A4, "every/%d/%d" % (DAY, slot))] and A4 not in w4.run_failed and w4.slots.get(A4) == (DAY, slot), (items(A4), w4.run_failed))
check("a schedule without retry: queued as before, its run facts not read", len(items(A5)) == 1 and A5 not in reads, reads)
n = len(reads); T[0] += HOUR; w4.schedules()
check("the retry state is rebuilt once per process, not each tick", A4 not in reads[n:], reads[n:])
nodes.get_node = real_get

# 5. a for_each schedule after a restart: its slot and its place in the listing (fe_pos) rebuilt from its
# newest run fact (the item's input.fe), so the restart neither lists every schedule again nor starts each from its first share
SC = u(0x5C); NS = [u(0x71), u(0x72), u(0x73)]
for x in NS: add(x, {"kind": "Thing"})
WALKS = []
def find(caller, q):
    WALKS.append(q["in"][0])
    ns = NS if q["in"][0] == SC else []
    i, lim = int(q["cursor"][0]) if q.get("cursor") else 0, int(q["lim"][0])
    r = {"results": [{"id": x, "body": {"kind": "Thing"}} for x in ns[i:i + lim]]}
    if i + lim < len(ns): r["cursor"] = str(i + lim)
    return r
records_find.find = find
loading.LIMS["for_each_nodes"] = 2                                              # a share of 2: [N1, N2], then [N3], then from the first again
def each(aid, scope=SC):
    add(aid, {"kind": "Automation", "name": "Each", "run_as": ME, "scope": scope, "trigger": {"every": DAY, "for_each": {"kind": "Thing"}},
              "steps": [{"action": "set_field", "on": "record", "field": "state", "value": "x"}]})
    return NODES[aid]
def nodes_of(aid): return sorted(nodes.body_of(NODES[i])["input"]["node"] for i in items(aid))
# a whole share queued and run, then a restart in the same slot: not listed again, nothing queued; the next slot goes on at the next share
A6 = u(0xA6); a6 = each(A6); T[0] = slot * DAY + 2 * HOUR
old6 = fresh_worker(a6); old6.schedules()
check("the old worker queues the slot's first share", nodes_of(A6) == NS[:2] and len(WALKS) == 1, (nodes_of(A6), WALKS))
ran(old6, A6, item_of(A6, "every/%d/%d/%s" % (DAY, slot, NS[0])), "done", T[0] + 60)
T[0] += HOUR; new6 = fresh_worker(a6); new6.schedules(); new6.schedules()
check("restarted in the same slot: the slot known again from the run fact, not listed again, nothing queued, fe_pos at the next share",
      new6.slots.get(A6) == (DAY, slot) and len(WALKS) == 1 and nodes_of(A6) == NS[:2] and new6.fe_pos.get(A6) == ("find:", 2), (new6.slots, WALKS, new6.fe_pos))
T[0] = (slot + 1) * DAY + HOUR; new6.schedules()
check("...and the next slot queues the next share, not the first again", len(WALKS) == 2 and nodes_of(A6) == NS and len(items(A6)) == 3, (WALKS, nodes_of(A6)))
# restarted in a later slot: fe_pos from the older slot's fact, the slot listed as usual at the next share
A7 = u(0xA7); a7 = each(A7); T[0] = slot * DAY + 2 * HOUR; del WALKS[:]
fresh_worker(a7).schedules(); ran(old6, A7, item_of(A7, "every/%d/%d/%s" % (DAY, slot, NS[1])), "failed", T[0] + 60)
T[0] = (slot + 1) * DAY + HOUR; w7 = fresh_worker(a7); w7.schedules()
check("restarted a slot later: the new slot listed once, at the next share (N3), the old slot not run again",
      len(WALKS) == 2 and [n for n in nodes_of(A7)] == NS and w7.slots.get(A7) == (DAY, slot + 1), (WALKS, nodes_of(A7), w7.slots))
# the old worker stopped halfway through a share (its pass out of time) and restarted: the same share listed again, the rest queued, once
A8 = u(0xA8 + 0x100); a8 = each(A8); T[0] = slot * DAY + 2 * HOUR; del WALKS[:]
schedules.SCHEDULES_S = -1.0; o8 = fresh_worker(a8); o8.schedules(); schedules.SCHEDULES_S = 2.0
check("the old worker queued half the share", nodes_of(A8) == NS[:1] and A8 in o8.fe_left, nodes_of(A8))
ran(o8, A8, item_of(A8, "every/%d/%d/%s" % (DAY, slot, NS[0])), "done", T[0] + 60)
T[0] += HOUR; w8 = fresh_worker(a8); w8.schedules(); w8.schedules()
check("restarted halfway: the same share listed once more, its rest queued, nothing twice, the slot then marked",
      nodes_of(A8) == NS[:2] and len(items(A8)) == 2 and len(WALKS) == 2 and w8.slots.get(A8) == (DAY, slot), (nodes_of(A8), WALKS, w8.slots))
# the slot found nothing (its empty run): after a restart not listed again, no second empty run
A9 = u(0xA9 + 0x100); a9 = each(A9, scope=u(0x5D)); T[0] = slot * DAY + 2 * HOUR; del WALKS[:]
fresh_worker(a9).schedules(); T[0] += HOUR; w9 = fresh_worker(a9); w9.schedules()
empties = [f for f in FACTS.get(A9, []) if f["body"].get("kind") == "run" and f["body"].get("items") == 0]
check("an empty slot, then a restart: not listed again, one empty run", len(WALKS) == 1 and len(empties) == 1 and w9.slots.get(A9) == (DAY, slot), (WALKS, empties))
# no run fact at all: listed as before, from the first share
A10 = u(0xAA + 0x100); a10 = each(A10); T[0] = slot * DAY + 2 * HOUR; del WALKS[:]
w10 = fresh_worker(a10); w10.schedules()
check("a for_each schedule with no run facts: listed once, from the first share, as before", len(WALKS) == 1 and nodes_of(A10) == NS[:2], (WALKS, nodes_of(A10)))
loading.LIMS["for_each_nodes"] = 200

print("worker restart: %d ok, %d bad" % (OK[0], len(BAD)))
for b in BAD: print("BAD", b)
sys.exit(1 if BAD else 0)
