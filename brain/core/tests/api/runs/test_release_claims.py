"""Release-claims: a stopping worker gives back the items it claimed and has not started, so a
roll strands none for the lease's hour (core_release, step 75). Run for real in the worker (Worker.claim_one, run_held, give_back,
stopping, stop). The flow is a stand-in that records claims, dones and releases. Checks:
  1 stopping(): every item handed to a runner and not started is given back once, its lease named; none is left handed (waiting 0);
    a runner then takes no handed item and claims nothing more;
  2 the item a runner has begun is not given back: it runs to its done;
  3 run_held seeing stop gives back what is still handed behind its target;
  4 a release refused (false) or raising is left to its lease and counted as not given back; the rest go on; C["released"] counts;
  5 stop() (the SIGTERM handler's call) reaches every worker of the process;
  6 a deadline: past it, no more releases are tried;
  7 term-exit: a real process sent SIGTERM (worker.leave, the handler the server installs) gives back, lets the begun item finish and ends
    by itself with code 0 (not by the signal: PID 1 in the pod ignores it); a run longer than LEAVE_S does not hold the process.
"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.runs import state
from core.api.runs import worker
from core.api.runs import claim
from core.tests.api.stand_in import stand_in
import os, signal, subprocess, sys, threading, time, types, uuid
from core.tests.api import listen_standin
OK, BAD = [0], []
def check(name, ok, got=None):
    if ok: OK[0] += 1
    else: BAD.append(name); print("WRONG", name, got)
OP = str(uuid.uuid4())

class Flow:
    def __init__(f, items, refuse=(), boom=()):
        f.items = list(items); f.claims = []; f.dones = []; f.rel = []; f.refuse = set(refuse); f.boom = set(boom); f.lk = threading.Lock()
    def claim(f, who, a, dry=False):
        with f.lk:
            if not f.items: return None
            i, tgt = f.items.pop(0); c = {"item": i, "lease": "L-" + i, "body": {"trigger": "fact/1", "input": {"node": tgt}}}
            f.claims.append(i); return c
    def done(f, who, a): f.dones.append(a["item"])
    def release(f, who, a):
        f.rel.append((a["item"], a["lease"]))
        if a["item"] in f.boom: raise RuntimeError("pool timeout")
        return {"item": a["item"], "released": a["item"] not in f.refuse}

def mk(flow):
    stand_in(types.SimpleNamespace(seedkeys=types.SimpleNamespace(key_id=lambda op, k: str(uuid.uuid5(uuid.NAMESPACE_URL, op + k))),
                                listen=listen_standin.standin(), AGENT=threading.local(), connections=None, pool=None, flow=flow,
                                Fail=Exception))
    w = worker.Worker(OP, tick=0.02); w.queue = "q"; w.wid = "wid"; return w

# 1, 2: one runner holds node A and is running a1; a2, a3 handed behind it; b1 handed? no: b1 is its own target (a runner would take it)
fl = Flow([("a1", "A"), ("a2", "A"), ("a3", "A"), ("b1", "B")]); w = mk(fl)
r1 = w.claim_one(); r2 = w.claim_one(); r3 = w.claim_one()
check("setup: a1 is held, a2 and a3 are handed behind it", r1[0]["item"] == "a1" and r2 is state.HANDED and r3 is state.HANDED and w.waiting == 2, (r1, r2, r3, w.waiting))
gate, started = threading.Event(), threading.Event()
def run_one(c):
    if c["item"] == "a1": started.set(); gate.wait(5)
    fl.done("wid", {"item": c["item"]})
w.run_one = run_one
t = threading.Thread(target=w.run_held, args=(r1[0], "A"), daemon=True); t.start(); started.wait(5)
c0 = state.C["released"]; n = w.stopping(2.0)
check("1 stopping gives back every handed, unstarted item once, its own lease", sorted(fl.rel) == [("a2", "L-a2"), ("a3", "L-a3")] and n == 2, (fl.rel, n))
check("1 nothing left handed: waiting 0, every deque empty", w.waiting == 0 and all(not q for q in w.holding.values()), (w.waiting, w.holding))
check("4 C[released] counts them", state.C["released"] - c0 == 2, state.C["released"] - c0)
check("1 after stopping, the runners claim nothing (may_claim false)", w.may_claim() is False)
gate.set(); t.join(5)
check("2 the begun item runs to its done; the given-back ones never run here", fl.dones == ["a1"], fl.dones)
check("1 no item given back twice (run_held's own stop path found nothing left)", len(fl.rel) == 2, fl.rel)

# 3: stop set by another path while a runner holds handed items: run_held gives them back itself
fl = Flow([("x1", "X"), ("x2", "X"), ("x3", "X")]); w = mk(fl)
r = w.claim_one(); w.claim_one(); w.claim_one()
def run_one3(c): fl.done("wid", {"item": c["item"]}); w.stop = True
w.run_one = run_one3; w.run_held(r[0], "X")
check("3 run_held seeing stop gives back what is still handed behind its target", sorted(i for i, _ in fl.rel) == ["x2", "x3"] and fl.dones == ["x1"], (fl.rel, fl.dones))

# 4: one refused, one raising: the others still go back; only the true ones count
fl = Flow([("p1", "P"), ("p2", "P"), ("p3", "P"), ("p4", "P")], refuse={"p2"}, boom={"p3"}); w = mk(fl)
r = w.claim_one(); [w.claim_one() for _ in range(3)]
c0 = state.C["released"]; n = w.stopping(2.0)
check("4 refused and raising releases are left to their lease; the rest go on", [i for i, _ in fl.rel] == ["p2", "p3", "p4"] and n == 1 and state.C["released"] - c0 == 1, (fl.rel, n))

# 5: stop() reaches every worker of the process
fa, fb = Flow([("m1", "M"), ("m2", "M")]), Flow([("n1", "N"), ("n2", "N")]); wa, wb = mk(fa), mk(fb)
claim.claim, claim.release = fa.claim, fa.release; wa.claim_one(); wa.claim_one(); claim.claim, claim.release = fb.claim, fb.release; wb.claim_one(); wb.claim_one()
claim.release = (lambda who, a: (fa if a["item"].startswith("m") else fb).release(who, a))
state.INST[:] = [wa, wb]; worker.stop(2.0)
check("5 stop() gives back the handed items of every worker", fa.rel == [("m2", "L-m2")] and fb.rel == [("n2", "L-n2")] and wa.stop and wb.stop, (fa.rel, fb.rel))

# 6: a deadline already past: nothing more is tried
fl = Flow([("d1", "D"), ("d2", "D"), ("d3", "D")]); w = mk(fl)
w.claim_one(); w.claim_one(); w.claim_one()
n = w.stopping(-1.0)
check("6 past the deadline no release is tried; the items are left to their lease", fl.rel == [] and n == 0 and w.waiting == 0, (fl.rel, n))

# 7: the process itself. The child holds one begun item (RUN busy, as runner() counts it) and one handed behind it; its main thread only waits
CHILD = """
import os, signal, sys, threading, time, types
sys.path.insert(0, sys.argv[1])
from core.api.request import time_bound
from core.api.runs import state, worker
from core.tests.api import listen_standin
from core.tests.api.stand_in import stand_in
run_s, state.LEAVE_S = float(sys.argv[2]), float(sys.argv[3])
items = [("a1", "A"), ("a2", "A")]
def claim(who, a, dry=False):
    i, t = items.pop(0); return {"item": i, "lease": "L-" + i, "body": {"trigger": "fact/1", "input": {"node": t}}}
