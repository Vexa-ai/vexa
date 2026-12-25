"""Prefilter-fire (stage: ~1,000 events a window, >90% the worker's own, fire() 9-26 ms each).
Run for real in the worker (Worker.window, fire, fidx, fire_index, fire_key) against a stand-in core:
  1 differential: one mixed stream (the worker's own run facts, queue leases, a worker answer, outside facts, a chain fact a run
    wrote, a core create, an edit and an unwatched fact no automation reads) fired with the prefilter and with it off ("always"):
    the work items queued are the same; the prefilter drops events;
  2 the crash point: fire() that raises on one event leaves it and every later one unfired; the next window fires them, and the
    items queued equal the run with no crash;
  3 /readyz worker.triggers: counts and ms by step, written once a tick (dropped among them).
  python3 core/tests/api/runs/test_prefilter_fire.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import limits
from core.api.runs import loading
from core.api.runs import state
from core.api.runs import triggers
from core.api.runs import figures
from core.api.runs import worker
from core.tests.api.stand_in import stand_in
import json, os, sys, threading, types, uuid

from core.tests.api import listen_standin
sys.path.insert(0, os.path.join(BRAIN, "shared", "stand")); from fixtures.limits import limits_record   # noqa: E402 (brain/shared/stand/)
loading.LIMS, loading.CEILS, _ = limits.check(limits_record())

U = lambda i: str(uuid.UUID(int=i))
OP, COLL, QUEUE, WID, ALL = U(1), U(2), U(3), U(8), U(0xA)
A, B, C, RA, RB, N1, SCOPE, SETUP, SETUP2 = U(20), U(21), U(22), U(30), U(31), U(40), U(41), U(50), U(51)
OK, BAD = [0], []
def check(name, c, got=None):
    if c: OK[0] += 1; print("ok   " + name, flush=True)
    else: BAD.append(name); print("FAIL %s  · %r" % (name, got), flush=True)


class Fail(Exception):
    def __init__(s, status, msg="", **k): super().__init__(msg); s.status = status


def auto(name, run_as, fact_kind, on="fact"):
    t = {"on": on, "kind": "Card"}
    if on == "fact": t["fact_kind"] = fact_kind
    return {"kind": "Automation", "name": name, "run_as": run_as, "scope": SCOPE,
            "trigger": t, "steps": [{"action": "write_fact", "on": "record", "body": {"kind": "seen"}}]}


D, E = U(23), U(24)
NODES = {A: {"body": auto("a", RA, "moved"), "rev": 1, "ended": False}, B: {"body": auto("b", RA, "seen"), "rev": 1, "ended": False},
         C: {"body": auto("c", RB, "moved"), "rev": 1, "ended": False}, D: {"body": auto("d", RB, None, on="create"), "rev": 1, "ended": False},
         E: {"body": auto("e", RA, "answer"), "rev": 1, "ended": False}, RA: {"body": {"kind": "Identity"}, "rev": 1, "ended": False},
         RB: {"body": {"kind": "Identity"}, "rev": 1, "ended": False}, N1: {"body": {"kind": "Card"}, "rev": 1, "ended": False}}
FILED = {COLL: [A, B, C, D, E], SETUP: []}
SETUPS = {SETUP: {"kind": "Setup", "holds": []}}
STREAM = {"cursor": 0, "events": []}; WROTE = []; KEYFAIL = [False]; LK = threading.Lock()


def get_node(caller, nid, q=None):
    n = NODES.get(nid)
    if not n or n["ended"]: raise Fail(404)
    return {"id": nid, "body": json.dumps(n["body"]), "rev": n["rev"], "by": OP, "at": "2026-12-01T00:00:00+00:00", "links": [], "facts": []}


def walk(caller, q):
    nid, d = q["node"][0], q["dir"][0]
    if d == "out": return {"results": [{"id": SCOPE}]}               # in_scope: every node here is in SCOPE
    if nid not in FILED: raise Fail(404)
    return {"results": [{"id": x} for x in FILED[nid] if not NODES[x]["ended"]]}


def write(caller, ops, pre=None):
    with LK: WROTE.append((caller, ops))
    return [{"id": U(9000 + len(WROTE))} for _ in ops]


def mark(op): return str(STREAM["cursor"]), "t"
def top(op, lo, lim): return str(STREAM["cursor"]), "t", False
def window(caller, lo, hi, t, after, nodes, lim):
    with LK: return [e for e in STREAM["events"] if int(lo) < e["seq"] <= int(hi) and e["id"] > after and (nodes is None or e["node"] in nodes)][:lim]


class Tx:
    def __init__(s, c): pass
    def __enter__(s): return s
    def __exit__(s, *a): return False
    def execute(s, sql, args=()):
        assert "node_end" in sql, sql                             # load_key: the only query the worker makes here
        if KEYFAIL[0]: raise Fail(503)
        rows = [(i, NODES[i]["rev"], NODES[i]["ended"]) for i in args[0] if i in NODES]
        return types.SimpleNamespace(fetchall=lambda: rows)


def ev(node, body, source="plain", by=OP):
    with LK:
        STREAM["cursor"] += 1; STREAM["events"].append({"id": 100 + STREAM["cursor"], "seq": STREAM["cursor"], "node": node, "body": body, "source": source, "by": by})



LISTEN = listen_standin.standin()
loading.setups = lambda op: dict(SETUPS); loading.live_ids = lambda op: frozenset(SETUPS); loading.unfit = lambda n: None
stand_in(types.SimpleNamespace(
    seedkeys=types.SimpleNamespace(key_id=lambda op, k: COLL if k == "worker:automations" else QUEUE if k == "worker:queue" else str(uuid.uuid5(uuid.NAMESPACE_URL, op + k))),
    tx=Tx, ALL=ALL, Fail=Fail, reads=types.SimpleNamespace(walk=walk), flow=types.SimpleNamespace(mark=mark, top=top, window=window),
    get_node=get_node, write=write, op_writer=lambda by: by == OP, listen=LISTEN, AGENT=threading.local(), connections=None))
loading.EVERYONE = ALL
N2 = U(42); NODES[N2] = {"body": {"kind": "Card"}, "rev": 1, "ended": False}
chain = {"id": "event:1", "by": OP, "seen": []}
def mixed():
    """one mixed stream after the worker's first window; -> the seq of the chain fact"""
    ev(N1, {"kind": "moved"})                                     # outside: A (RA) and C (RB)
    for _ in range(30): ev(A, {"kind": "run", "state": "done", "ok": True}, source="worker", by=WID)   # the worker's own: dropped
    for _ in range(10): ev(U(60), {"kind": "lease"}, source="queue", by=WID)                          # the queue's own: dropped
    ev(N1, {"kind": "seen", "cause": {"automation": A, "rev": 1, "item": U(77), "depth": 1, "chain": chain}}, by=RA)   # a chain: B
    sc = STREAM["cursor"]
    ev(N1, {"kind": "answer"}, source="worker", by=WID)           # a worker answer: B1 lets it through, E reads it
    ev(N2, {"op": "node.create"}, source="core")                 # D (on create)
    ev(N2, {"op": "node.edit", "prev": "{}"}, source="core")      # no automation reads an edit: dropped
    for _ in range(5): ev(N2, {"kind": "note"})                   # an unwatched fact kind: dropped
    ev(N2, {"kind": ["moved"]}); ev(N2, {"kind": {"x": 1}}); ev(N2, {"op": ["node.create"]}, source="core")   # malformed (free jsonb): dropped, never raise
    ev(N2, {"kind": "moved"})                                     # A and C again
    return sc


