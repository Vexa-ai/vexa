"""A delete whose erase fails is tried again, each time after a longer wait, and claimed once. No database: the queue, the erase and the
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
DUE, TRIED, BROKEN = [(P, "h1", 1.0), (Q, "h2", 1.0)], [], {"h1"}
def tried(person, h, qdue):
    TRIED.append(h)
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
BROKEN.clear(); NOW[0] += 3600
C.add("once nothing stands in its way it goes through, and nothing waits", own_delete.sweep_once() == 1 and own_delete.WAITING == {})
DUE.append((P, "h3", 1.0)); BROKEN.add("h3"); own_delete.sweep_once(); DUE.clear(); own_delete.sweep_once()
C.add("an entry closed meanwhile is forgotten", own_delete.WAITING == {})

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
