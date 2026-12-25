"""The worker's loop (core/api/runs/worker.py Worker.loop) against a stand-in core that counts every
read: one worker per brain (the process whose change listener holds the lock), no database work at idle, the automations re-read
only when the listener names them, the stream read after a change and every CLAIM_S, page by page until the window is drained
(coredurable.2), the queue claimed after an item is written and every CLAIM_S, and a pause keeps the window (events during it are triggered when the worker is turned on again).
queue-first: a backlog in the queue is worked by the runners, off the tick, every item claimed once, in order.
Worker identities: the stream's window is read as the one automation's identity (RUN_AS), never as the operator; the operator reads
only the window's marks and whether worker:automations or an automation moved in it.
  python3 core/tests/api/runs/test_idle.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import limits
from core.api.runs import loading
from core.api.runs import state
from core.api.runs import figures
from core.api.runs import worker
from core.tests.api.stand_in import stand_in
import os, sys, threading, time, types, uuid

from core.tests.api import listen_standin
sys.path.insert(0, os.path.join(BRAIN, "shared", "stand")); from fixtures.limits import limits_record   # noqa: E402 (brain/shared/stand/)
loading.LIMS, loading.CEILS, _ = limits.check(limits_record())

OP = str(uuid.UUID(int=1)); COLL = str(uuid.UUID(int=2)); QUEUE = str(uuid.UUID(int=3)); AUTO = str(uuid.UUID(int=4)); N1 = str(uuid.UUID(int=5))
CALLS = {"walk": 0, "stream": 0, "claim": 0, "read": 0, "conf": 0}
RUN_AS = str(uuid.UUID(int=7)); CALLERS = set(); WID = str(uuid.UUID(int=8))   # the worker's identity
AUTO_BODY = {"kind": "Automation", "name": "a note on a card", "run_as": RUN_AS, "scope": str(uuid.UUID(int=6)),
             "trigger": {"on": "fact", "kind": "Card", "fact_kind": "moved"}, "steps": [{"action": "write_fact", "on": "record", "body": {"kind": "seen"}}]}
STREAM = {"cursor": 0, "events": []}
VALS = {"worker_on": True}
WROTE = []                                                        # the worker's writes (its stream place)
LK = threading.Lock()


class Fail(Exception):
    def __init__(s, status, msg="", **k): super().__init__(msg); s.status = status


LISTEN = listen_standin.standin(); L = LISTEN.L                     # the change listener's stand-in (core/tests/listen_standin.py)


def walk(op, q):
    with LK: CALLS["walk"] += 1
    return {"results": [{"id": AUTO}]}


def get_node(caller, nid, q=None):
    with LK: CALLS["read"] += 1
    if caller == WID and nid == WID: return {"id": WID, "body": '{"kind":"Identity","name":"Worker"}', "rev": 1, "by": WID, "at": "2026-12-01T00:00:00+00:00"}
    if caller == OP and nid == AUTO: return {"id": AUTO, "body": __import__("json").dumps(AUTO_BODY), "rev": 1, "by": OP}
    raise Fail(404)


def mark(op): return str(STREAM["cursor"]), "t"                # the window's top: the newest seq written


def top(op, lo, lim):                                             # a window's top with about lim facts above lo, never past now
    with LK: seqs = sorted(e["seq"] for e in STREAM["events"] if e["seq"] > int(lo))
    if len(seqs) <= lim: return str(STREAM["cursor"]), "t", False
    return str(seqs[lim - 1]), "t", True                          # more: it stopped before now


def write(caller, ops, pre=None):                                 # keep_place makes worker:place and records the place
    with LK: WROTE.append((caller, ops))
    return {"results": []}


def window(caller, lo, hi, t, after, nodes, lim):
    with LK:
        evs = [e for e in STREAM["events"] if int(lo) < e["seq"] <= int(hi) and e["id"] > after and (nodes is None or e["node"] in nodes)][:lim]
        if nodes: CALLS["conf"] += 1; return evs                 # the operator's own: did the list or an automation move in the window
        CALLS["stream"] += 1; CALLERS.add(caller); SEQ.append(("stream", [e["id"] for e in evs]))
        STREAM["seen"] = STREAM.get("seen", []) + [e["id"] for e in evs]
        return evs                                                # a page: a full one leaves the rest of the window for the next read


CLAIMQ, SEQ = [], []                                              # items the queue hands out; the order of claims and stream reads
def claim(op, a):
    with LK:
        CALLS["claim"] += 1
        if not CLAIMQ: return None
        item = CLAIMQ.pop(0); SEQ.append(("claim", item))
    if item == "i0":                                              # a change lands while the queue is being worked
        STREAM["cursor"] += 1; STREAM["events"].append({"id": 9001, "seq": STREAM["cursor"], "node": N1, "source": "plain", "body": {"kind": "note"}, "by": OP})
        L.tick([N1])
    return {"item": item, "lease": 1}


class Tx:
    def __init__(s, c): pass
    def __enter__(s): return s
    def __exit__(s, *a): return False
    def execute(s, sql, *a):
        if "core_lapse_due" in sql: return types.SimpleNamespace(fetchone=lambda: (0, None))   # C6's clock: nothing lapsed, no end ahead
        if "core_end_cascade" in sql: return types.SimpleNamespace(fetchone=lambda: (0,) if "to_regprocedure" not in sql else (True,))   # C7's cascade: nothing due
        return types.SimpleNamespace(fetchone=lambda: (OP, WID))   # on(): the operator and the worker's identity


loading.setups = lambda op: {}; loading.live_ids = lambda op: frozenset(); loading.listed = lambda n: True   # every automation here is installed (a live Setup holds its identity)
stand_in(types.SimpleNamespace(
    seedkeys=types.SimpleNamespace(key_id=lambda op, k: COLL if k == "worker:automations" else WID if k == "core:worker" else QUEUE),
    core_setting=lambda k: VALS.get(k), tx=Tx, ALL=str(uuid.UUID(int=0xA)), Fail=Fail,
    reads=types.SimpleNamespace(walk=walk), flow=types.SimpleNamespace(mark=mark, top=top, window=window, can_cut=lambda op: False, claim=claim, done=lambda *a: None),
    get_node=get_node, write=write, op_writer=lambda by: by == OP,
    listen=LISTEN, os=os, AGENT=threading.local(), limits=types.SimpleNamespace(read=lambda: (loading.LIMS, loading.CEILS, None), KEY="operator:limits")))
state.CLAIM_S = 1.0
rows, bad = [], 0
def check(name, ok, detail=""):
    global bad
    rows.append(name); bad += 0 if ok else 1
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else "  · %s" % (detail,)), flush=True)

w = worker.Worker(OP, tick=0.05)
threading.Thread(target=w.loop, daemon=True).start()
time.sleep(0.3)
c0 = dict(CALLS); time.sleep(0.6); c1 = dict(CALLS)
check("first tick reads everything once (automations, stream, queue)", c0["walk"] == 1 and c0["stream"] == 1 and c0["claim"] == 1, c0)
check("idle: 12 ticks, no read at all (no stream, no walk, no claim)", c1 == c0, (c0, c1))
time.sleep(0.6); c2 = dict(CALLS)
check("idle: after CLAIM_S the queue is claimed again (a lease that ran out) and the stream read once (a missed listener tick)",
      c2["claim"] == c1["claim"] + 1 and c2["stream"] == c1["stream"] + 1 and c2["walk"] == c1["walk"], (c1, c2))

STREAM["cursor"] = 1; STREAM["events"].append({"id": 101, "seq": 1, "node": N1, "source": "plain", "body": {"kind": "note"}, "by": OP})
L.tick([N1]); time.sleep(0.2); c3 = dict(CALLS)
check("a change named elsewhere: one stream read, the automations not re-read", c3["stream"] == c2["stream"] + 1 and c3["walk"] == c2["walk"], (c2, c3))
L.tick([COLL]); time.sleep(0.2); c4 = dict(CALLS)
check("the listener names worker:automations: the list is read again", c4["walk"] == c3["walk"] + 1, (c3, c4))
STREAM["cursor"] = 2; STREAM["events"].append({"id": 102, "seq": 2, "node": COLL, "source": "core", "body": {"op": "link.add"}, "by": OP})
L.tick([N1]); time.sleep(0.2); c5 = dict(CALLS)
check("a window holding a change on the collection re-reads the list (it may run ahead of the listener)", c5["walk"] == c4["walk"] + 1, (c4, c5))

VALS["worker_on"] = False; time.sleep(0.2)
STREAM["cursor"] = 3; STREAM["events"].append({"id": 103, "seq": 3, "node": N1, "source": "plain", "body": {"kind": "note"}, "by": OP})
L.tick([N1]); time.sleep(0.2); n_off = CALLS["stream"]
VALS["worker_on"] = True; time.sleep(0.3)
check("a pause keeps the window: the event written while off is read when turned on", 103 in STREAM.get("seen", []) and CALLS["stream"] == n_off + 1, STREAM.get("seen"))

# coredurable.2: a burst of 2*LIM+200 after one named change is read window by window (flow.top: about LIM facts a window,
# the next window on the next tick) with no further change: LIM, LIM and 200 facts, a full read and an empty one for each full window
state.READS_PER_TICK = 2; n0 = CALLS["stream"]; burst = [2000 + i for i in range(4, 4 + 2 * state.LIM + 200)]
for i in burst: STREAM["events"].append({"id": i, "seq": i - 2000, "node": N1, "source": "plain", "body": {"kind": "note"}, "by": OP})
STREAM["cursor"] = burst[-1] - 2000
L.tick([N1]); time.sleep(0.3)
seen = set(STREAM.get("seen", []))
check("a burst of 3 windows after one change: all of it read window by window with no further change (W2: flow.top sizes each window)",
      all(i in seen for i in burst) and CALLS["stream"] == n0 + 5, (CALLS["stream"] - n0, len([i for i in burst if i in seen])))
n1 = CALLS["stream"]; time.sleep(0.3)
check("the window drained: no read after it until a change or CLAIM_S", CALLS["stream"] == n1, (n1, CALLS["stream"]))
state.READS_PER_TICK = 10

# queue-first: a backlog in the queue is worked by the runners, off the tick: every item claimed once, in the queue's
# order, the backlog drained without the tick (no tick phase works it), and a change named while it is worked is read by the tick
del SEQ[:]
with LK: CLAIMQ.extend("i%d" % k for k in range(7))
L.tick([QUEUE]); time.sleep(0.8)
cl = [x[1] for x in SEQ if x[0] == "claim"]; rd = [k for k, x in enumerate(SEQ) if x[0] == "stream" and 9001 in x[1]]
check("a backlog of 7 items: each claimed once, in order, none left (the runners)", cl == ["i%d" % k for k in range(7)] and not CLAIMQ, cl)
check("a change named while the backlog is worked is read (the queue does not hold the windows)", bool(rd), SEQ)
check("the queue is no tick phase: no work ms in the tick", "work" not in figures.seen()["last_tick_ms"], figures.seen()["last_tick_ms"])

# who leads is asked at most twice a tick, so the count starts one tick after the lock moved
L.leader = False; time.sleep(0.15); L.tick(None); c6 = dict(CALLS); time.sleep(0.4)
check("not the leader: the process stands by, no read", dict(CALLS) == c6 and state.C.get("standby") == 1, (c6, CALLS))
L.leader = True; time.sleep(0.3)
check("leader again: it reads everything once (the listener said «any»)", CALLS["stream"] == c6["stream"] + 1 and CALLS["walk"] == c6["walk"] + 1, (c6, CALLS))
L.up = False; c7 = dict(CALLS); time.sleep(0.5)
check("listener down, the lock got on its session: it reads every tick", CALLS["stream"] - c7["stream"] >= 5, (c7, CALLS))
L.held = False; time.sleep(0.15); c8 = dict(CALLS); time.sleep(0.4)
check("listener down, the lock held by another process: it stands by, no read", CALLS["stream"] == c8["stream"] and state.C.get("standby") == 1, (c8, CALLS))
w.stop = True
place = [ops[0]["body"] for c, ops in WROTE if ops and ops[0].get("op") == "fact" and ops[0]["body"].get("kind") == "stream_place"]
check("W2: the stream place is kept once a window with events closes, as the worker, and not again within place_save_s",
      len(place) == 1 and place[0]["lo"].isdigit() and all(c == WID for c, _ in WROTE), WROTE)
check("worker identities: every trigger read was as the automation's identity, never as the operator", CALLERS == {RUN_AS}, CALLERS)
print("worker idle: %d checked, %d wrong" % (len(rows), bad)); sys.exit(1 if bad else 0)