def run(prefilter, crash_at=None):
    WROTE.clear()
    real = triggers.fire_index
    if not prefilter: triggers.fire_index = lambda autos: (set(), True)
    w = worker.Worker(OP, tick=0.05); w.wid = WID; state.INST[:] = [w]
    boom = [None]; fired = []
    f0 = w.fire
    def fire(me, evs, evented=None, skip=None):
        if boom[0] is not None and evs[0]["seq"] == boom[0]: boom[0] = None; raise RuntimeError("boom")
        fired.append(evs[0]["seq"]); return f0(me, evs, evented, skip)
    w.fire = fire
    w.triggers()                                                  # the first window: from now
    base = STREAM["cursor"]; sc = mixed(); WROTE.clear(); fired.clear()
    if crash_at == "chain": boom[0] = sc
    crashed = False
    try:
        w.triggers()
    except RuntimeError: crashed = True
    left = sorted({e[3]["seq"] - base for e in (w.win or {}).get("read", [])}) if crashed else []
    before = sorted({x - base for x in fired})
    if crashed: w.triggers()
    triggers.fire_index = real
    rel = lambda i: i - 100 - base                                # an event's place in this run's stream (ids are 100 + seq)
    got = sorted(json.dumps({"a": o["body"]["automation"], "t": o["body"]["trigger"].split("/")[0] + "/%d" % rel(o["body"]["input"]["event"]),
                             "n": o["body"]["input"]["node"], "on": o["body"]["input"]["on"]}, sort_keys=True)
                 for _, ops in WROTE for o in ops if o.get("op") == "node" and (o.get("body") or {}).get("kind") == "Work")
    return got, w, crashed, left, before

