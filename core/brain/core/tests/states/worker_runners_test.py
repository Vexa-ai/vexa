"""worker_runners_test.py · queue-first (15 Dec 2026, stage: the queue ~1h50m behind while the tick gave work() 5 s of ~29 s). The
queue runs on RUNNERS threads off the tick. Run for real in worker.py (Worker.runner, kick, claim_one, release, run_held, events_open,
seen) against an in-memory queue with leases (the order core_claim keeps: event items before schedule items, then seq):
  1 N runners never run an item twice, and every item is run and done once;
  2 per trigger node the items run one at a time, in the queue's order; items of different nodes run at once (the pool is used);
  3 claims follow the queue's order (claim_lk), event items before schedule items;
  4 idle, a kick costs one claim (not one per runner); the queue empty, every runner idles;
  5 standby (another process holds the lock) or off: no runner claims;
  6 events_open (the schedules' gate) is the queue's head only: items claimed and running never hold the schedules; the runners
    saturated, the head is read with a dry claim (nothing leased), at most every PEEK_S; /readyz worker.runners and worker.queue;
  7 the run's per-thread state: LOCAL is a threading.local; the fact source, the rulebook's fact kinds (read_now) and the guarded
    revision are kept on it: two runners' rulebooks never swap their kinds;
  8 one node's backlog (the Meetings Connection): its items are handed to the runner holding it and the other runners claim on,
    never waiting: at most HELD_MAX claimed items wait, the other runners go idle, order kept, each run once.
  python3 core/tests/states/worker_runners_test.py"""
import os, random, sys, threading, time, types, uuid
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "api")); sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import worker as W

OK, BAD = [0], []
def check(name, c, got=None):
    if c: OK[0] += 1; print("ok   " + name, flush=True)
    else: BAD.append(name); print("FAIL %s  · %r" % (name, got), flush=True)


class Fail(Exception):
    def __init__(s, status, msg="", **k): super().__init__(msg); s.status = status


class Queue:
    """open items in core_claim's order (sched, seq); a claim leases the first item with no live lease; done ends it"""
    def __init__(s): s.lk = threading.Lock(); s.items = []; s.lease = {}; s.done = {}; s.claims = []; s.dry = 0; s.seq = 0
    def add(s, node, sched=False):
        with s.lk:
            s.seq += 1; iid = "i%04d" % s.seq
            body = {"kind": "Work", "trigger": ("every/60/1" if sched else "fact/%d" % s.seq), "input": {"node": node} if node else {}}
            s.items.append((sched, s.seq, iid, body)); return iid
    def claim(s, caller, a, dry=False):
        with s.lk:
            for sched, seq, iid, body in sorted(s.items):
                if iid in s.done or s.lease.get(iid, 0) > time.monotonic(): continue
                if dry: s.dry += 1; return {"item": iid, "lease": "dry", "body": body, "dry_run": True}
                s.lease[iid] = time.monotonic() + a["seconds"]; s.claims.append(iid)
                return {"item": iid, "lease": "L" + iid, "body": body}
            return None
    def finish(s, caller, a):
        with s.lk:
            assert a["lease"] == "L" + a["item"] and a["item"] not in s.done, a
            s.done[a["item"]] = True


QU = Queue()
W.S = types.SimpleNamespace(seedkeys=types.SimpleNamespace(key_id=lambda op, k: str(uuid.uuid5(uuid.NAMESPACE_URL, op + k))), Fail=Fail,
                            AGENT=threading.local(), connections=None, flow=types.SimpleNamespace(claim=QU.claim, done=QU.finish))
W.read = lambda caller, nid, *a: {"id": nid, "at": "2026-12-15T12:00:00+00:00"}
OP = str(uuid.UUID(int=1))
w = W.Worker(OP, tick=0.02); W.INST[:] = [w]; w.wid = str(uuid.UUID(int=8)); w.active = True

LOG, RUNNING, LK = [], {}, threading.Lock()
PEAK = [0]
def run_one(c):                                                   # the item's run: recorded, with a random length
    item = c["item"]; node = (c["body"].get("input") or {}).get("node")
    with LK:
        RUNNING[item] = node; PEAK[0] = max(PEAK[0], len(RUNNING))
        clash = node is not None and list(RUNNING.values()).count(node) > 1
        LOG.append(("start", item, node, clash, threading.current_thread().name))
    time.sleep(random.uniform(0.001, 0.02))
    with LK: RUNNING.pop(item); LOG.append(("end", item, node, False, None))
    W.S.flow.done(w.wid, {"item": item, "lease": c["lease"], "result": {"ok": True}})
w.run_one = run_one

