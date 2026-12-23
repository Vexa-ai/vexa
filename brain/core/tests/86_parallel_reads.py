"""core/tests/86_parallel_reads.py: a read tool's steps run at once (core/api/toolsession.run_reads), each on its own pooled
connection through the API's own transaction (server.tx), and each carries the request's state. Under a task token (a bound) every
step's transaction sees core.bounded (a live bound), and the caller; answers keep the steps' order; a pool smaller than the
thread cap still answers every step (a thread waits for its slot inside the request's bound); the first failing step is raised."""
import datetime, os, sys, time
from lib import *
sys.path.insert(0, os.path.join(REPO, "core", "api"))
from psycopg_pool import ConnectionPool
import server as S, toolsession, worker

su, app = fresh_db("core_parallel_reads"); w = World("core_parallel_reads", su, app); C = Checks()
ANA = w.person(9801, "ana")
toolsession.server = S
S.pool = ConnectionPool(dsn("core_parallel_reads", "core_app", APP_PW), min_size=1, max_size=2, open=True)


def seen(me, inputs):
    """one step: what its transaction sees of the request (core.bounded among it)"""
    time.sleep(float(inputs.get("wait", 0)))
    if inputs.get("fail"): raise S.Fail(int(inputs["fail"]), "step %s" % inputs["n"])
    with S.tx(me) as c:
        r = c.execute("SELECT current_setting('core.caller', true), current_setting('core.bounded', true), now() < nullif(current_setting('core.bounded', true), '')::timestamptz, "
                      "current_setting('core.cause', true), pg_backend_pid()").fetchone()
    return {"n": inputs["n"], "caller": r[0], "bounded": r[1], "until": r[2], "cause": r[3], "pid": r[4]}


READS = {"find": seen}
BOUND = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=1)).isoformat()
S.AGENT.t0 = time.monotonic(); S.AGENT.bound = BOUND; S.AGENT.session = None; S.AGENT.db = [0.0, 0]
worker.LOCAL.cause = None
two = toolsession.run_reads(ANA, [{"op": "find", "n": 1, "wait": 0.2}, {"op": "find", "n": 2}], False, READS)
C.add("a 2-step read tool under a task bound: both steps' transactions see core.bounded, as the caller",
      [(a["n"], a["caller"], a["bounded"], a["until"]) for a in two] == [(1, ANA, BOUND, True), (2, ANA, BOUND, True)], two)
C.add("the request's database time counts both transactions", S.AGENT.db[1] == 2, S.AGENT.db)
worker.LOCAL.cause = '{"job": "%s"}' % ANA
caused = toolsession.run_reads(ANA, [{"op": "find", "n": 1}, {"op": "find", "n": 2}], False, READS)
C.add("a worker's cause reaches every step's transaction", all(a["cause"] == worker.LOCAL.cause for a in caused), caused)
worker.LOCAL.cause = None
S.AGENT.bound = None
free = toolsession.run_reads(ANA, [{"op": "find", "n": 1}, {"op": "find", "n": 2}], False, READS)
C.add("not bounded: no step sees a bound", all(a["bounded"] in (None, "") and a["until"] is None for a in free), free)
S.AGENT.bound = BOUND
six = toolsession.run_reads(ANA, [{"op": "find", "n": n, "wait": 0.02 * (6 - n)} for n in range(6)], False, READS)
C.add("six steps over a pool of two: every step answers, in the steps' order, each bounded",
      [a["n"] for a in six] == list(range(6)) and all(a["bounded"] == BOUND for a in six), six)
C.add("the steps used the pool's connections (at most its size)", len({a["pid"] for a in six}) <= 2, {a["pid"] for a in six})
try:
    toolsession.run_reads(ANA, [{"op": "find", "n": 1}, {"op": "find", "n": 2, "fail": 404, "wait": 0.1}, {"op": "find", "n": 3, "fail": 403}], False, READS)
    got = None
except S.Fail as e:
    got = (e.status, str(e))
C.add("the first failing step in the steps' order is raised", got is not None and got[0] == 404, got)
C.add("the request thread keeps its bound after the steps", S.AGENT.bound == BOUND)
S.pool.close()
finish("86_parallel_reads", C, "a read tool's steps at once: each bounded as the request, answers in order, first failure raised")
