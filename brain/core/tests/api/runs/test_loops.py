"""The worker's four loops, each on its own thread: a slow one holds no other back; a process that does not lead does nothing; while
automations are off only the upkeep goes on; and no schedule is queued while events wait.

  python3 core/tests/api/runs/test_loops.py"""

import os
import sys
import threading
import time
import types

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.connections import calls
from core.api.runs import state
from core.api.runs import figures
from core.api.runs import worker
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above

COUNT = [0, 0]


def check(name, good, got=None):
    COUNT[not good] += 1; print(("ok   " if good else "FAIL ") + name + ("" if good else "  · %r" % (got,)), flush=True)


calls.CFG = None
N: dict = {}
SLOW: dict = {}
LEAD, ON = [True], [True]


def did(name):
    def go(*a):
        N[name] = N.get(name, 0) + 1
        time.sleep(SLOW.get(name, 0))
        if isinstance(SLOW.get(name + "!"), Exception): raise SLOW[name + "!"]
    return go


class Bare(worker.Worker):
    """the loops with counted turns in place of their work: no database"""
    def __init__(s):
        super().__init__("00000000-0000-4000-8000-000000000001", tick=0.02)
        s.L = types.SimpleNamespace(up=False, alone=lambda: LEAD[0], leader=True)
        s.triggers, s.schedules, s.clock = did("triggers"), did("schedules"), did("clock")
        s.lifetime = lambda named: did("lifetime")(); s.start_runners = lambda: None
        s.events_open = lambda: did("head")() or s.head_waits; s.head_waits = False
    def on(s): did("on")(); return ON[0]


w = Bare()
for name in worker.LOOPS: threading.Thread(target=w.repeat_turns, args=(name,), daemon=True).start()


def over(seconds):
    N.clear(); time.sleep(seconds); return dict(N)


time.sleep(0.2); n = over(0.5)
check("each loop takes its turns", all(n.get(k, 0) >= 3 for k in ("triggers", "schedules", "clock", "lifetime", "head")), n)
SLOW["schedules"] = 1.0; n = over(0.5)
check("a slow listing holds no event and no upkeep back", n.get("triggers", 0) >= 3 and n.get("clock", 0) >= 3, n)
SLOW.clear(); SLOW["lifetime"] = 1.0; time.sleep(1.1); n = over(0.5)
check("a long cleaning holds no event, schedule or queue back", all(n.get(k, 0) >= 3 for k in ("triggers", "schedules", "head")), n)
SLOW.clear(); time.sleep(1.1)
SLOW["clock!"] = RuntimeError("no"); e0 = figures.phase_errors()["clock"]; n = over(0.4)
check("one part of the upkeep that fails is counted and the next is done", n.get("lifetime", 0) >= 3 and figures.phase_errors()["clock"] > e0, n)
SLOW.clear(); SLOW["triggers!"] = RuntimeError("no"); time.sleep(0.1); n = over(0.4)
check("no schedule is queued after a read that failed", n.get("schedules", 0) == 0 and n.get("triggers", 0) >= 3, n)
SLOW.clear(); time.sleep(0.2); w.head_waits = True; time.sleep(0.1); n = over(0.3)
check("no schedule is queued while events wait at the queue's head", n.get("schedules", 0) == 0, n)
w.head_waits = False; time.sleep(0.1)
ON[0] = False; time.sleep(0.1); n = over(0.4)
check("automations off: the upkeep alone", set(n) <= {"clock", "lifetime", "on"} and n.get("clock", 0) >= 3 and state.C["on"] == 0 and not w.may_claim(), n)
ON[0] = True; LEAD[0] = False; time.sleep(0.1); n = over(0.4)
check("a process that does not lead does nothing", n == {} and state.C["standby"] == 1 and not w.may_claim(), n)
LEAD[0] = True; time.sleep(0.2); n = over(0.4)
check("...and all of it once it leads", all(n.get(k, 0) >= 3 for k in ("triggers", "schedules", "clock", "head")), n)
SLOW["on!"] = RuntimeError("no"); time.sleep(0.1); n = over(0.3)
check("the settings could not be read: no runner claims, and all is read again after", not w.may_claim() and "triggers" not in n and w.dirty, n)
SLOW.clear(); w.stop = True; time.sleep(0.3)   # no loop is printing when the process ends

print("%s: %d ok, %d failed" % ("loops ok" if not COUNT[1] else "FAILED", COUNT[0], COUNT[1])); sys.exit(1 if COUNT[1] else 0)
