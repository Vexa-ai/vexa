"""Runner-share (stage after queue-first: 8 runners on a request pool of 8, pool.free 0, the tick's
triggers ~20 s a tick waiting for a connection; /readyz worker.queue null while behind). Run for real in the worker (Worker.nrun,
start_runners, kick, events_open, loop). Checks:
  1 nrun: RUNNERS, never more than the pool's max less POOL_KEEP, at least 1; no pool (a test or a stand-in): RUNNERS;
  2 start_runners starts nrun() threads, and a kick wakes at most nrun();
  3 events_open runs every tick, also while behind (s.more): /readyz worker.queue.checked_s_ago is fresh; the schedules still wait
    while behind.
"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.runs import state
from core.api.runs import figures
from core.api.runs import worker
from core.tests.api.stand_in import stand_in
import os, sys, threading, time, types, uuid
from core.tests.api import listen_standin
OK, BAD = [0], []
def check(name, ok, got=None):
    if ok: OK[0] += 1
    else: BAD.append(name); print("WRONG", name, got)
OP = str(uuid.uuid4())
def mk(pmax):
    stand_in(types.SimpleNamespace(seedkeys=types.SimpleNamespace(key_id=lambda op, k: str(uuid.uuid5(uuid.NAMESPACE_URL, op + k))),
                                listen=listen_standin.standin(), AGENT=threading.local(), connections=None,
                                pool=None if pmax is None else types.SimpleNamespace(max_size=pmax)))
    return worker.Worker(OP, tick=0.02)
check("1 pool 8: 8 - POOL_KEEP runners", mk(8).nrun() == 8 - state.POOL_KEEP == 5, mk(8).nrun())
check("1 pool 16: RUNNERS", mk(16).nrun() == state.RUNNERS, mk(16).nrun())
check("1 pool 2: at least one runner", mk(2).nrun() == 1, mk(2).nrun())
check("1 no pool: RUNNERS", mk(None).nrun() == state.RUNNERS, mk(None).nrun())
w = mk(8); w.start_runners()
check("2 start_runners starts nrun() threads", len(w.runners) == 5, len(w.runners))
w.kick(20)
check("2 a kick wakes at most nrun()", w.kicks <= 5, w.kicks)
w.stop = True
with w.cv: w.cv.notify_all()
w = mk(None); state.INST[:] = [w]; E = [0]; S_ = [0]
def window():
    with w.lk: w.more = True                                      # always behind
    return False
def events_open(): E[0] += 1; return False
def schedules(): S_[0] += 1
w.window = window; w.events_open = events_open; w.schedules = schedules; w.claim_one = lambda: None
w.on = lambda: True; w.clock = lambda: None; w.lifetime = lambda ch: None
state.CLAIM_S = 0.0
threading.Thread(target=w.loop, daemon=True).start(); time.sleep(0.4); w.stop = True
check("3 events_open every tick while behind", E[0] >= 3 and E[0] >= figures.seen()["ticks"] - 1, (E[0], figures.seen()["ticks"]))
check("3 the schedules still wait while behind", S_[0] == 0, S_[0])
tg = figures.seen()["triggers"]
check("4 trigger-seen: /readyz worker.triggers has counts and ms by step", {"windows", "events", "outside", "fired", "dropped", "reads", "ms"} <= set(tg)
      and {"top", "prep", "held", "read", "fire", "place", "total"} <= set(tg["ms"]), tg)
print("runner share: %d ok, %d wrong" % (OK[0], len(BAD))); sys.exit(1 if BAD else 0)
