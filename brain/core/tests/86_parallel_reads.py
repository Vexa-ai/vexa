"""core/tests/86_parallel_reads.py: a read tool's steps run at once (core/api/toolsession.run_reads), each on its own pooled
connection through the API's own transaction (server.tx), and each carries the request's state. Under a task token (a bound) every
step's transaction sees core.bounded (a live bound), and the caller; answers keep the steps' order; a pool smaller than the
thread cap still answers every step (a thread waits for its slot inside the request's bound); the first failing step is raised."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.request import context
from core.api.request import errors
from core.api.request import postgres
from core.api.request import transaction
from core.api.tools import reads
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import datetime, os, sys, time
from lib import *
from psycopg_pool import ConnectionPool

su, app = fresh_db("core_parallel_reads"); w = World("core_parallel_reads", su, app); C = Checks()
ANA = w.person(9801, "ana")
postgres.pool = ConnectionPool(dsn("core_parallel_reads", "core_app", APP_PW), min_size=1, max_size=2, open=True)


def seen(me, inputs):
    """one step: what its transaction sees of the request (core.bounded among it)"""
    time.sleep(float(inputs.get("wait", 0)))
    if inputs.get("fail"): raise errors.Fail(int(inputs["fail"]), "step %s" % inputs["n"])
    with transaction.tx(me) as c:
        r = c.execute("SELECT current_setting('core.caller', true), current_setting('core.bounded', true), now() < nullif(current_setting('core.bounded', true), '')::timestamptz, "
                      "current_setting('core.cause', true), pg_backend_pid()").fetchone()
    return {"n": inputs["n"], "caller": r[0], "bounded": r[1] and datetime.datetime.fromisoformat(r[1]).isoformat(), "until": r[2], "cause": r[3], "pid": r[4]}


READS = {"find": seen}
BOUND = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=1)).isoformat()
context.AGENT.t0 = time.monotonic(); context.AGENT.bound = BOUND; context.AGENT.session = None; context.AGENT.db = [0.0, 0]
context.LOCAL.cause = None
two = reads.run_reads(ANA, [{"op": "find", "n": 1, "wait": 0.2}, {"op": "find", "n": 2}], False, READS)
C.add("a 2-step read tool under a task bound: both steps' transactions see core.bounded, as the caller",
      [(a["n"], a["caller"], a["bounded"], a["until"]) for a in two] == [(1, ANA, BOUND, True), (2, ANA, BOUND, True)], two)
C.add("the request's database time counts both transactions", context.AGENT.db[1] == 2, context.AGENT.db)
context.LOCAL.cause = '{"job": "%s"}' % ANA; context.AGENT.bound = None   # a run is an automation's, a bound a task's: never both
caused = reads.run_reads(ANA, [{"op": "find", "n": 1}, {"op": "find", "n": 2}], False, READS)
C.add("a worker's cause reaches every step's transaction", all(a["cause"] == context.LOCAL.cause for a in caused), caused)
context.LOCAL.cause = None
context.AGENT.bound = None
free = reads.run_reads(ANA, [{"op": "find", "n": 1}, {"op": "find", "n": 2}], False, READS)
C.add("not bounded: no step sees a bound", all(a["bounded"] in (None, "") and a["until"] is None for a in free), free)
context.AGENT.bound = BOUND
six = reads.run_reads(ANA, [{"op": "find", "n": n, "wait": 0.02 * (6 - n)} for n in range(6)], False, READS)
C.add("six steps over a pool of two: every step answers, in the steps' order, each bounded",
      [a["n"] for a in six] == list(range(6)) and all(a["bounded"] == BOUND for a in six), six)
C.add("the steps used the pool's connections (at most its size)", len({a["pid"] for a in six}) <= 2, {a["pid"] for a in six})
try:
    reads.run_reads(ANA, [{"op": "find", "n": 1}, {"op": "find", "n": 2, "fail": 404, "wait": 0.1}, {"op": "find", "n": 3, "fail": 403}], False, READS)
    got = None
except errors.Fail as e:
    got = (e.status, str(e))
C.add("the first failing step in the steps' order is raised", got is not None and got[0] == 404, got)
C.add("the request thread keeps its bound after the steps", context.AGENT.bound == BOUND)
postgres.pool.close()
finish("86_parallel_reads", C, "a read tool's steps at once: each bounded as the request, answers in order, first failure raised")
