"""Worker-event-wake: a name from the change listener wakes the worker's tick at once,
instead of waiting out its sleep; names of the worker's own automations and identities alone never do (its run fact names them each run)."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.runs import state
from core.api.runs import worker
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import os, sys, threading
HERE = os.path.join(BRAIN, "core", "tests"); 

failed = 0
def check(name, ok):
    global failed
    print(("ok   " if ok else "FAIL ") + name); failed += 0 if ok else 1

class Bare:                                # the attributes named() reads, no database
    named, is_own = worker.Worker.named, worker.Worker.is_own
    def __init__(s):
        s.lk = threading.Lock(); s.wake = threading.Event(); s.wakes = {"triggers": s.wake, "upkeep": threading.Event()}; s.queue = "q"; s.coll = "c"; s.live = set(); s.autos = {"a": 1}
        s.known = {"k"}; s.idents = {"i"}; s.changed = s.dirty = s.queue_named = s.auto_named = s.clock_named = False; s.why = None
        s.kicked = 0
    def kick(s, n=1): s.kicked += 1

w = Bare(); w.named({"some-record"})
check("a record named wakes every loop", w.wake.is_set() and w.wakes["upkeep"].is_set() and w.changed and w.ends_named)
w = Bare(); w.named({"a", "i", "k"})
check("the worker's own automation and identities alone never wake it", not w.wake.is_set() and w.changed)
w = Bare(); w.named(None)
check("«anything changed» (None) wakes it", w.wake.is_set())
w = Bare(); w.named(set())
check("nothing named, nothing woken", not w.wake.is_set())
w = Bare(); w.named({"q"})
check("the queue named: a runner kicked and the tick woken", w.kicked == 1 and w.wake.is_set())
check("WAKE_GAP_S is a short tuning gap", 0 < state.WAKE_GAP_S < 1)
print("all passed" if not failed else "%d failed" % failed)
sys.exit(failed > 0)
