"""worker_hold_test.py · a hook automation is live and the broker identity is unset (9 Dec 2026 11:40-17:20Z): the worker cannot judge a
hook fact, so it holds the stream window (its place does not move and nothing is skipped), says so once as a refused run on the
automation (not per tick) and once as a window_held fact on worker:stops, which the operator reads (its lift too; a failed write
is tried again on the next tick; a hold another process left is lifted by the next one), and when the identity is set it goes on from the held place: the hook fact fires exactly once. Run for real
in worker.py (Worker.triggers, fire) against the in-memory stand-in core of worker_identity_test.py.

  python3 core/tests/states/worker_hold_test.py"""
import json, os, sys, types

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "core", "api"))
import seedkeys
import worker as W
import limits as LM
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "installer"))); from pkg.corepath import seed_root   # noqa: E402 (brain/; PKG_SEED: the stand seed)
W.LIMS, W.CEILS, _ = LM.check(json.load(open(os.path.join(seed_root(), "product", "operator", "limits.json"))))

OP = "4f889674-9e85-4813-800b-e1ee54a3aa36"; BROKER = "d2d3bb66-2259-4313-94ca-6986b1800c60"
OK = [0]; BAD = []
def check(name, c, got=None):
    if c: OK[0] += 1
    else: BAD.append("%s: %s" % (name, json.dumps(got, default=str)[:600]))
def u(i): return "%08x-0000-4000-8000-%012x" % (i, i)


class Fail(Exception):
    def __init__(s, status, msg=""): super().__init__(msg); s.status = status


COLL = seedkeys.key_id(OP, "worker:automations"); QUEUE = seedkeys.key_id(OP, "worker:queue"); STOPS = seedkeys.key_id(OP, "worker:stops"); WID = seedkeys.key_id(OP, "core:worker")
A_HOOK = u(0xA1); I_HOOK = seedkeys.key_id(OP, "automation-identity:%s" % A_HOOK); SCOPE, CONN = u(0x51), u(0xC1)
NODES, EVENTS, CUR, WRITES, FACTS, FAIL = {}, [], {"seq": 0}, [], {}, {"held": 0}
SEES = {OP: {COLL, QUEUE, STOPS, A_HOOK}, I_HOOK: {CONN, SCOPE}}   # worker:stops: the operator's node (it made it), the worker may change it


def add(nid, body, scope=None): NODES[nid] = {"id": nid, "body": json.dumps(body), "rev": 1, "by": OP, "in": [scope] if scope else []}
def ev(node, body, source, by):
    CUR["seq"] += 1; EVENTS.append({"id": 1000 + CUR["seq"], "seq": CUR["seq"], "node": node, "body": body, "source": source, "by": by, "at": "t"})
def mark(caller): return str(CUR["seq"]), "t"
def top(caller, lo, lim): return str(CUR["seq"]), "t", False
def window(caller, lo, hi, t, after, nodes, lim):
    return [e for e in EVENTS if int(lo) < e["seq"] <= int(hi) and e["id"] > after and (nodes is None or e["node"] in nodes)
            and e["node"] in SEES.get(caller, set())][:lim]
def get_node(caller, nid, q=None):
    if nid not in NODES or nid not in SEES.get(caller, set()): raise Fail(404)
    ks = q["fact_kinds"][0].split(",") if q and "fact_kinds" in q else None   # newest first, as brain-api answers
    return dict(NODES[nid], facts=[f for f in reversed(FACTS.get(nid, [])) if ks is None or f["body"].get("kind") in ks])
def walk(caller, q):
    nid = q["node"][0]
    if nid == COLL: return {"results": [{"id": A_HOOK}]}
    if nid not in SEES.get(caller, set()): raise Fail(404)
    return {"results": [{"id": x} for x in NODES[nid]["in"]]}
def write(caller, ops, pre=None, post=None):
    o = ops[0] if ops else {}
    if o.get("op") == "fact" and o["body"].get("kind") == "window_held" and FAIL["held"]: FAIL["held"] -= 1; raise Fail(503)
    WRITES.append(ops)
    if o.get("op") == "fact": FACTS.setdefault(o["node"], []).append({"body": o["body"], "source": o.get("source"), "by": caller})
    return [{}]


add(A_HOOK, {"kind": "Automation", "name": "on each hook", "run_as": I_HOOK, "scope": SCOPE,
             "trigger": {"on": "fact", "kind": "Connection", "fact_kind": "hook"}, "steps": [{"action": "write_fact", "on": "record", "body": {"kind": "seen"}}]})
