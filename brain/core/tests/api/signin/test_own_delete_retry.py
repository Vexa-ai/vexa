"""A delete whose erase fails is tried again, each time after a longer wait, told to the operator, and claimed once. No database: the queue, the erase and the
person's facts are stand-ins.
  python3 core/tests/api/signin/test_own_delete_retry.py"""

import contextlib
import os
import sys
import types

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.signin import own_delete
from core.tests import client

C = client.Checks()
P, Q = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"
NOW = [1000.0]
own_delete.time = types.SimpleNamespace(monotonic=lambda: NOW[0], time=lambda: 5000.0 + NOW[0])

# ---- the wait ----------------------------------------------------------------------------------------------------------------
DUE, TRIED, BROKEN, BUSY, TOLD = [(P, "h1", 1.0), (Q, "h2", 1.0)], [], {"h1"}, set(), []
own_delete.queue = TOLD.append
def tried(person, h, qdue):
    TRIED.append(h)
    if h in BUSY: raise own_delete.erase.UnderWay()
    if h in BROKEN: raise RuntimeError("refused")
    DUE.remove((person, h, qdue)); return True
run_one, own_delete.run_one, own_delete.due_now = own_delete.run_one, tried, lambda: list(DUE)

C.add("a failing delete holds up no other", own_delete.sweep_once() == 1 and TRIED == ["h1", "h2"])
own_delete.sweep_once()
C.add("it is not tried again at once", TRIED == ["h1", "h2"])
waits = []
for _ in range(12):
    until, wait = own_delete.WAITING["h1"]; waits.append(wait)
    NOW[0] = until - 1; n = len(TRIED); own_delete.sweep_once(); early = len(TRIED) - n
    NOW[0] = until; own_delete.sweep_once()
    if early or len(TRIED) != n + 1: waits.append("wrong")
C.add("each wait is twice the last, up to an hour", waits == [10, 20, 40, 80, 160, 320, 640, 1280, 2560, 3600, 3600, 3600], waits)
C.add("the operator is told once, after the fifth try", TOLD == [{"kind": "delete-failing", "person": P, "hash": "h1", "tries": 5, "error": "RuntimeError"}], TOLD)
NOW[0] += 86400; own_delete.sweep_once(); NOW[0] += 3600; own_delete.sweep_once()
C.add("... and again a day later, once", [t["tries"] for t in TOLD] == [5, own_delete.FAILED["h1"][0] - 1], TOLD)
def unreachable(body): raise RuntimeError("no database")
own_delete.queue = unreachable; NOW[0] += 86400
C.add("a delete goes on being tried when the operator cannot be told", own_delete.sweep_once() == 0 and "h1" in own_delete.WAITING)
own_delete.queue = TOLD.append
BROKEN.clear(); NOW[0] += 3600
C.add("once nothing stands in its way it goes through, and nothing waits", own_delete.sweep_once() == 1 and own_delete.WAITING == own_delete.FAILED == {})
DUE.append((P, "h4", 1.0)); BUSY.add("h4"); own_delete.sweep_once()
C.add("a delete another process is at is no failure", own_delete.WAITING == own_delete.FAILED == {})
BUSY.clear()
C.add("... and is looked at again in the next pass", own_delete.sweep_once() == 1 and TRIED[-2:] == ["h4", "h4"], TRIED[-2:])
def outlasted(person, h, qdue): TRIED.append(h); raise own_delete.erase.Outlasted()
own_delete.run_one = outlasted; DUE.append((P, "h5", 1.0)); TOLD.clear(); NOW[0] += 86400
for _ in range(5): own_delete.sweep_once(); NOW[0] = own_delete.WAITING["h5"][0]
C.add("an erase that outlasted its stop waits longer each time, and the operator is told after five", own_delete.WAITING["h5"][1] == 160
      and [t["kind"] for t in TOLD] == ["delete-failing"], (own_delete.WAITING, TOLD))
own_delete.run_one = tried; DUE.clear(); own_delete.sweep_once()
DUE.append((P, "h3", 1.0)); BROKEN.add("h3"); own_delete.sweep_once(); DUE.clear(); own_delete.sweep_once()
C.add("an entry closed meanwhile is forgotten", own_delete.WAITING == own_delete.FAILED == {})

# ---- the claim ---------------------------------------------------------------------------------------------------------------
FACT, WROTE = [{"kind": "delete-start", "at": 1, "due": 2, "hash": "h"}], []
own_delete.transaction = types.SimpleNamespace(tx=lambda person: contextlib.nullcontext())
own_delete.latest = lambda c, person: FACT[0]
def write(person, body, expect):
    if not expect(FACT[0]): raise own_delete.Stale()
    WROTE.append(body["kind"]); FACT[0] = body
own_delete.own_write = write
C.add("the claim is written once", own_delete.claim(P, "h", False) and own_delete.claim(P, "h", False) and WROTE == ["delete-run"], WROTE)
C.add("another act's claim is not this one's", not own_delete.claim(P, "other", False) and WROTE == ["delete-run"])
FACT[0] = {"kind": "delete-off", "hash": "h"}
C.add("a delete taken back is not claimed", not own_delete.claim(P, "h", False))
C.done("own_delete_retry")
