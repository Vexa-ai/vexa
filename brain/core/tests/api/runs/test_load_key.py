"""Load-key: the worker reads every automation again (load()) only when something load() depends on
moved, never because of its own writes. Run for real in the worker (Worker.named, window, moved, load, seen) against a stand-in core:
  1 the first window loads once (reason other); /readyz worker shows loads, last_load_ms, last_load_reason, loads_skipped;
  2 a run fact (the worker's own fact on an automation, named by the listener) does not load; the window still fires on what the
    run wrote: a chain (B, triggered by the fact A's run wrote) is queued;
  3 a changed automation (a new rev) loads exactly once (reason automation);
  4 a new Setup loads exactly once (reason setup), and its automation is loaded;
  5 a revoked identity (its node ended) loads exactly once (reason identity);
  6 without a key (its read fails), the window's facts decide: the worker's own run facts do not load, an edit does.
  python3 core/tests/api/runs/test_load_key.py"""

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


def auto(name, run_as, fact_kind):
    return {"kind": "Automation", "name": name, "run_as": run_as, "scope": SCOPE,
            "trigger": {"on": "fact", "kind": "Card", "fact_kind": fact_kind}, "steps": [{"action": "write_fact", "on": "record", "body": {"kind": "seen"}}]}


NODES = {A: {"body": auto("a", RA, "moved"), "rev": 1, "ended": False}, B: {"body": auto("b", RA, "seen"), "rev": 1, "ended": False},
         C: {"body": auto("c", RB, "moved"), "rev": 1, "ended": False}, RA: {"body": {"kind": "Identity"}, "rev": 1, "ended": False},
         RB: {"body": {"kind": "Identity"}, "rev": 1, "ended": False}, N1: {"body": {"kind": "Card"}, "rev": 1, "ended": False}}
FILED = {COLL: [A, B], SETUP: [], SETUP2: [C]}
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
        if "FROM link" in sql: return types.SimpleNamespace(fetchone=lambda: (any(args[0] in FILED.get(x, ()) for x in args[1]),))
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
w = worker.Worker(OP, tick=0.05); w.wid = WID; state.INST[:] = [w]
def tick(): w.window(); return figures.seen()
def items(aid): return [o for _, ops in WROTE for o in ops if o.get("op") == "node" and (o.get("body") or {}).get("automation") == aid]

s = tick()
check("1 the first window loads once, reason other; the keys are in /readyz worker", s["loads"] == 1 and s["last_load_reason"] == "other"
      and s["last_load_ms"] is not None and s["loads_skipped"] == 0 and set(w.autos) == {A, B} and w.key and w.key[A] == (1, False), s)
s = tick(); check("1 a quiet window: no load", s["loads"] == 1, s)

# 2: A ran on N1: its step wrote "seen" on N1 (as run_as), the worker wrote A's run fact; the listener names both
ev(N1, {"kind": "seen", "cause": {"automation": A, "rev": 1, "item": U(77), "depth": 1, "chain": {"id": "event:1", "by": OP, "seen": []}}}, by=RA)
ev(A, {"kind": "run", "state": "done", "ok": True}, source="worker", by=WID)
w.named([N1, A]); s = tick()
check("2 a run fact on the automation named: no load, counted as skipped", s["loads"] == 1 and s["loads_skipped"] == 1, s)
check("2 the window still fires: the chain (B, triggered by the fact A's run wrote) is queued", len(items(B)) == 1 and not items(A), [o["body"] for o in items(B)])
for _ in range(5): ev(A, {"kind": "run", "state": "done", "ok": True}, source="worker", by=WID); w.named([A]); s = tick()
check("2 five more runs: still no load", s["loads"] == 1 and s["loads_skipped"] == 6, s)

# 3: A edited (a new rev)
NODES[A]["rev"] = 2; ev(A, {"op": "node.edit", "rev": 2}, source="core"); w.named([A]); s = tick()
check("3 a changed automation loads, reason automation", s["loads"] == 2 and s["last_load_reason"] == "automation" and w.autos[A]["rev"] == 2, s)
ev(A, {"kind": "run", "state": "done", "ok": True}, source="worker", by=WID); w.named([A]); s = tick(); s = tick()
check("3 exactly once: the next windows (a run fact among them) do not load", s["loads"] == 2, s)

# 4: a new Setup lands, filing C
SETUPS[SETUP2] = {"kind": "Setup", "holds": [RB]}; ev(ALL, {"op": "link.add"}, source="core"); w.named([ALL]); s = tick()
check("4 a new Setup loads, reason setup; its automation is loaded", s["loads"] == 3 and s["last_load_reason"] == "setup" and C in w.autos, s)
s = tick(); s = tick(); check("4 exactly once", s["loads"] == 3, s)

# 5: RB, C's identity, revoked (its node ended)
NODES[RB]["ended"] = True; ev(RB, {"op": "node.end"}, source="core"); w.named([RB]); s = tick()
check("5 a revoked identity loads, reason identity", s["loads"] == 4 and s["last_load_reason"] == "identity", s)
s = tick(); s = tick(); check("5 exactly once", s["loads"] == 4, s)

# 6: no key (its read fails): the window's facts decide, the worker's own left out
KEYFAIL[0] = True; w.key = None
ev(A, {"kind": "run", "state": "done", "ok": True}, source="worker", by=WID); w.named([A]); s = tick()
check("6 without a key, the worker's own run fact does not load", s["loads"] == 4, s)
NODES[B]["rev"] = 2; ev(B, {"op": "node.edit", "rev": 2}, source="core"); w.named([B]); s = tick()
check("6 without a key, an edit loads (reason automation)", s["loads"] == 5 and s["last_load_reason"] == "automation", s)
check("seen carries no ids: counts and words only", all(not isinstance(v, str) or v in ("automation", "setup", "identity", "other")
      for k, v in s.items() if k in ("loads", "last_load_ms", "last_load_reason", "loads_skipped")), s)

# 7: runs on every process: one that does not lead may still list an automation whose Setup is gone; what is installed is read for each run
item = {"id": U(78), "by": WID, "at": "2030-01-01T00:00:00+00:00"}; work = {"automation": A, "automation_rev": 2, "depth": 1}
state.EVERYWHERE = True; SETUPS[SETUP]["holds"] = [RA]
check("7 while its Setup is live, a run is not refused as uninstalled", w.guard(item, work) != loading.UNINSTALLED, w.guard(item, work))
FILED[COLL].remove(A)
check("7 its Setup still holds its identity and no longer files it: the run is refused", w.guard(item, work) == loading.UNINSTALLED, w.guard(item, work))
FILED[COLL].append(A); SETUPS.clear()
check("7 its Setup gone and nothing loaded again: the run is refused", A in w.autos and w.guard(item, work) == loading.UNINSTALLED, (A in w.autos, w.guard(item, work)))
state.EVERYWHERE = False
print("load key: %d ok, %d wrong" % (OK[0], len(BAD))); sys.exit(1 if BAD else 0)