add(CONN, {"kind": "Connection"}, scope=SCOPE); add(SCOPE, {"kind": "Collection"}); add(STOPS, {"kind": "Collection"})
W.setups = lambda op: {}; W.live_ids = lambda op: frozenset(); W.listed = lambda n: True
W.S = types.SimpleNamespace(get_node=get_node, write=write, Fail=Fail, seedkeys=seedkeys, op_writer=lambda by: by == OP,
                            AGENT=types.SimpleNamespace(v=None), reads=types.SimpleNamespace(walk=walk),
                            flow=types.SimpleNamespace(mark=mark, top=top, window=window))
w = W.Worker(OP); w.wid, w.since = WID, "2026-12-01T00:00:00+00:00"
w.vals = {"worker_on": True, "broker_identity": None}             # what on() reads: the core setting unset, no deploy fallback
def items(): return [o[0]["key"] for o in WRITES if o and o[0].get("op") == "node" and (o[0].get("body") or {}).get("kind") == "Work"]
def runs(): return [o[0] for o in WRITES if o and o[0].get("op") == "fact" and o[0].get("node") == A_HOOK and o[0]["body"].get("kind") == "run"]
def helds(): return [f["body"] for f in get_node(OP, STOPS, {"fact_kinds": ["window_held"]})["facts"]][::-1]   # read as the operator, oldest first
def places(): return [o[0] for o in WRITES if o and o[0].get("op") == "fact" and o[0]["body"].get("kind") == "stream_place"]

FAIL["held"] = 1; w.triggers(); lo = w.win["lo"]
check("a failed hold write: not marked held, no run said yet, the window held all the same", not w.held and helds() == [] and runs() == [] and w.win["hi"] is None, (w.held, helds()))
ev(CONN, {"kind": "hook", "event": "x.created"}, "broker:svc", BROKER)  # a hook fact, by the broker, while the worker does not know it
for _ in range(3): w.triggers()
check("broker unset and a hook automation live: the window's place does not advance", w.win["lo"] == lo and w.win["hi"] is None, w.win)
check("nothing is queued and no place is kept past the hook fact", items() == [] and places() == [], (items(), places()))
r = runs()
check("the hold is said once, as a refused run on the automation (not per tick)", len(r) == 1 and r[0]["body"]["state"] == "refused", r)
check("its full reason is on the run-detail note", any(o[0].get("node") == A_HOOK and o[0]["body"].get("op") == "run-detail"
      and "identity is unset" in o[0]["body"]["reason"] for o in WRITES if o and o[0].get("op") == "fact"), WRITES[-2:])

h = helds()
check("tried again on the next tick: the hold is visible once to the operator on worker:stops: held, the held place, when, why", len(h) == 1 and h[0]["held"] is True and h[0]["since_place"] == lo
      and h[0]["since_at"] and h[0]["why"], h)

w.vals["broker_identity"] = BROKER                                # the identity is set: the worker goes on from the held place
for _ in range(3): w.triggers()
k = "work:%s/fact/%d" % (A_HOOK, EVENTS[0]["id"])
check("broker set: the held hook fact fires exactly once", items() == [k], items())
check("the window then closes past it", int(w.win["lo"]) == CUR["seq"] and len(runs()) == 1 and not w.held, (w.win, len(runs())))

h = helds()
check("the lift is recorded once: held false, from the held place", len(h) == 2 and h[1]["held"] is False and h[1]["since_place"] == lo and h[1]["why"] is None, h)

# a restart: process A held and stopped; process B starts with the identity set and lifts the hold A left
FACTS[STOPS] = [f for f in FACTS[STOPS] if f["body"].get("held") is not False]; n0 = len(helds())
b = W.Worker(OP); b.wid, b.since = WID, w.since; b.vals = {"worker_on": True, "broker_identity": BROKER}
b.triggers(); b.triggers(); h = helds()
check("a new process with the identity set writes the lift of the hold another process left, once", len(h) == n0 + 1 and h[-1]["held"] is False and b.held is False, h)
c = W.Worker(OP); c.wid, c.since = WID, w.since; c.vals = dict(b.vals); c.triggers()
check("with no hold left, a new process writes nothing", len(helds()) == n0 + 1, helds())

print("worker hold: %d ok, %d bad" % (OK[0], len(BAD)))
for b in BAD: print("BAD", b)
sys.exit(1 if BAD else 0)