# ---- 1, 2, 3: a mixed backlog over 8 runners --------------------------------------------------------------------------------------
random.seed(7)
NODES = ["n%d" % k for k in range(6)]
want = {}
for k in range(300):
    node = random.choice(NODES + [None])
    iid = QU.add(node, sched=(k % 10 == 0 and node is None))
    want.setdefault(node, []).append(iid)
w.start_runners(); w.kick()
t0 = time.monotonic()
while len(QU.done) < 300 and time.monotonic() - t0 < 30: time.sleep(0.02)
starts = [x for x in LOG if x[0] == "start"]
ran = [x[1] for x in starts]
check("1 every item run once and done once (8 runners, 300 items)", len(QU.done) == 300 and sorted(ran) == sorted(set(ran)) and len(ran) == 300,
      (len(QU.done), len(ran), len(set(ran))))
check("1 every item claimed once (leases: no claim of an item another runner holds)", len(QU.claims) == 300 and len(set(QU.claims)) == 300, len(QU.claims))
check("2 per trigger node never two at once", not any(x[3] for x in starts), [x for x in starts if x[3]][:3])
order_ok = all([x[1] for x in starts if x[2] == n] == want[n] for n in NODES)
check("2 per trigger node in the queue's order", order_ok, {n: ([x[1] for x in starts if x[2] == n][:5], want[n][:5]) for n in NODES})
check("2 items of different nodes ran at once (the pool is used)", PEAK[0] >= 3 and len({x[4] for x in starts}) >= 3, (PEAK[0], len({x[4] for x in starts})))
exp = [iid for _, _, iid, _ in sorted(QU.items)]
check("3 claims in the queue's order: event items first, then schedule items, each by seq", QU.claims == exp, (QU.claims[:8], exp[:8]))
time.sleep(0.1)
check("4 the queue empty: every runner idle, no target held, no open event item", W.seen()["runners"] == {"n": W.RUNNERS, "busy": 0, "idle": W.RUNNERS}
      and not w.holding and not w.open_ev, (W.seen()["runners"], w.holding, w.open_ev))

# ---- 4: idle, a kick costs one claim ------------------------------------------------------------------------------------------
n0 = W.C["claims"]; c0 = len(QU.claims); calls = [0]
real = QU.claim
def counted(caller, a, dry=False): calls[0] += 1; return real(caller, a, dry)
W.S.flow.claim = counted
w.kick(); time.sleep(0.2)
check("4 idle: one kick, one claim (not one per runner)", calls[0] == 1, calls[0])

# ---- 5: standby or off: no claim ------------------------------------------------------------------------------------------------
w.L = types.SimpleNamespace(up=True, leader=False)
calls[0] = 0; QU.add("n1"); w.kick(4); time.sleep(0.2)
check("5 the lock lost (standby): no runner claims, the item waits", calls[0] == 0 and len(QU.done) == 300, (calls[0], len(QU.done)))
w.L.leader = True; w.active = False; w.kick(4); time.sleep(0.2)
check("5 off (the tick found it so): no runner claims", calls[0] == 0, calls[0])
w.active = True; w.kick(); t0 = time.monotonic()
while len(QU.done) < 301 and time.monotonic() - t0 < 5: time.sleep(0.02)
check("5 the worker again: the waiting item is run", len(QU.done) == 301, len(QU.done))

# ---- 6: events_open and /readyz -------------------------------------------------------------------------------------------------
GATE = threading.Event()
def slow(c):
    GATE.wait(5); run_one(c)
w.run_one = slow
for k in range(W.RUNNERS + 3): QU.add("m%d" % k)                  # more event items than runners: some wait unclaimed
w.kick(); time.sleep(0.3)
d0 = QU.dry; W.PEEK_S = 0.0; open_ = w.events_open(); q = W.seen()["queue"]; r = W.seen()["runners"]
check("6 every runner busy: the queue's head read with a dry claim, nothing leased", QU.dry == d0 + 1 and len(QU.claims) == 301 + W.RUNNERS, (QU.dry - d0, len(QU.claims)))
check("6 every runner busy and the head an event item: events open; /readyz worker.queue and worker.runners say so", open_ and q["event_items_open"] is True and q["oldest_open_event_age_s"] is not None
      and r["busy"] == W.RUNNERS and r["idle"] == 0, (q, r))
W.PEEK_S = 60.0; d0 = QU.dry; w.events_open(); w.events_open()
check("6 the head read at most every PEEK_S", QU.dry == d0 + 1, QU.dry - d0)
GATE.set(); t0 = time.monotonic()
while len(QU.done) < 301 + W.RUNNERS + 3 and time.monotonic() - t0 < 5: time.sleep(0.02)
time.sleep(0.1); d0 = QU.dry
check("6 the queue empty: no event open, and no dry claim while a runner is free", not w.events_open() and QU.dry == d0 and W.seen()["queue"]["event_items_open"] is False,
      (w.open_ev, QU.dry - d0))

