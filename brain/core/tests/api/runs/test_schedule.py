"""S5 for schedules: a for_each schedule whose listing raises or is refused never stops the
schedules after it. Its slot is marked (not tried again each tick) and said once per revision, reason and slot as a refused run on the
automation; a healthy for_each schedule after it in the same tick still queues its items; a find that fails is refused loudly the
same way. Its error field says why without its data: the exception's type name, or a fixed word (W.SCHEDULE_WORDS). a pass goes SCHEDULES_S at most and goes on where it stopped; a share stopped halfway
is finished from memory (not listed again), even past its slot, before its slot is marked. Run for real in the worker (Worker.schedules, for_each_list) against in-memory stand-ins (get_node, find, write).

  python3 core/tests/api/runs/test_schedule.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import keys
from core.api.records import limits
from core.api.records import find as records_find
from core.api.request import transaction
from core.api.runs import loading
from core.api.runs import schedules
from core.api.runs import state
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


WID = keys.key_id(OP, "core:worker"); SCOPE, BAD_SCOPE, FAIL_SCOPE = u(0x51), u(0x52), u(0x53)
BUSY_SCOPE, A_BUSY = u(0x54), u(0xAE)
A_BAD, A_GOOD, A_FAIL = u(0xA1), u(0xA2), u(0xA3)
NODES, WRITES, T = {}, [], [1_800_000_000.0]


def add(nid, body): NODES[nid] = {"id": nid, "body": json.dumps(body), "rev": 1, "by": OP}
def get_node(caller, nid, q=None):
    if nid not in NODES: raise Fail(404)
    return dict(NODES[nid], facts=[])
SPACE = u(0x98)                                                      # a Group run_as is a member of (core_groups); u(0x99) it is not
def find(caller, q):
    nid = (q.get("in") or q.get("held_by"))[0]
    if nid == caller: raise Fail(404)   # as live: an Identity's own node is the operator's alone, so a read of it is 404
    if nid == BAD_SCOPE: raise TypeError("a listing that raises")   # what a database error or a bad record would do
    if nid == FAIL_SCOPE: raise Fail(403)
    if nid == BUSY_SCOPE: raise Fail(503)
    i, lim = int(q["cursor"][0]) if q.get("cursor") else 0, int(q["lim"][0])
    r = {"results": [{"id": x, "body": {"kind": "Thing"}} for x in (u(1), u(2))[i:i + lim]]}
    if i + lim < 2: r["cursor"] = str(i + lim)
    return r
def write(caller, ops, pre=None, post=None):
    WRITES.append(ops)
    return [{"id": u(1000 + len(WRITES))} for _ in ops]


def auto(scope): return {"kind": "Automation", "name": "t", "run_as": ME, "scope": scope, "trigger": {"every": 60, "for_each": {"kind": "Thing"}},
                         "steps": [{"action": "set_field", "on": "record", "field": "state", "value": "x"}]}
add(A_BAD, auto(BAD_SCOPE)); add(A_GOOD, auto(SCOPE)); add(A_FAIL, auto(FAIL_SCOPE))
add(u(1), {"kind": "Thing"}); add(u(2), {"kind": "Thing"})
loading.setups = lambda op: {}; loading.live_ids = lambda op: frozenset(); loading.listed = lambda n: True
stand_in(types.SimpleNamespace(limit=lambda n: loading.LIMS[n], get_node=get_node, write=write, Fail=Fail, seedkeys=keys, op_writer=lambda by: by == OP,
                            AGENT=types.SimpleNamespace(v=None), reads=types.SimpleNamespace(find=find)))
class Groups:                                                        # core_groups() read as run_as: itself, its groups and "all"
    def __init__(s, me): s.me = me
    def __enter__(s): return s
    def __exit__(s, *a): return False
    def execute(s, sql, args=None):
        assert "core_groups()" in sql, sql
        return types.SimpleNamespace(fetchall=lambda: [(s.me,), (SPACE,), ("00000000-0000-0000-0000-000000000001",)] if s.me == ME else [(s.me,)])
transaction.tx = Groups
import time as real_time
for folder in ("runs", "language"): library(folder, "time", types.SimpleNamespace(time=lambda: T[0], sleep=lambda x: None, monotonic=real_time.monotonic))

w = worker.Worker(OP); w.wid = WID; w.vals = {}
w.autos = {A_BAD: NODES[A_BAD], A_GOOD: NODES[A_GOOD]}                 # the failing one first, in dict order
Q = []; w.enqueue = lambda a, key, inp, depth, chain=None: Q.append((a["id"], key))
def runs(aid): return [o[0]["body"] for o in WRITES if o and o[0].get("op") == "fact" and o[0].get("node") == aid and o[0]["body"].get("kind") == "run"]
def details(aid): return [o[0]["body"]["reason"] for o in WRITES if o and o[0].get("op") == "fact" and o[0].get("node") == aid and o[0]["body"].get("op") == "run-detail"]

e0 = state.C["errors"]; w.schedules(); slot = int(T[0] // 60)
r = runs(A_BAD)
check("a listing that raises: one refused run on the automation", len(r) == 1 and r[0]["state"] == "refused", r)
check("its reason names the exception's type, on the run-detail note, never its text (that is the log's)",
      details(A_BAD) == ["the schedule could not list its nodes: TypeError"] and "a listing that raises" not in json.dumps(WRITES), details(A_BAD))
check("its error is the exception's type name only", r[0].get("error") == "TypeError", r)
check("its slot is marked, and the error counted", w.slots.get(A_BAD) == (60, slot) and state.C["errors"] == e0 + 1, (w.slots, state.C["errors"] - e0))
check("the healthy for_each schedule after it still queues its items in the same tick",
      Q == [(A_GOOD, "every/60/%d/%s" % (slot, u(1))), (A_GOOD, "every/60/%d/%s" % (slot, u(2)))] and w.slots.get(A_GOOD) == (60, slot), Q)

T[0] += 1; n = len(WRITES); w.schedules()
check("the next tick of the same slot files no second refused run, and queues nothing again", len(runs(A_BAD)) == 1 and len(WRITES) == n and len(Q) == 2, (runs(A_BAD), Q))
T[0] += 60; w.schedules()
check("the next slot is tried again and said once more", len(runs(A_BAD)) == 2 and len(Q) == 4, (runs(A_BAD), Q))

w.autos = {A_FAIL: NODES[A_FAIL], A_GOOD: NODES[A_GOOD]}; T[0] += 60; w.schedules(); w.schedules()
r = runs(A_FAIL)
check("a find that fails: one loud refused run, not an empty slot said nowhere", len(r) == 1 and r[0]["state"] == "refused"
      and details(A_FAIL) == ["the schedule could not list its nodes: the find was refused (403)"] and r[0].get("error") == "walk_failed", (r, details(A_FAIL)))
check("and the schedule after it still queues", len(Q) == 6, Q)
# a listing refused for now every time is listed again a minute apart, LIST_BUSY_TRIES times for one slot; then its slot is marked and one
# refused run says that the core refused it, not a slot that never runs and says nothing
add(A_BUSY, auto(BUSY_SCOPE)); w.autos = {A_BUSY: NODES[A_BUSY], A_GOOD: NODES[A_GOOD]}
tries = getattr(state, "LIST_BUSY_TRIES", 8)
for k in range(tries - 1): T[0] += 60; w.retry_at.pop(A_BUSY, None); w.schedules()   # a minute apart, each in a slot of its own
check("a listing refused for now: tried again in each new slot, nothing filed yet", runs(A_BUSY) == [], runs(A_BUSY))
T[0] += 60; slot = int(T[0] // 60); w.retry_at.pop(A_BUSY, None); w.schedules(); r = runs(A_BUSY)
check("past its last try, counted across slots: one refused run, the core refused it, and the slot is still tried",
      len(r) == 1 and r[0]["state"] == "refused" and r[0].get("reason") == "core refused" and w.slots.get(A_BUSY) != (60, slot), (r, w.slots.get(A_BUSY)))
w.retry_at.pop(A_BUSY, None); w.schedules()
check("and the same slot is not said again", len(runs(A_BUSY)) == 1, runs(A_BUSY))
NODES[A_BUSY] = dict(NODES[A_BUSY], body=json.dumps(auto(SCOPE))); w.autos[A_BUSY] = NODES[A_BUSY]; q0 = len(Q)
w.retry_at.pop(A_BUSY, None); w.schedules()
check("once the listing answers, the slot runs in its own time", w.slots.get(A_BUSY) == (60, slot) and any(a == A_BUSY for a, _ in Q[q0:]) and A_BUSY not in w.list_busy,
      (w.slots.get(A_BUSY), Q[q0:]))
# a keyed scope whose key path is missing: resolve refuses; a space run_as is no member of: refused with a fixed word
A_KEY, A_SP, A_LIM = u(0xA4), u(0xA5), u(0xA6)
add(A_KEY, dict(auto({"space": "@seed:x", "prefix": "p", "key": {"copy": "record.nothing"}}), name="k"))
add(A_SP, dict(auto(SCOPE), trigger={"every": 60, "for_each": {"kind": "Thing", "space": u(0x99)}}))
add(A_LIM, dict(auto(SCOPE), needs={"no_such_limit": 1}))
w.autos = {A_KEY: NODES[A_KEY], A_SP: NODES[A_SP], A_LIM: NODES[A_LIM], A_GOOD: NODES[A_GOOD]}; T[0] += 60; q0 = len(Q); w.schedules()
for aid, word in ((A_KEY, "Refused"), (A_SP, "not_member"), (A_LIM, "limits")):
    r = runs(aid)
    check("a %s refusal: one refused run whose error is %s" % (word, word), len(r) == 1 and r[0]["state"] == "refused" and r[0].get("error") == word, r)
check("the Refused text stays in the log: its reason names the type only", details(A_KEY) == ["the schedule could not list its nodes: Refused"], details(A_KEY))
check("and the healthy schedule after them still queues", len(Q) == q0 + 2, Q)
check("every error word of a refused listing is a type name or one of the closed list", all(b.get("error") in schedules.SCHEDULE_WORDS + ("TypeError", "Refused")
      for aid in (A_BAD, A_FAIL, A_KEY, A_SP, A_LIM) for b in runs(aid)))
# a for_each over a space run_as IS a member of queues its items; no refused run, no read of run_as's own node
A_MEM = u(0xA8); add(A_MEM, dict(auto(SCOPE), trigger={"every": 60, "for_each": {"kind": "Thing", "space": SPACE}}))
w.autos = {A_MEM: NODES[A_MEM]}; T[0] += 60; q0 = len(Q); w.schedules(); slot = int(T[0] // 60)
check("a space run_as is a member of (its own node unreadable to it): its items are queued, no refused run",
      runs(A_MEM) == [] and Q[q0:] == [(A_MEM, "every/60/%d/%s" % (slot, u(1))), (A_MEM, "every/60/%d/%s" % (slot, u(2)))], (runs(A_MEM), details(A_MEM), Q[q0:]))
# a queueing failure after a good listing: the same share is listed again, not before a minute, said once per slot whatever its text
A_Q = u(0xA7); add(A_Q, dict(auto(SCOPE), trigger={"every": 600, "for_each": {"kind": "Thing"}}))
loading.LIMS["for_each_nodes"] = 1                                     # one node a slot: u(1), then u(2), in turn
QF = {"left": 3, "n": 0}; QQ = []; ATT = []
def qenq(a, key, inp, depth, chain=None):
    ATT.append(key)
    if QF["left"]: QF["left"] -= 1; QF["n"] += 1; raise RuntimeError("queue down, try %d" % QF["n"])   # a new text each time
    QQ.append(inp["node"])
w2 = worker.Worker(OP); w2.wid = WID; w2.vals = {}; w2.autos = {A_Q: NODES[A_Q]}; w2.enqueue = qenq
T[0] = 1_800_006_000.0; w2.schedules()
check("queueing failed: the share is put back, the slot is not marked", w2.fe_pos.get(A_Q) is None and A_Q not in w2.slots and len(ATT) == 1, (w2.fe_pos, w2.slots))
for d in range(1, 60): T[0] += 1; w2.schedules()
check("no retry inside 60 s", len(ATT) == 1, ATT)
T[0] += 1; w2.schedules(); T[0] += 60; w2.schedules()
check("retried once a minute after", len(ATT) == 3, ATT)
r = runs(A_Q)
check("a changing error text still gives one refused run per slot, its error the type name", len(r) == 1 and r[0].get("error") == "RuntimeError"
      and details(A_Q) == ["the schedule could not queue its items: RuntimeError"], (r, details(A_Q)))
T[0] += 60; w2.schedules()
check("the retry that succeeds queues the same share (the first node), none skipped", QQ == [u(1)] and A_Q in w2.slots, (QQ, ATT))
T[0] += 600; w2.schedules()
check("the next slot goes on to the next share", QQ == [u(1), u(2)], QQ)
loading.LIMS["for_each_nodes"] = 200

# a schedules pass goes SCHEDULES_S at most (at least one automation and one item), so many for_each slots
# never hold the windows; the next pass goes on where it stopped, a share stopped halfway is finished from memory (not listed again),
# and only then is its slot marked. No item lost, none queued twice, a half share finished even after its slot has passed
WALKS = []; real_find = records_find.find
records_find.find = lambda caller, q: (WALKS.append(q["in"][0]), real_find(caller, q))[1]
A_S = [u(0xB1), u(0xB2), u(0xB3)]
for x in A_S: add(x, auto(SCOPE))
QS = []
w3 = worker.Worker(OP); w3.wid = WID; w3.vals = {}; w3.autos = {x: NODES[x] for x in A_S}
w3.enqueue = lambda a, key, inp, depth, chain=None: QS.append((a["id"], key, inp.get("fe")))
T[0] = 1_800_012_000.0; slot = int(T[0] // 60); schedules.SCHEDULES_S = -1.0          # the time is up at once: one item a pass
w3.schedules()
check("a pass out of time: one item of the first automation, the rest of its share kept, its slot not marked, the next pass starts there",
      [q[:2] for q in QS] == [(A_S[0], "every/60/%d/%s" % (slot, u(1)))] and w3.fe_left[A_S[0]][1] == [(u(2), None)] and A_S[0] not in w3.slots
      and w3.sched_at == A_S[0], (QS, w3.fe_left, w3.slots, w3.sched_at))
for k in range(5): T[0] += 1; w3.schedules()
want = [(x, "every/60/%d/%s" % (slot, n)) for x in A_S for n in (u(1), u(2))]
check("pass by pass every share is queued once, in order, each listed once (the rest from memory), every slot marked",
      [q[:2] for q in QS] == want and WALKS == [SCOPE] * 3 and all(w3.slots.get(x) == (60, slot) for x in A_S) and not w3.fe_left, (QS, WALKS, w3.slots))
check("each item names its share's place in the listing (input.fe: from, next, last), for restore()",
      all(q[2] == {"from": None, "next": ("find:", 0), "last": u(2)} for q in QS), [q[2] for q in QS])
n = len(QS); T[0] += 1; w3.schedules()
check("all marked: the next pass in the same slot queues nothing", len(QS) == n, QS[n:])
# a share stopped halfway when its slot passes: its rest is queued under its own slot first, then the new slot listed on a later pass
T[0] = (slot + 1) * 60 - 1; slot = int(T[0] // 60); w3.slots = {}; del QS[:]; del WALKS[:]
w3.autos = {A_S[0]: NODES[A_S[0]]}; w3.schedules()
T[0] += 2; w3.schedules(); w3.schedules(); w3.schedules()
check("a half share whose slot passed: its rest queued under its own slot, then the next slot listed and queued, nothing lost or doubled",
      [q[1] for q in QS] == ["every/60/%d/%s" % (s_, n) for s_ in (slot, slot + 1) for n in (u(1), u(2))] and len(WALKS) == 2, (QS, WALKS))
# the rest of a share whose queueing fails: the same rest again, not before a minute, never the listing again
QF2 = {"left": 0}
def fenq(a, key, inp, depth, chain=None):
    if QF2["left"]: QF2["left"] -= 1; raise RuntimeError("queue down")
    QS.append((a["id"], key, inp.get("fe")))
T[0] = (slot + 5) * 60 + 1; slot = int(T[0] // 60); del QS[:]; del WALKS[:]; w3.enqueue = fenq
w3.schedules(); QF2["left"] = 1; T[0] += 1; w3.schedules()
check("the rest's queueing failed: kept, its slot not marked", len(QS) == 1 and w3.fe_left.get(A_S[0], [None, []])[1] == [(u(2), None)] and w3.slots.get(A_S[0]) != (60, slot), (QS, w3.fe_left))
T[0] += 30; w3.schedules(); n30 = len(QS); T[0] += 31; w3.schedules()
check("...tried again after a minute, not before; queued once, listed once", n30 == 1 and [q[1] for q in QS] == ["every/60/%d/%s" % (slot, n) for n in (u(1), u(2))]
      and len(WALKS) == 1 and w3.slots.get(A_S[0]) == (60, slot), (QS, WALKS))
# with time to spare (the default) one pass queues every share, as before
schedules.SCHEDULES_S = 2.0; w3.enqueue = lambda a, key, inp, depth, chain=None: QS.append((a["id"], key, inp.get("fe")))
w3.autos = {x: NODES[x] for x in A_S}; w3.slots = {}; del QS[:]; T[0] += 60; w3.schedules()
check("with time to spare one pass queues every share", len(QS) == 6 and all(w3.slots.get(x) == (60, int(T[0] // 60)) for x in A_S), QS)
records_find.find = real_find

check("for_each_nodes itself still answers a plain list (none when refused)", w.for_each_nodes(NODES[A_FAIL], {"kind": "Thing"}) == [])

print("worker schedule: %d ok, %d bad" % (OK[0], len(BAD)))
for b in BAD: print("BAD", b)
sys.exit(1 if BAD else 0)
