"""Runs claimed on every process: two workers that share one queue run each of a thousand items once and the items of one key in order,
one at a time; a worker that dies leaves its items to the other; a process that does not lead claims and does nothing else. The queue
here keeps the rules of the database's claim in order, in memory; the database's own is tested where there is one.

  python3 core/tests/api/runs/test_everywhere.py"""

import os
import random
import sys
import threading
import time
import types
import uuid

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import nodes
from core.api.request import context
from core.api.runs import claim
from core.api.runs import outcomes
from core.api.runs import queue
from core.api.runs import state
from core.api.runs import steps
from core.api.runs import triggers
from core.api.runs import worker
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above

COUNT = [0, 0]


def check(name, good, got=None):
    COUNT[not good] += 1; print(("ok   " if good else "FAIL ") + name + ("" if good else "  · %r" % (got,)), flush=True)


class Shared:
    """open items in the order they were queued; an item is taken when no earlier open one has its key and no lease on it is live"""
    def __init__(s): s.lk = threading.Lock(); s.open = {}; s.lease = {}; s.ran = []; s.renewed = 0; s.asked = []
    def claim(s, caller, a, rid=None, dry=False):
        with s.lk:
            s.asked.append(a); keys = set(); now = time.monotonic()
            for i, key in s.open.items():
                if key in keys: continue
                if key is not None: keys.add(key)
                if s.lease.get(i, (0, None))[0] > now: continue
                token = uuid.uuid4().hex
                if not dry: s.lease[i] = (now + a["seconds"], token)
                return {"item": i, "lease": token, "body": {"kind": "Work", "trigger": "fact/1", "input": {"node": key}}}
    def live(s, i, token): return s.lease.get(i, (0, None))[1] == token and s.lease[i][0] > time.monotonic()
    def renew(s, caller, i, token, seconds):
        with s.lk:
            if not s.live(i, token): raise RuntimeError("not the live lease")
            s.lease[i] = (time.monotonic() + seconds, token); s.renewed += 1
    def done(s, caller, a, rid=None, dry=False):
        with s.lk:
            if not s.live(a["item"], a["lease"]): raise RuntimeError("not the live lease")
            del s.open[a["item"]]; s.ran.append(a["item"])


Q = Shared(); claim.claim, claim.done, claim.renew = Q.claim, Q.done, Q.renew
nodes.node_or_none = lambda *a, **k: None
state.EVERYWHERE, state.LEASE_S, state.RENEW_S = True, 0.5, 0.1
BUSY, CLASH, BY = {}, [], {}
LK = threading.Lock()


def process(name, leads):
    w = worker.Worker("00000000-0000-4000-8000-000000000001", tick=0.02); w.wid = w.op; w.dead = False; w.turns = set()
    w.L = types.SimpleNamespace(up=True, leader=leads, alone=lambda: leads); w.on = lambda: True
    w.triggers = lambda: w.turns.add("triggers"); w.schedules = lambda: w.turns.add("schedules"); w.clock = lambda: w.turns.add("clock"); w.lifetime = lambda named: None

    def run_one(c):
        key = c["body"]["input"]["node"]
        with LK:
            if BUSY.get(key, 0) and key is not None: CLASH.append(key)
            BUSY[key] = BUSY.get(key, 0) + 1
        time.sleep(random.random() * 0.002)
        if w.dead: time.sleep(3600)                               # the process is gone: it ends nothing
        with LK: BUSY[key] -= 1; BY[c["item"]] = name
        claim.done(w.wid, {"item": c["item"], "lease": c["lease"], "result": {}})
    w.run_one = run_one
    w._nrun = 8; w.start_runners()
    for loop in worker.LOOPS: threading.Thread(target=w.repeat_turns, args=(loop,), daemon=True).start()
    return w


