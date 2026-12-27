"""What the worker does first: events before schedules, and one failure never stops the rest. Run for real in the worker (Worker.triggers,
Worker.loop, phase) with the window, the schedules pass and the queue replaced by counters:
  1 behind (a window closed full, read until WINDOWS_S, or left at READS_PER_TICK): no schedules pass that tick;
  2 caught up: the schedules pass runs, once a tick; after ticks behind, the first tick caught up runs it (no starvation once caught up);
  3 a triggers phase that raises (the enqueue's Fail 503 on lock 7005) does not stop the queue: the runners still claim, the
    failure is counted in PHASES (/readyz worker_phase_errors) and in errors, and the stream is read again next tick;
  4 a runner whose claim raises is counted (PHASES work, errors), and the runners go on claiming (no runner dies on one failure);
  5 queue-first: the schedules pass runs on a thread of its own, after triggers (not inside it); no schedules pass runs while event items wait
    unclaimed at the queue's head, and a constant in-flight event load (items claimed and running) never starves them.
  python3 core/tests/api/runs/test_priority.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.runs import schedules
from core.api.runs import state
from core.api.runs import triggers
from core.api.runs import figures
from core.api.runs import worker
from core.tests.api.stand_in import stand_in
import os, sys, threading, time, types, uuid

from core.tests.api import listen_standin

OK, BAD = [0], []
def check(name, c, got=None):
    if c: OK[0] += 1; print("ok   " + name, flush=True)
    else: BAD.append(name); print("FAIL %s  · %r" % (name, got), flush=True)


class Fail(Exception):
    def __init__(s, status, msg="", **k): super().__init__(msg); s.status = status


OP = str(uuid.UUID(int=1))
LISTEN = listen_standin.standin(); L = LISTEN.L
stand_in(types.SimpleNamespace(seedkeys=types.SimpleNamespace(key_id=lambda op, k: str(uuid.uuid5(uuid.NAMESPACE_URL, op + k))), Fail=Fail,
                            listen=LISTEN, AGENT=threading.local(), connections=None))

# ---- the loop: triggers, then schedules, with the queue on the runners ---------------------------------------------------
w2 = worker.Worker(OP, tick=0.02)
M = {"window": 0, "schedules": 0, "claims": 0, "raise_triggers": 0, "raise_claim": 0, "ticks_behind": 0, "on_the_tick": 0}
STATE = ["behind"]
def window2():
    M["window"] += 1
    with w2.lk: w2.more = False
    if M["raise_triggers"]:                                       # what fire() -> enqueue() -> act() raised on a live deployment
        M["raise_triggers"] -= 1
        raise Fail(503, "another write kept a brain-wide write lock for 3 s: retry")
    if STATE[0] == "behind":
        M["ticks_behind"] += 1
        with w2.lk: w2.more = True
        return True
    if STATE[0] == "capped":                                      # left at READS_PER_TICK: the next tick reads on
        with w2.lk: w2.more = True
    return False
def schedules2():
    M["schedules"] += 1
    if threading.current_thread().name != "worker-schedules": M["on_the_tick"] += 1
def claim_one2():
    M["claims"] += 1
    if M["raise_claim"]: M["raise_claim"] -= 1; raise RuntimeError("claim: 503")
    return None
w2.window = window2; w2.claim_one = claim_one2; w2.schedules = schedules2
w2.on = lambda: True; w2.clock = lambda: None; w2.lifetime = lambda ch: None
state.CLAIM_S = 0.0; triggers.WINDOWS_S = 0.01                               # every tick reads and kicks the runners (no listener named anything)
threading.Thread(target=w2.loop, daemon=True).start()
time.sleep(0.3)
check("1 ticks behind: the windows read, the queue claimed (runners), no schedules pass", M["ticks_behind"] >= 3 and M["claims"] >= 3 and M["schedules"] == 0, dict(M))
STATE[0] = "capped"; s0 = M["schedules"]; time.sleep(0.2)
check("1 left at READS_PER_TICK: no schedules pass", M["schedules"] == s0, dict(M))
STATE[0] = "caught"; time.sleep(0.2)
check("2 caught up: the schedules pass runs (not starved once caught up)", M["schedules"] >= 1, dict(M))
check("5 the schedules pass runs on its own thread, never inside triggers or on the tick's thread; /readyz has its time",
      M["on_the_tick"] == 0 and schedules.SCHED["ms"] is not None and "schedules" not in state.SEEN["phase_ms"], (dict(M), dict(schedules.SCHED), state.SEEN["phase_ms"]))
STOP_LOAD = threading.Event()
def steady():                                                     # a constant in-flight event load: items claimed and done all the time
    k = 0
    while not STOP_LOAD.is_set():
        k += 1
        with state.CL: w2.open_ev["ev-%d" % k] = time.time() - 30; w2.open_ev.pop("ev-%d" % (k - 3), None)
        time.sleep(0.002)
threading.Thread(target=steady, daemon=True).start()
time.sleep(0.05); s0 = M["schedules"]; time.sleep(0.3)
q = figures.seen()["queue"]
check("5 under a constant in-flight event load (runners free), the schedules phase still runs (no starving)",
      M["schedules"] - s0 >= 3, (dict(M), s0))
check("5 /readyz worker.queue still shows the open event items, the oldest ~30 s old", q["event_items_open"] is True and 29 <= q["oldest_open_event_age_s"] <= 35, q)
STOP_LOAD.set(); time.sleep(0.05)
with state.CL: w2.open_ev.clear()
w2.events_open = lambda: True                                     # the runners saturated and an event item at the queue's head
time.sleep(0.1); s0 = M["schedules"]; time.sleep(0.2)
check("5 event items waiting unclaimed at the queue's head: no schedules pass", M["schedules"] == s0, dict(M))
del w2.events_open; time.sleep(0.2)
check("5 the head no longer an event item: the schedules pass runs again", M["schedules"] > s0, dict(M))
p0, e0, c0, s0 = figures.phase_errors()["triggers"], state.C["errors"], M["claims"], M["schedules"]
STATE[0] = "behind"; M["raise_triggers"] = 3
while M["raise_triggers"] == 3: time.sleep(0.001)
time.sleep(0.005); s0 = M["schedules"]; time.sleep(0.3)            # counted from the first failed read on: before it the last read was good
pe = figures.phase_errors()
check("3 an enqueue 503 in triggers does not stop the queue: the runners claim on those ticks", M["claims"] - c0 >= 3 and M["raise_triggers"] == 0, dict(M))
check("3 each failed triggers phase is counted (PHASES, /readyz worker_phase_errors) and in errors", pe["triggers"] - p0 == 3 and state.C["errors"] - e0 >= 3, (pe, state.C["errors"] - e0))
check("3 a failed triggers phase queues no schedules pass", M["schedules"] == s0, dict(M))
c0 = M["claims"]; w0 = figures.phase_errors()["work"]; M["raise_claim"] = 2; time.sleep(0.4)
check("4 a runner whose claim raises is counted (PHASES work) and the runners go on claiming", figures.phase_errors()["work"] - w0 == 2 and M["claims"] - c0 >= 4, (figures.phase_errors(), M["claims"] - c0))
w2.stop = True
check("phase_errors() is a copy by phase", set(figures.phase_errors()) == {"triggers", "schedules", "work", "connections", "clock", "lifetime", "stale"})
print("worker priority: %d ok, %d wrong" % (OK[0], len(BAD))); sys.exit(1 if BAD else 0)