on, w_on, _, _, f_on = run(True)
off, w_off, _, _, f_off = run(False)
check("1 differential: the same work items with the prefilter and without it", on == off and len(on) >= 5, (on, off))
check("1 every kind fires: A, C (outside), B (the chain), D (create), E (answer)", {json.loads(x)["a"] for x in on} == {A, B, C, D, E}, on)
tg = figures.seen()["triggers"]
check("1 the prefilter fires fewer events: the worker's own, the queue's, the edit and the unwatched fact are dropped",
      sorted(set(f_on)) == [1, 42, 43, 44, 54] and len(set(f_off) - set(f_on)) == 30 + 10 + 1 + 5 + 3, (sorted(set(f_on)), len(set(f_off))))
_, w_on2, _, _, _ = run(True); tg = figures.seen()["triggers"]
check("3 /readyz worker.triggers: counts and ms by step, dropped counted", tg["dropped"] >= 49 and tg["fired"] >= 1 and tg["windows"] >= 1
      and {"top", "prep", "held", "read", "fire", "place", "total"} <= set(tg["ms"]), tg)
cr, w_cr, crashed, left, fired = run(True, crash_at="chain")
seq_chain = min(left) if left else None
check("2 a fire() that raises stops the window there", crashed, crashed)
check("2 the event that raised (the chain fact, the 42nd) and every later one are left unfired; every one before it was fired",
      left and min(left) == 42 and all(x not in fired for x in left) and set(fired) == {1}, (left, fired))
check("2 the next window fires them: the items equal the run with no crash", cr == on, (cr, on))
# 4 a malformed kind never stalls the window, also when an automation sets "always" (heap: no event compared)
real = triggers.fire_index; triggers.fire_index = lambda autos: (set(), True)
w4 = worker.Worker(OP, tick=0.05); w4.wid = WID; w4.triggers()
for _ in range(3): ev(N2, {"kind": ["moved"]}); ev(N2, {"kind": {"x": 1}})
try: w4.triggers(); w4.triggers(); ok4 = not w4.win.get("read")
except Exception as e: ok4 = repr(e)
triggers.fire_index = real
check("4 malformed kinds (a list, a dict) never raise in the prefilter or the heap; the window drains", ok4 is True, ok4)
print("prefilter fire: %d ok, %d wrong" % (OK[0], len(BAD))); sys.exit(1 if BAD else 0)