def release(who, a): print("RELEASED", a["item"], a["lease"], flush=True); return {"released": True}
stand_in(types.SimpleNamespace(seedkeys=types.SimpleNamespace(key_id=lambda op, k: k), listen=listen_standin.standin(), AGENT=threading.local(),
                            connections=None, pool=None, flow=types.SimpleNamespace(claim=claim, release=release), Fail=Exception))
w = worker.Worker("00000000-0000-0000-0000-000000000001", tick=0.02); w.queue = "q"; w.wid = "wid"; state.INST[:] = [w]
r = w.claim_one(); w.claim_one()
def run_one(c): print("BEGUN", flush=True); time.sleep(run_s); print("DONE", c["item"], flush=True)
w.run_one = run_one
def runner():
    with state.CL: state.RUN["busy"] += 1
    try: w.run_held(*r)
    finally:
        with state.CL: state.RUN["busy"] -= 1
LEAVING = time_bound.LEAVING
if len(sys.argv) > 4: worker.stop = lambda s: time.sleep(60)      # a release that never comes back
def term(signum, frame): time_bound.LEAVING[0] = True
threading.Thread(target=worker.leave, daemon=True).start(); signal.signal(signal.SIGTERM, term)
threading.Thread(target=runner, daemon=True).start()
while True: time.sleep(0.1)
"""
HERE = os.path.join(BRAIN, "core", "tests", "states"); API = os.path.join(HERE, "..", "..", "api")
def term(run_s, leave_s, *more):
    p = subprocess.Popen([sys.executable, "-c", CHILD, BRAIN, str(run_s), str(leave_s), *more], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    head = ""
    while "BEGUN" not in head:
        l = p.stdout.readline()
        if not l: break
        head += l
    t0 = time.monotonic(); p.send_signal(signal.SIGTERM)
    try: rest, _ = p.communicate(timeout=10)
    except subprocess.TimeoutExpired: p.kill(); rest, _ = p.communicate()
    return p.returncode, head + rest, time.monotonic() - t0
rc, out, dt = term(0.7, 8)
check("7 SIGTERM: the process ends by itself, code 0", rc == 0, (rc, out))
check("7 the unstarted item is given back before the begun one ends, and the begun one runs to its done",
      out.count("RELEASED a2 L-a2") == 1 and "DONE a1" in out and out.index("RELEASED a2") < out.index("DONE a1") and 0.4 < dt < 5, (dt, out))
rc, out, dt = term(30, 1)
check("7 a run longer than LEAVE_S does not hold the process", rc == 0 and "DONE" not in out and 0.9 < dt < 5, (rc, dt, out))
rc, out, dt = term(0.1, 1, "stuck")
check("7 a give-back that never returns does not hold the process past LEAVE_S", rc == 0 and 0.9 < dt < 3, (rc, dt, out))
src = open(os.path.join(BRAIN, "core", "api", "server", "app.py")).read()
check("7 the handler only sets LEAVING, worker.leave runs on a thread, and nothing is re-raised", src.count("signal.signal(") == 1
      and "def term(signum, frame): time_bound.LEAVING[0] = True\n" in src and src.count("target=worker.leave") == 1 and "os.kill(" not in src)
check("7 LEAVE_S fits the pod's grace", state.LEAVE_S < 15, state.LEAVE_S)
print("release claims: %d ok, %d wrong" % (OK[0], len(BAD))); sys.exit(1 if BAD else 0)
