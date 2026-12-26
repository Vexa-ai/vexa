"""Sight-bound (the stage worker stall): connections.sight_net runs on the worker's tick, so one
pass is bounded. Run for real in the connections (sight_net) with the operator, the targets, the net's statement and the core's write
replaced by stand-ins:
  1 1000 stale rows, each write slow (a lock wait): the pass returns within its budget, not after 1000 writes, and is due again at once;
  2 fast writes: at most SIGHT_BATCH rows a pass, the rest left for the next pass;
  3 a row that failed is skipped by the next passes (never retried first) until SIGHT_S has gone by, then tried again;
  4 the pass is counted in connections.SIGHT_SEEN and shown in worker.seen()["sight"]; dry writes nothing;
  6 a read refused for now (the declarations, the operator, the net's statement) drops nothing and leaves the pass due at once, so an
    ended Grant's sight goes at the next pass and not SIGHT_S later.
  python3 core/tests/api/runs/test_sight_bound.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.connections import calls
from core.api.connections import grants
from core.api.runs import figures
from core.tests.api.stand_in import stand_in
import contextlib, os, sys, threading, time, uuid


OK, BAD = [0], []
def check(name, c, got=None):
    if c: OK[0] += 1; print("ok   " + name, flush=True)
    else: BAD.append(name); print("FAIL %s  · %r" % (name, got), flush=True)


OP, TGT = str(uuid.UUID(int=1)), str(uuid.UUID(int=2))
ROWS = [(TGT, str(uuid.UUID(int=1000 + i)), str(uuid.UUID(int=5000 + i))) for i in range(1000)]   # (record, group, grant)
DB = {"rows": list(ROWS), "writes": [], "slow": 0.0, "fail": set(), "find": 0.0}


class Cur:
    def execute(s, sql, p=()):
        assert sql == grants.NET_SQL; time.sleep(DB["find"]); s.r = list(DB["rows"]); return s
    def fetchall(s): return s.r


class FakeServer:
    @staticmethod
    @contextlib.contextmanager
    def tx(caller): yield Cur()
    @staticmethod
    def as_root(): return contextlib.nullcontext()
    @staticmethod
    def write(caller, ops):
        time.sleep(DB["slow"])                                    # a write waiting on a lock (KIND_LOCK_MS is 3 s where deployed)
        g = ops[0]["src"]
        if g in DB["fail"]: raise RuntimeError("lock_wait")
        DB["writes"].append(g); DB["rows"] = [r for r in DB["rows"] if r[1] != g]
        return [{"ok": True}]


REAL_TARGETS = grants.sight_targets
stand_in(FakeServer); calls._operator = lambda: OP; grants.sight_targets = lambda: [TGT]
def due(): grants.NEXT_SIGHT[0] = 0.0

# 1 · 1000 stale rows, slow writes: bounded by the budget
DB["slow"] = 0.1; due()
t0 = time.monotonic(); r = grants.sight_net(); took = time.monotonic() - t0
check("1 1000 stale rows, 0.1 s a write: the pass returns within the budget (+ one write), not after 1000 writes",
      took <= grants.SIGHT_BUDGET_S + 0.3 and 1 <= r["dropped"] <= grants.SIGHT_BATCH and r["left"] == 1000 - r["dropped"], (took, r))
check("1 rows left: the next pass is due at once (the worker's next connections pass), not SIGHT_S later",
      grants.NEXT_SIGHT[0] == 0.0 and grants.sight_net() is not None, grants.NEXT_SIGHT[0])

# 2 · fast writes: at most SIGHT_BATCH a pass
DB.update(rows=list(ROWS), writes=[], slow=0.0); due()
r = grants.sight_net()
check("2 fast writes: SIGHT_BATCH rows a pass, the rest left", r["dropped"] == grants.SIGHT_BATCH == len(DB["writes"]) and r["left"] == 1000 - grants.SIGHT_BATCH, r)

# 3 · a failed row is skipped by later passes until SIGHT_S has gone by
DB.update(rows=list(ROWS[:30]), writes=[]); grants.SIGHT_FAILED.clear(); DB["fail"] = {ROWS[0][1], ROWS[1][1]}; due()
r1 = grants.sight_net(); due()
r2 = grants.sight_net()
check("3 the first pass: two rows fail, marked skipped", r1["failed"] == 2 and r1["dropped"] == grants.SIGHT_BATCH - 2
      and {(ROWS[0][1], TGT), (ROWS[1][1], TGT)} == set(grants.SIGHT_FAILED), (r1, grants.SIGHT_FAILED))
check("3 the next pass skips them (not retried first): the rest are removed", r2["failed"] == 0 and r2["dropped"] == 10 and r2["left"] == 0
      and grants.SIGHT_SEEN["skipped"] == 2 and {r[1] for r in DB["rows"]} == DB["fail"], (r2, grants.SIGHT_SEEN))
DB["fail"] = set()
for k in grants.SIGHT_FAILED: grants.SIGHT_FAILED[k] = time.monotonic() - 1    # SIGHT_S has gone by
due(); r3 = grants.sight_net()
check("3 after SIGHT_S they are tried again", r3["dropped"] == 2 and not DB["rows"] and not grants.SIGHT_FAILED, (r3, grants.SIGHT_FAILED))
check("3 nothing left: the next pass waits SIGHT_S", grants.NEXT_SIGHT[0] > time.monotonic() + grants.SIGHT_S - 5 and grants.sight_net() is None)

# 4 · counted for /readyz; dry writes nothing
DB.update(rows=list(ROWS[:5]), writes=[]); due()
d = grants.sight_net(dry=True)
check("4 dry: names every row, writes nothing", d["dropped"] == 5 and len(d["links"]) == 5 and not DB["writes"], d)
due(); grants.sight_net()
FakeServer.AGENT = threading.local(); stand_in(FakeServer)
calls.CFG = {"on": 1}   # with no broker configured there is no pass to show
s = figures.seen()["sight"]
check("4 the pass in worker.seen()['sight']: found, dropped, failed, skipped, left, ms", s and s["found"] == 5 and s["dropped"] == 5
      and s["left"] == 0 and s["failed"] == 0 and isinstance(s["ms"], int) and s["at"], s)
# 5 · a slow find (over the budget) still drops rows every pass
DB.update(rows=list(ROWS[:3]), writes=[], slow=0.0, find=grants.SIGHT_BUDGET_S + 0.05); due()
r5 = grants.sight_net(); due(); r6 = grants.sight_net()
check("5 slow find: rows still dropped", r5["dropped"] >= 1 and r5["dropped"] + r6["dropped"] >= 2, (r5, r6))
DB["find"] = 0.0

# 6 · a read refused for now: nothing dropped, and the pass is due at the next turn, not SIGHT_S later
from core.api.request.errors import Fail
def busy(*a, **k): raise Fail(503, "busy, retry")
real_exec = Cur.execute
for name, put, back in (("the declarations", lambda: setattr(calls, "declared_now", busy), lambda: None),
                        ("the operator", lambda: setattr(calls, "_operator", busy), lambda: setattr(calls, "_operator", lambda: OP)),
                        ("the net's statement", lambda: setattr(Cur, "execute", busy), lambda: setattr(Cur, "execute", real_exec))):
    DB.update(rows=list(ROWS[:3]), writes=[]); due()
    real_decl = calls.declared_now
    grants.sight_targets = REAL_TARGETS if name == "the declarations" else (lambda: [TGT])
    put()
    try: grants.sight_net(); got = None
    except Fail as f: got = f.status
    calls.declared_now = real_decl; back(); grants.sight_targets = lambda: [TGT]
    after = grants.sight_net()
    check("6 %s refused for now: 503 out, nothing dropped, and the very next pass drops the ended Grant's sight" % name,
          got == 503 and after is not None and after["dropped"] == 3 and not DB["rows"], (got, after, grants.NEXT_SIGHT[0]))
print("sight bound: %d ok, %d wrong" % (OK[0], len(BAD))); sys.exit(1 if BAD else 0)