with W.CL: w.open_ev["running"] = time.time() - 50               # an event item claimed and running, a runner free
d0 = QU.dry; o = w.events_open(); q = W.seen()["queue"]
check("6 an event item running (not waiting at the head) never holds the schedules; /readyz still shows it open",
      o is False and QU.dry == d0 and q["event_items_open"] is True and q["oldest_open_event_age_s"] >= 49, (o, q))
with W.CL: w.open_ev.pop("running")

# ---- 7: per-thread run state ---------------------------------------------------------------------------------------------------
check("7 LOCAL is a threading.local", isinstance(W.LOCAL, threading.local))
seen_src = {}
def t(k):
    W.LOCAL.fact_source = "src%d" % k; time.sleep(0.01); seen_src[k] = W.LOCAL.fact_source
th = [threading.Thread(target=t, args=(k,)) for k in range(8)]; [x.start() for x in th]; [x.join() for x in th]
check("7 the trigger fact's source is per runner (LOCAL.fact_source, no longer s._fact_source)", seen_src == {k: "src%d" % k for k in range(8)}
      and "_fact_source" not in open(W.__file__).read(), seen_src)
import states as ST
TYPES = {k: {"name": k, "derived": {"broken": {"terms": {"links": {"in": 5}}, "rules": [{"id": "r", "kinds": [kind]}]}}}
         for k, kind in (("TA", "only_a"), ("TB", "only_b"))}
w.type_of = lambda name: TYPES.get(name, {})
W.S.vouches = lambda by: True
GOT, BAR = {}, threading.Barrier(2)
def nread(me, nid, kinds=None):
    GOT[threading.current_thread().name] = list(kinds or []); return {"id": nid, "links": [], "body": "{}"}
w.nread = nread
def step(name, typ, first):
    st = {"type": typ, "from": "record"}
    t, T, types, watch = w.rulebook(st, {"node": "x"})
    if first: BAR.wait(); BAR.wait()                              # the other runner reads its own rulebook meanwhile
    else: BAR.wait(); BAR.wait()
    w.reach("me", st, {"node": "x"}, t, T, watch)
ta = threading.Thread(target=step, args=("a", "TA", True), name="A"); tb = threading.Thread(target=step, args=("b", "TB", False), name="B")
ta.start(); tb.start(); ta.join(); tb.join()
check("7 two runners' rulebooks: each reach reads its own Type's fact kinds (read_now per runner)",
      "only_a" in GOT.get("A", []) and "only_b" not in GOT["A"] and "only_b" in GOT.get("B", []) and "only_a" not in GOT["B"]
      and "s.read_now" not in open(W.__file__).read(), GOT)

# ---- 8: one node's backlog: handed on, no runner waits ------------------------------------------------------------------------
w.run_one = run_one; del LOG[:]; PEAK[0] = 0
def slow_one(c):
    time.sleep(0.01); run_one(c)
w.run_one = slow_one
QU2 = Queue(); W.S.flow.claim = QU2.claim; W.S.flow.done = QU2.finish
ids = [QU2.add("conn") for _ in range(60)]
MAXW, MAXL, BUSY = [0], [0], []
w.kick()
t0 = time.monotonic()
while len(QU2.done) < 60 and time.monotonic() - t0 < 30:
    with QU2.lk: leased = len([i for i in QU2.lease if i not in QU2.done])
    MAXW[0] = max(MAXW[0], w.waiting); MAXL[0] = max(MAXL[0], leased); BUSY.append(W.seen()["runners"]["busy"]); time.sleep(0.005)
st8 = [x for x in LOG if x[0] == "start"]
check("8 one node's 60 items: each run once, in the queue's order, never two at once", [x[1] for x in st8] == ids and not any(x[3] for x in st8)
      and len(QU2.done) == 60, ([x[1] for x in st8][:5], len(QU2.done)))
check("8 at most HELD_MAX handed items wait (claimed and unrun leases bounded: HELD_MAX + the one running)",
      MAXW[0] <= W.HELD_MAX and MAXL[0] <= W.HELD_MAX + 1, (MAXW[0], MAXL[0]))
mid = BUSY[len(BUSY) // 3: 2 * len(BUSY) // 3]
check("8 no runner parks on the held node: the others go idle (busy 1 while the backlog runs)", mid and max(mid) <= 2 and sorted(mid)[len(mid) // 2] == 1, mid[:20])
time.sleep(0.1)
check("8 the backlog done: nothing handed, every runner idle", w.waiting == 0 and not w.holding and W.seen()["runners"]["busy"] == 0, (w.waiting, w.holding))
w.stop = True
print("worker runners: %d ok, %d wrong" % (OK[0], len(BAD))); sys.exit(1 if BAD else 0)
