"""Worker-seen: /readyz "worker", from worker.seen(), with no database read. Run for real in
the worker (Worker.loop, phase, seen) with the window, the schedules pass and the queue replaced by stand-ins:
  1 on, ticks, the last finished tick's ms per phase (triggers, schedules; queue-first: the queue is no tick phase) and its time;
  2 a phase that hangs shows in tick_now (its name and how long), so a stalled tick is seen while it stalls; queue-first: a runner
    that hangs on an item shows as busy, and the tick goes on;
  3 claims and runs since start, and the time of the last of each;
  4 oldest_unprocessed_event_age_s is the age of the window's lower edge (None before the first window); behind is s.more.
  python3 core/tests/api/runs/test_seen.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.language import clock
from core.api.runs import state
from core.api.runs import figures
from core.api.runs import worker
from core.tests.api.stand_in import stand_in
import datetime, os, sys, threading, time, types, uuid

from core.tests.api import listen_standin

OK, BAD = [0], []
def check(name, c, got=None):
    if c: OK[0] += 1; print("ok   " + name, flush=True)
    else: BAD.append(name); print("FAIL %s  · %r" % (name, got), flush=True)


OP = str(uuid.UUID(int=1))
LISTEN = listen_standin.standin()
stand_in(types.SimpleNamespace(seedkeys=types.SimpleNamespace(key_id=lambda op, k: str(uuid.uuid5(uuid.NAMESPACE_URL, op + k))),
                            listen=LISTEN, AGENT=threading.local(), connections=None))
w = worker.Worker(OP, tick=0.02); state.INST[:] = [w]
s0 = figures.seen()
check("4 before the first window: no age; the keys are there", s0["oldest_unprocessed_event_age_s"] is None and s0["tick_now"] is None
      and {"on", "standby", "ticks", "claims", "runs", "behind", "last_tick_ms", "last_claim_at", "last_run_at"} <= set(s0), s0)
HANG = threading.Event(); HANG.set(); SHANG = threading.Event(); SHANG.set(); Q = [0]
def window():
    with w.lk: w.more = False
    w.win = {"lo": "1", "t": (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=90)).isoformat(), "hi": None}
    return False
def claim_one():                                                  # a runner: one item a kick, as the queue hands it out
    with state.CL:
        if Q[0] <= 0: return None
        Q[0] -= 1; state.C["claims"] += 1; state.SEEN["claim_at"] = clock.now_text()
    return {"item": "i", "lease": "l"}, None
def run_one(c):
    time.sleep(0.005)
    HANG.wait()
    with state.CL: state.C["runs"] += 1; state.SEEN["run_at"] = clock.now_text()
def schedules():
    time.sleep(0.005); SHANG.wait()
w.window = window; w.claim_one = claim_one; w.run_one = run_one; w.schedules = schedules
w.on = lambda: True; w.clock = lambda: None; w.lifetime = lambda ch: None
state.CLAIM_S = 0.0
threading.Thread(target=w.loop, daemon=True).start()
time.sleep(0.1); Q[0] = 5; time.sleep(0.2)
s1 = figures.seen()
check("1 on, ticks, the last tick's ms by phase and its time", s1["on"] and not s1["standby"] and s1["ticks"] >= 3 and s1["last_tick_at"]
      and {"triggers", "clock", "lifetime"} <= set(s1["last_tick_ms"]) and "work" not in s1["last_tick_ms"] and s1["schedules"]["last_ms"] >= 5
      and s1["last_tick_total_ms"] is not None, s1)
check("3 claims and runs counted, with the time of the last", s1["claims"] >= 3 and s1["runs"] >= 3 and s1["last_claim_at"] and s1["last_run_at"], s1)
check("4 oldest_unprocessed_event_age_s: the window's lower edge, ~90 s old; behind is s.more (caught up)",
      s1["oldest_unprocessed_event_age_s"] is not None and 89 <= s1["oldest_unprocessed_event_age_s"] <= 95 and s1["behind"] is False, s1)
SHANG.clear(); time.sleep(0.3)
s2 = figures.seen()
check("2 a hung schedules pass shows as running, and the tick goes on", s2["schedules"]["running"] and s2["ticks"] > s1["ticks"], (s2["schedules"], s2["ticks"]))
SHANG.set(); time.sleep(0.1)
HANG.clear(); t0 = figures.seen()["ticks"]; Q[0] = 3; w.kick(3); time.sleep(0.3)
s3 = figures.seen()
check("2 runners hung on items show as busy (n, busy, idle) and the tick goes on", s3["runners"]["n"] == state.RUNNERS and s3["runners"]["busy"] >= 1
      and s3["runners"]["busy"] + s3["runners"]["idle"] == state.RUNNERS and s3["ticks"] > t0, (s3["runners"], s3["ticks"], t0))
HANG.set(); time.sleep(0.2)
check("2 the items done: every runner idle again", figures.seen()["runners"]["busy"] == 0, figures.seen()["runners"])
w.stop = True
print("worker seen: %d ok, %d wrong" % (OK[0], len(BAD))); sys.exit(1 if BAD else 0)
