"""A delete whose erase fails is tried again, each time after a longer wait, told to the operator, and claimed once. No database: the queue, the erase and the
person's facts are stand-ins.
  python3 core/tests/api/signin/test_own_delete_retry.py"""

import contextlib
import os
import sys
import types

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.request import backoff
from core.api.request import expiring
from core.api.signin import account_end
from core.api.signin import account_end_sweep as sweep_
from core.tests import client

C = client.Checks()
P, Q = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"
NOW = [1000.0]
account_end.time = sweep_.time = backoff.time = expiring.time = types.SimpleNamespace(monotonic=lambda: NOW[0], time=lambda: 5000.0 + NOW[0], sleep=lambda t: None)
def waiting(h): return sweep_.RETRY.keys.get(h)          # (not before, the seconds waited, the failures one after another)

# ---- the wait ----------------------------------------------------------------------------------------------------------------
DUE, TRIED, BROKEN, BUSY, TOLD = [(P, "h1", 1.0), (Q, "h2", 1.0)], [], {"h1"}, set(), []
sweep_.notice = TOLD.append
def tried(person, h, qdue):
    TRIED.append(h)
    if h in BUSY: raise sweep_.erase.UnderWay()
    if h in BROKEN: raise RuntimeError("refused")
    DUE.remove((person, h, qdue)); return True
run_one, sweep_.run_one, sweep_.due_now = sweep_.run_one, tried, lambda lim=100: (list(DUE), DUE[0][2] if DUE else None)
def sweep(): return sweep_.sweep_once()[0]

C.add("a failing delete holds up no other", sweep() == 1 and TRIED == ["h1", "h2"])
sweep()
C.add("it is not tried again at once", TRIED == ["h1", "h2"])
waits = []
for _ in range(12):
    until, wait, _n = waiting("h1"); waits.append(wait)
    NOW[0] = until - 1; n = len(TRIED); sweep(); early = len(TRIED) - n
    NOW[0] = until; sweep()
    if early or len(TRIED) != n + 1: waits.append("wrong")
C.add("each wait is twice the last, up to an hour", waits == [10, 20, 40, 80, 160, 320, 640, 1280, 2560, 3600, 3600, 3600], waits)
C.add("the operator is told once, after the fifth try", TOLD == [{"kind": "delete-failing", "person": P, "hash": "h1", "tries": 5, "error": "RuntimeError"}], TOLD)
NOW[0] += 86400; sweep(); NOW[0] += 3600; sweep()
C.add("... and again a day later, once", [t["tries"] for t in TOLD] == [5, waiting("h1")[2] - 1], TOLD)
def unreachable(body): raise RuntimeError("no database")
sweep_.notice = unreachable; NOW[0] += 86400
C.add("a delete goes on being tried when the operator cannot be told", sweep() == 0 and waiting("h1"))
sweep_.notice = TOLD.append
BROKEN.clear(); NOW[0] += 3600
C.add("once nothing stands in its way it goes through, and nothing waits", sweep() == 1 and sweep_.RETRY.keys == {})
DUE.append((P, "h4", 1.0)); BUSY.add("h4"); sweep()
C.add("a delete another process is at is no failure", sweep_.RETRY.keys == {})
BUSY.clear()
C.add("... and is looked at again in the next pass", sweep() == 1 and TRIED[-2:] == ["h4", "h4"], TRIED[-2:])
def outlasted(person, h, qdue): TRIED.append(h); raise sweep_.erase.Outlasted()
sweep_.run_one = outlasted; DUE.append((P, "h5", 1.0)); TOLD.clear(); NOW[0] += 86400
for _ in range(5): sweep(); NOW[0] = waiting("h5")[0]
C.add("an erase that outlasted its stop waits longer each time, and the operator is told after five", waiting("h5")[1] == 160
      and [t["kind"] for t in TOLD] == ["delete-failing"], (sweep_.RETRY.keys, TOLD))
sweep_.run_one = tried; DUE.clear(); sweep()
DUE.append((P, "h3", 1.0)); BROKEN.add("h3"); sweep(); DUE.clear(); sweep()
C.add("a start closed meanwhile is forgotten", sweep_.RETRY.keys == {})
DUE.append((P, "h6", 1.0)); BROKEN.add("h6")
C.add("the sweep says when the next start is due", sweep_.sweep_once()[1] == 1.0)
DUE.clear(); BROKEN.clear()
C.add("... and none when no start is open", sweep_.sweep_once() == (0, None))

# ---- the claim ---------------------------------------------------------------------------------------------------------------
FACT, WROTE = [{"kind": "delete-start", "at": 1, "due": 2, "hash": "h"}], []
sweep_.transaction = types.SimpleNamespace(tx=lambda person: contextlib.nullcontext())
account_end.latest = lambda c, person: FACT[0]
def write(person, body, expect):
    if not expect(FACT[0]): raise account_end.Stale()
    WROTE.append(body["kind"]); FACT[0] = body
account_end.own_write = write
C.add("the claim is written once", sweep_.claim(P, "h", False) and sweep_.claim(P, "h", False) and WROTE == ["delete-run"], WROTE)
C.add("another act's claim is not this one's", not sweep_.claim(P, "other", False) and WROTE == ["delete-run"])
FACT[0] = {"kind": "delete-off", "hash": "h"}
C.add("a delete taken back is not claimed", not sweep_.claim(P, "h", False))
C.done("own_delete_retry")