def wait(until, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not until(): time.sleep(0.01)
    return until()


ITEMS = ["item%04d" % i for i in range(1000)]; KEY = {i: "key%02d" % random.randrange(60) if random.random() < 0.9 else None for i in ITEMS}
for i in ITEMS: Q.open[i] = KEY[i]
a, b = process("a", True), process("b", False)
check("a thousand items over two processes, each once", wait(lambda: not Q.open, 30) and sorted(Q.ran) == ITEMS, (len(Q.open), len(Q.ran)))
check("both took part", {"a", "b"} <= set(BY.values()), {v: list(BY.values()).count(v) for v in set(BY.values())})
check("the items of one key never at the same time", not CLASH, CLASH[:5])
check("...and in the order they were queued", all([i for i in Q.ran if KEY[i] == k] == [i for i in ITEMS if KEY[i] == k] for k in set(KEY.values()) if k))
check("a claim asks for order and a short lease", all(x.get("in_order") is True for x in Q.asked))
check("the process that does not lead only takes items", b.turns == set() and a.turns >= {"triggers", "clock"}, (a.turns, b.turns))

# one process dies with items in hand
Q.ran.clear(); BY.clear(); BUSY.clear(); more = ["more%03d" % i for i in range(200)]
b.dead = True; real = claim.renew
claim.renew = lambda wid, i, token, seconds: real(wid, i, token, seconds) if HOLD.get(i) != "b" else time.sleep(3600)
HOLD: dict = {}
run_b = b.run_one
def run_dead(c): HOLD[c["item"]] = "b"; time.sleep(3600)          # taken by the dead process: never renewed, never ended
b.run_one = run_dead
with Q.lk: Q.open.update({i: None for i in more})
b.kick(8); a.kick(8)
check("the dead process took some", wait(lambda: len(HOLD) > 0, 5), HOLD)
b.stop = True
check("its items are taken again and all are done once", wait(lambda: not Q.open, 20) and sorted(Q.ran) == more and set(BY.values()) == {"a"}, (len(Q.open), len(Q.ran), len(HOLD)))

# a run longer than its lease keeps it
Q.ran.clear(); claim.renew = real
def long_run(c): time.sleep(1.2); claim.done(a.wid, {"item": c["item"], "lease": c["lease"], "result": {}})
a.run_one = long_run; n0 = Q.renewed
with Q.lk: Q.open["long"] = None
a.kick()
check("a run longer than its lease keeps the item to itself", wait(lambda: not Q.open, 5) and Q.ran == ["long"] and Q.renewed - n0 >= 5, (Q.ran, Q.renewed - n0))
a.stop = True

# a run whose lease is not renewed any more knows it, and writes nothing
class NotOurs(RuntimeError): sqlstate = "23514"


def refuses(*_a): raise NotOurs("not the live lease")


def away(*_a): raise RuntimeError("the database is away")


def lost_after(renew, seconds):
    claim.renew = renew
    with queue.Kept("w", {"item": "i", "lease": "l"}) as k: return not k.lost and wait(lambda: k.lost, seconds), steps.lease_lost()


said = lost_after(refuses, 0.35); check("another run took the item: this one knows at its next renewal", said == (True, True), said)
said = lost_after(away, 2); check("no renewal for as long as a lease lasts: the same", said == (True, True), said)
claim.renew = lambda *_a: None
with queue.Kept("w", {"item": "i", "lease": "l"}) as k: time.sleep(0.8); said = k.lost, steps.lease_lost()
check("a renewed one goes on", said == (False, False), said); check("nothing of it stays on the thread", not steps.lease_lost())
context.LOCAL.run_as = "me"; context.LOCAL.applied = 0; context.LOCAL.kept = types.SimpleNamespace(lost=True)
try: steps.act("me", [{"op": "node"}]); said = None
except outcomes.Refused as e: said = str(e)
finally: context.LOCAL.run_as = context.LOCAL.kept = None
check("a write of a run that lost its item is refused before it is made", said == steps.LOST, said)

class Breaks(worker.Worker):
    def __init__(s): s.wid = s.op = "w"; s.autos = {"a": {}}; s.open_ev = {}; s.begun = set(); s.said = []
    def guard(s, *_a): return None
    def run(s, *_a): raise ValueError("broken")
    def last_run(s, *a): s.said.append(a[3])


def broken(lost):
    d = Breaks(); d.lease_end = []; was = nodes.node_or_none, claim.done
    nodes.node_or_none = lambda *_a: {"id": "i", "rev": 1, "body": {"kind": "Work", "automation": "a", "automation_rev": 1, "depth": 1}}
    claim.done = lambda *_a: d.lease_end.append(1); context.LOCAL.kept = types.SimpleNamespace(lost=lost)
    try: d.run_one({"item": "i", "lease": "l"}); return d.said
    finally: nodes.node_or_none, claim.done = was; context.LOCAL.kept = None


said = broken(False), broken(True)
check("a run that breaks is filed as failed, unless another run holds its item now", said == (["failed"], []), said)

# the order key, and the switch off
hook = {"id": "x", "body": {"trigger": {"on": "fact", "kind": "C", "fact_kind": "hook"}}}
check("a hook's items are ordered by their event, others by their record, a slot by nothing",
      [triggers.order_of(hook, {"node": "n", "on": "fact", "event": 7}), triggers.order_of(hook, {"node": "n", "on": "create"}), triggers.order_of(hook, {"slot": 3})] == ["event:7", "n", None])
state.EVERYWHERE = False
check("switched off: one long lease, as one process claims", queue.lease("q") == {"queue": "q", "seconds": 3600})
c = process("c", False); time.sleep(0.2)
check("...and a process that does not lead claims nothing", not c.may_claim() and c.turns == set(), c.turns); c.stop = True

print("%s: %d ok, %d failed" % ("everywhere ok" if not COUNT[1] else "FAILED", COUNT[0], COUNT[1])); sys.stdout.flush(); os._exit(1 if COUNT[1] else 0)
