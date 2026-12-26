"""No work queue: on a brain where no package made worker:queue, the worker claims nothing and says so once, with no traceback, and
says once when the queue is there. Run for real in the worker (Worker.claim_one) and in claim.claim, the core's refusal a stand-in:
  1 claim.claim: the claim refused because the caller sees no such queue is a 404 marked no_queue; one refused for another reason is not;
  2 claim_one: no queue -> nothing claimed, no error raised, said once over many claims;
  3 the queue made later: the next claim takes its item, and that is said once.
  python3 core/tests/api/runs/test_no_queue.py"""

import contextlib
import io
import os
import sys
import threading
import types
import uuid

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

import psycopg

from core.api.request import errors
from core.api.runs import claim
from core.api.runs import state
from core.api.runs import worker
from core.tests.api import listen_standin
from core.tests.api.stand_in import stand_in

OK, BAD = [0], []
def check(name, ok, got=None):
    if ok: OK[0] += 1; print("ok   " + name)
    else: BAD.append(name); print("WRONG %s  · %r" % (name, got))


OP, Q = str(uuid.uuid4()), str(uuid.uuid4())
SEES = {"queue": False}


def refuse_claim(caller, fn, rid, dry, a): raise psycopg.errors.InsufficientPrivilege("no such queue")


class Tx:
    def __init__(s, who): pass
    def __enter__(s): return s
    def __exit__(s, *a): return False
    def execute(s, sql, args=()): return types.SimpleNamespace(fetchone=lambda: (None,))


# 1 · claim.claim marks a refusal of the queue itself
stand_in(types.SimpleNamespace(once=refuse_claim, tx=lambda who: Tx(who), may_see=lambda caller, n: SEES["queue"]))
try: claim.claim(OP, {"queue": Q, "seconds": 60}); got = None
except errors.Fail as f: got = (f.status, getattr(f, "no_queue", None))
check("1 a claim on a queue the caller sees nowhere: 404, marked no queue", got == (404, True), got)
SEES["queue"] = True
try: claim.claim(OP, {"queue": Q, "seconds": 60}); got = None
except errors.Fail as f: got = (f.status, getattr(f, "no_queue", None))
check("1 a claim refused on a queue the caller sees: 403, not marked", got == (403, False), got)


# 2, 3 · the worker
class Flow:
    def __init__(f): f.there, f.items = False, []
    def claim(f, who, a, dry=False):
        if not f.there:
            e = errors.Fail(404, "not found", reason="not_found"); e.no_queue = True; raise e   # as claim.claim marks it
        return f.items.pop(0) if f.items else None
    def done(f, who, a): pass
    def release(f, who, a): return {"item": a["item"], "released": True}


fl = Flow()
stand_in(types.SimpleNamespace(seedkeys=types.SimpleNamespace(key_id=lambda op, k: str(uuid.uuid5(uuid.NAMESPACE_URL, op + k))),
                               listen=listen_standin.standin(), AGENT=threading.local(), connections=None, pool=None, flow=fl))
w = worker.Worker(OP, tick=0.02); w.queue = Q; w.wid = "wid"
out = io.StringIO(); errors0 = state.C.get("errors", 0)
with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
    try: got = [w.claim_one() for _ in range(5)]
    except Exception as e: got = e
said = out.getvalue()
check("2 no queue: nothing claimed, nothing raised", got == [None] * 5, got)
check("2 ...said once, with no traceback", said.count("no work queue") == 1 and "Traceback" not in said, said)
check("2 ...and each such claim counted in errors, since a queue the worker lost sight of answers the same", state.C.get("errors", 0) - errors0 == 5,
      state.C.get("errors", 0) - errors0)

fl.there = True; fl.items = [{"item": "i1", "lease": "L1", "body": {"trigger": {"every": "1h"}, "input": {}}}]
out = io.StringIO()
with contextlib.redirect_stdout(out):
    r1 = w.claim_one(); r2 = w.claim_one()
said = out.getvalue()
check("3 the queue made later: its item is claimed", isinstance(r1, tuple) and r1[0]["item"] == "i1" and r2 is None, (r1, r2))
check("3 ...and that is said once", said.count("the work queue is there") == 1, said)
print("no queue: %d ok, %d wrong" % (OK[0], len(BAD))); sys.exit(1 if BAD else 0)
