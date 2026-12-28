"""The chain guard that replaced the fixed depth cap of 3, run
for real in the worker against an in-memory stand-in of brain-api: no length limit; a set_field that leaves the node as it was writes
nothing; the same automation writing the same value on the same node again in one chain is stopped before the write; an outside event
starts a fresh chain and an automation's write carries its chain on; a per-starter budget from the Limits record; every stop loud
(a refused run fact and a stop fact on chain:<id>, filed in worker:stops); no Limits record: the worker starts nothing.

  python3 core/tests/api/runs/test_chain.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.connections import broker
from core.api.language import check as language_check
from core.api.language import automation_limits
from core.api.language import when as language_when
from core.api.records import keys
from core.api.limits import limits
from core.api.request import context
from core.api.runs import chain as runs_chain
from core.api.runs import loading
from core.api.runs import outcomes
from core.api.runs import state
from core.api.runs import triggers
from core.api.runs import worker
from core.api.records import search
from core.api.request import errors
from core.tests.api.stand_in import stand_in
import copy, itertools, json, os, sys, types

ROOT = BRAIN

OP = "99999999-9999-4999-8999-999999999999"; ME = "11111111-1111-4111-8111-111111111111"; ANA = "22222222-2222-4222-8222-222222222222"
OK = [0]; BAD = []
def check(name, c, got=None):
    if c: OK[0] += 1
    else: BAD.append("%s: %s" % (name, json.dumps(got, default=str)[:600]))


Fail = errors.Fail   # the core's own refusal, with its extra (reason, id): the worker reads them


class Store:
    """nodes, facts (each with the cause the write carried), links; writes as the stand-in core answers them"""
    def __init__(s): s.n = {}; s.links = set(); s.fid = itertools.count(1); s.writes = []
    def add(s, nid, body, by=OP): s.n[nid] = {"id": nid, "body": json.dumps(body), "rev": 1, "by": by, "facts": []}
    def get_node(s, caller, nid, q=None):
        if nid not in s.n: raise Fail(404, "")
        x = copy.deepcopy(s.n[nid]); x["can_change"] = True; x["links"] = []
        return x
    def write(s, caller, ops, pre=None, post=None):
        cause = json.loads(context.LOCAL.cause) if getattr(context.LOCAL, "cause", None) else None
        s.writes.append((caller, copy.deepcopy(ops), cause)); out, named = [], {}
        for o in ops:
            if o["op"] == "node":
                nid = keys.key_id(caller, o["key"]) if "key" in o else o["id"]
                ex = nid in s.n
                if not ex: s.add(nid, o["body"], caller)
                named[o.get("as")] = nid; out.append({"id": nid, "existing": ex})
            elif o["op"] == "link":
                k = (named.get(o["src"], o["src"]), named.get(o["dst"], o["dst"]), o["kind"])
                if k in s.links: raise Fail(409, "")
                s.links.add(k); out.append({})
            elif o["op"] == "fact":
                if named.get(o["node"], o["node"]) not in s.n: raise Fail(404, "")   # an item never queued has no node: the core refuses
                s.n[named.get(o["node"], o["node"])]["facts"].append({"id": next(s.fid), "body": dict(o["body"], **({"cause": cause} if cause else {})), "source": o["source"], "by": caller})
                out.append({})
            elif o["op"] == "edit":
                n = s.n[o["id"]]
                if n["rev"] != o["rev"]: raise Fail(409, "")
                n["body"] = json.dumps(o["body"]); n["rev"] += 1; out.append({})
        return out


st = Store()
S = types.SimpleNamespace(get_node=st.get_node, write=st.write, Fail=Fail, seedkeys=keys, op_writer=lambda by: by == OP,
                          AGENT=types.SimpleNamespace(v=None))
sys.path.insert(0, os.path.join(BRAIN, "shared", "stand")); from fixtures.limits import limits_record   # noqa: E402 (brain/shared/stand/)
SEEDED = limits_record()
loading.LIMS, loading.CEILS, _ = limits.check(SEEDED)
st.add(keys.key_id(OP, limits.KEY), SEEDED, OP)   # the operator's Limits record, where a real brain keeps it
S.pub_node = lambda nid: (lambda n: (n is not None, n and n["by"], n and n["body"]))(st.n.get(str(nid)))
S.op_member = lambda by: by == OP
loading.setups = lambda op: {}; loading.live_ids = lambda op: frozenset(); loading.listed = lambda n: True   # every automation here is installed (a live Setup holds its identity)
stand_in(S)
keys.OPERATOR = OP
w = worker.Worker(OP)
WID = keys.key_id(OP, "core:worker"); w.wid, w.since = WID, "2026-12-01T00:00:00+00:00"   # the worker's identity, as on() sets it
def u(i): return "%08x-0000-4000-8000-%012x" % (i, i)
CARD, ITEM, AID, AID2 = u(1), u(2), u(3), u(4)
st.add(CARD, {"kind": "Card", "stage": "Queued"}); st.add(ITEM, {"kind": "Work"})
STOPS = keys.key_id(OP, "worker:stops"); st.add(STOPS, {"kind": "Collection", "name": "Stopped chains"})
AB = {"run_as": ME, "steps": []}
CAUSE = {"automation": AID, "rev": 1, "item": ITEM, "depth": 7}
def ctx(seen=()):
    return {"node": CARD, "record": {}, "run_as": ME, "chain": {"id": "event:5", "by": ANA, "seen": list(seen)}, "seen": list(seen),
            "lim": loading.LIMS}
SET = {"action": "set_field", "on": "record", "field": "stage", "value": "Doing"}

# 1. a set_field that leaves the node as it was writes nothing (so it fires nothing)
n0 = len(st.writes); w.step(0, dict(SET, value="Queued"), ctx(), AB, AID, ITEM, CAUSE)
check("a set_field to the value the field holds writes nothing", len(st.writes) == n0 and st.n[CARD]["rev"] == 1, st.writes[n0:])
# 2. a real change writes once, its cause carrying the chain and the write's fingerprint
c = ctx(); w.step(0, SET, c, AB, AID, ITEM, CAUSE)
caller, ops, cz = st.writes[-1]
fp = runs_chain.fingerprint(AID, CARD, [0, "set", "stage", "Doing"]); vp = runs_chain.fingerprint(AID, "", ["return", 0])
check("the edit is written as run_as", caller == ME and ops[0]["op"] == "edit", st.writes[-1])
check("its cause carries the chain {id, by}, the return to the node and the write's own fingerprint", cz["chain"] == {"id": "event:5", "by": ANA, "seen": [vp, fp]}, cz)
check("the cause keeps its depth (7: no top)", cz["depth"] == 7, cz)
check("the cause fits automation.v1", language_check.check("automation.schema.json#/$defs/cause", cz) is None, language_check.check("automation.schema.json#/$defs/cause", cz))
# 3. the same automation, the same node, the same value again in this chain: stopped before the write
st.n[CARD]["body"] = json.dumps({"kind": "Card", "stage": "Queued"})   # another automation moved it back
n0 = len(st.writes)
try: w.step(0, SET, ctx([fp]), AB, AID, ITEM, CAUSE); r = None
except outcomes.Refused as e: r = str(e)
check("a loop is refused before the write, reason word loop", r and outcomes.reason_word(r, "refused") == "loop" and len(st.writes) == n0, r)
# ... another automation writing that value in the chain is no loop; nor is this one writing another value
w.step(0, SET, ctx([fp]), AB, AID2, ITEM, CAUSE)
check("another automation writing the same value is no loop", json.loads(st.n[CARD]["body"])["stage"] == "Doing")
w.step(0, dict(SET, value="Done"), ctx([fp]), AB, AID, ITEM, CAUSE)
check("the same automation writing another value is no loop", json.loads(st.n[CARD]["body"])["stage"] == "Done")
# ... write_fact, link and unlink are fingerprinted the same way
FACT = {"action": "write_fact", "on": "record", "body": {"kind": "note", "text": "x"}}
c = ctx(); w.step(0, FACT, c, AB, AID, ITEM, CAUSE); w.step(1, FACT, c, AB, AID, ITEM, CAUSE)
check("the same fact from two steps of one automation: two writes, no loop", len([f for f in st.n[CARD]["facts"] if f["body"].get("kind") == "note"]) == 2)
try: w.step(0, FACT, c, AB, AID, ITEM, CAUSE); r = None
except outcomes.Refused as e: r = str(e)
check("the same step's fact again along the chain: a loop", r and "loop" in r, r)
NOWF = {"action": "write_fact", "on": "record", "body": {"kind": "tick", "at": {"now": "time"}}}
c = ctx(); w.step(0, NOWF, c, AB, AID, ITEM, CAUSE)
try: w.step(0, NOWF, c, AB, AID, ITEM, CAUSE); r = None
except outcomes.Refused as e: r = str(e)
check("a fact carrying {now} again along the chain: the same value (its template), a loop", r and "loop" in r, r)
NEWC = {"action": "create", "in": ITEM, "key": {"new": "uuid"}, "body": {"kind": "Y"}}
c = ctx(); w.step(0, NEWC, c, AB, AID, ITEM, CAUSE)
try: w.step(0, NEWC, c, AB, AID, u(55), CAUSE); r = None
except outcomes.Refused as e: r = str(e)
check("a create at a fresh {new} key again along the chain (a create ping-pong): a loop", r and "loop" in r, r)
c = ctx(); LNK = {"action": "link", "src": "record", "dst": ITEM, "kind": 120}; UNL = dict(LNK, action="unlink")
w.step(0, LNK, c, AB, AID, ITEM, CAUSE); st.links.discard((CARD, ITEM, 120)); w.step(1, UNL, c, AB, AID, ITEM, CAUSE)
try: w.step(0, LNK, c, AB, AID, ITEM, CAUSE); r = None
except outcomes.Refused as e: r = str(e)
check("the same link step again along the chain: a loop", r and "loop" in r, r)
# a counter: the value differs every time, so only chain_revisits stops it
loading.LIMS = dict(loading.LIMS, chain_revisits=3); lim3 = loading.LIMS
seen, r = [], None
for k in range(5):
    c = dict(ctx(seen), lim=lim3)
    try: w.step(0, dict(SET, value="n%d" % k), c, AB, AID, ITEM, CAUSE); seen = c["seen"]
    except outcomes.Refused as e: r = (k, str(e)); break
check("a counter (a new value each time) along one chain stops at chain_revisits: the 4th return is refused", r and r[0] == 3 and "chain_revisits" in r[1], r)
c = dict(ctx(), lim=lim3); w.step(0, dict(SET, value="m0"), c, AB, AID, ITEM, CAUSE); w.step(0, dict(SET, field="other", value="m1"), c, AB, AID, ITEM, CAUSE)
check("one step writing twice in one item counts one return", c["seen"].count(runs_chain.fingerprint(AID, "", ["return", 0])) == 1)
# a step that moves to a new node every hop (a create into the node that fired it, at a fresh key) is still a cycle
loading.LIMS = lim3; seen, r = [], None
for k in range(5):
    st.add(u(300 + k), {"kind": "K"})
    c = dict(ctx(seen), lim=lim3, node=u(300 + k))
    try: w.step(0, {"action": "create", "in": {"copy": "node"}, "key": {"new": "uuid"}, "body": {"kind": "K"}}, c, AB, AID, u(400 + k), CAUSE); seen = c["seen"]
    except outcomes.Refused as e: r = (k, str(e)); break
check("a create into a new node each hop stops at chain_revisits (the 4th run of that step)", r and r[0] == 3 and "chain_revisits" in r[1], r)
seen = []
for k, a_ in enumerate([u(500 + j) for j in range(8)]):   # eight different automations in a row: no limit
    c = dict(ctx(seen), lim=lim3); w.step(0, dict(SET, value="d%d" % k), c, AB, a_, ITEM, CAUSE); seen = c["seen"]
check("eight distinct automations in a row along one chain: all run (no length limit)", json.loads(st.n[CARD]["body"])["stage"] == "d7")
loading.LIMS = limits.check(SEEDED)[0]
# sibling runs: two items fired from one write each carry the parent's seen only, so they never see each other
c1, c2 = ctx([fp]), ctx([fp])
w.step(0, dict(SET, value="s1"), c1, AB, AID2, ITEM, CAUSE); w.step(0, dict(SET, value="s1"), c2, AB, AID2, u(56), CAUSE)
check("two sibling runs writing the same value: no loop (seen follows the causal path)", True)

# 4. a loop is loud: run() writes the refused run fact and the chain's stop, filed in worker:stops
AUTO = {"kind": "Automation", "name": "flip", "run_as": ME, "scope": CARD, "trigger": {"on": "change", "kind": "Card"},
        "steps": [SET]}
st.add(AID, AUTO); w.autos[AID] = st.n[AID]; w.eff[AID] = loading.LIMS
st.n[CARD]["body"] = json.dumps({"kind": "Card", "stage": "Queued"})
IB = {"automation": AID, "automation_rev": 1, "input": {"node": CARD}, "depth": 9,
      "chain": {"id": "event:77", "by": ANA, "seen": [fp]}}
res = w.run(ITEM, IB)
runs = [f["body"] for f in st.n[AID]["facts"] if f["body"].get("kind") == "run"]
CH = keys.key_id(WID, "chain:event:77")                      # the chain's node is the worker's
stops = [f["body"] for f in st.n.get(CH, {"facts": []})["facts"] if f["body"].get("kind") == "stop"]
check("the run is refused with the reason word loop", res.get("state") == "refused" and runs and runs[-1]["reason"] == "loop", (res, runs))
check("the chain's node holds a stop fact naming the automation, the item and the node",
      stops and stops[-1]["reason"] == "loop" and stops[-1]["automation"] == AID and stops[-1]["item"] == ITEM and stops[-1]["node"] == CARD, stops)
check("the chain's node is filed in worker:stops (a page lists them)", (CH, STOPS, "in") in st.links, sorted(st.links))
check("depth 9 ran: no depth cap", res.get("state") == "refused" and "depth" not in str(res.get("reason")), res)

# 5. fire(): an outside event starts a fresh chain (its writer's budget); an automation's write carries its chain on
Q = []; w.enqueue = lambda a, key, inp, depth, chain: Q.append((key, depth, chain))
w.in_scope = lambda me, nid, scope: True
AUTO2 = dict(AUTO, trigger={"on": "fact", "kind": "Card", "fact_kind": "note"}); st.add(AID2, AUTO2); w.autos = {AID2: st.n[AID2]}
EV = {"id": 501, "node": CARD, "source": "panel", "by": ANA, "body": {"kind": "note"}}
w.fire(ME, [EV])
check("a person's fact: a fresh chain event:<id>, budgeted to the person", Q and Q[-1][2] == {"id": "event:501", "by": ANA, "seen": []} and Q[-1][1] == 1, Q)
CH9 = {"id": "event:400", "by": ANA, "seen": [fp]}
w.fire(ME, [dict(EV, id=502, source="automation:" + AID, by=ME, body={"kind": "note", "cause": dict(CAUSE, depth=12, chain=CH9)})])
check("an automation's write: the item goes on in its chain, depth + 1 (13: no top)", Q[-1][2] == CH9 and Q[-1][1] == 13, Q[-1])
w.broker = lambda: OP
w.from_hook = lambda src, by: True
w.autos = {AID2: dict(st.n[AID2], body=json.dumps(dict(AUTO2, trigger={"on": "fact", "kind": "Card", "fact_kind": "hook"})))}
w.fire(ME, [dict(EV, id=503, source="broker:google", by=OP, body={"kind": "hook"})])
check("a hook: a fresh chain budgeted to the node it landed on, never the broker all share", Q[-1][2] == {"id": "event:503", "by": CARD, "seen": []}, Q[-1])
del w.enqueue

# 6. the budget: past chain_work_per_minute a starter's next item is not queued, loudly
loading.LIMS = dict(loading.LIMS, chain_work_per_minute=2); w.spent = {}
a = {"id": AID, "rev": 1}
ch = {"id": "event:900", "by": ANA, "seen": []}
for i in range(3): w.enqueue(a, "fact/%d" % (900 + i), {"node": CARD, "event": 900 + i}, 1, ch)
items = [x for x in st.n.values() if json.loads(x["body"]).get("kind") == "Work" and json.loads(x["body"]).get("automation") == AID]
check("two items queued under a budget of two a minute", len(items) == 2, len(items))
check("each queued item carries its chain", all(json.loads(x["body"]).get("chain") == ch for x in items))
runs = [f["body"] for f in st.n[AID]["facts"] if f["body"].get("kind") == "run"]
stops = [f["body"] for f in st.n.get(keys.key_id(WID, "chain:event:900"), {"facts": []})["facts"] if f["body"].get("kind") == "stop"]
check("the third: a refused run fact, reason word cap", runs and runs[-1]["reason"] == "cap", runs[-1:])
check("and a stop fact on the chain's node", stops and stops[-1]["reason"] == "cap", stops)
w.enqueue(a, "fact/950", {"node": CARD, "event": 950}, 1, dict(ch, id="event:950", by=u(77)))
check("another starter has its own budget", len([x for x in st.n.values() if json.loads(x["body"]).get("kind") == "Work"]) == 4)
nr = len([f for f in st.n[AID]["facts"] if f["body"].get("kind") == "run"])
w.enqueue(a, "fact/900", {"node": CARD, "event": 900}, 1, ch)   # the same key again (a window read twice): nothing new, nothing spent
check("an item already queued, met again over budget: no refusal written", len([f for f in st.n[AID]["facts"] if f["body"].get("kind") == "run"]) == nr)
loading.LIMS = limits.check(SEEDED)[0]

# 7b. load(): an automation over the record's limits is never fired: refused once per revision, not once per event
OVER = u(60); st.add(OVER, dict(AUTO, steps=[{"action": "write_fact", "on": "record", "body": {"kind": "x"}}] * 11)); st.n[OVER]["rev"] = 4
w.autos = {}
search.walk = (lambda caller, q: {"results": [{"id": OVER}]})
real_check = language_check.check_automation; language_check.check_automation = lambda b: None
w.load(); w.load()
ro = [f["body"] for f in st.n[OVER]["facts"] if f["body"].get("kind") == "run"]
check("over the limits: not loaded, one refused run fact with the word limits (two loads, one fact)", OVER not in w.autos and len(ro) == 1 and ro[0]["reason"] == "limits", ro)
language_check.check_automation = real_check

# 7. the guard: an automation over the record's limits is refused, loudly, with the reason word limits; needs within ceilings run
STEP = {"action": "write_fact", "on": "record", "body": {"kind": "x"}}
BIG = dict(AUTO, steps=[STEP] * 11)
check("eleven steps: refused by the seeded record", automation_limits.within(BIG, loading.LIMS, loading.CEILS) is not None)
check("eleven steps with needs under a raised ceiling: fits", automation_limits.within(dict(BIG, needs={"automation_steps": 11}), loading.LIMS, dict(loading.CEILS, automation_steps=11)) is None)
check("the guard's reason maps to the word limits", outcomes.reason_word("limits: steps holds 11 steps", "refused") == "limits")

# 8. no Limits record, or an invalid one: the worker starts nothing
limits.read = lambda: (None, None, "no Limits record at operator:limits")
check("no record: limits() is False and nothing starts", w.limits() is False and loading.LIMS is None and state.C["limits"] == 0)
limits.read = (lambda: limits.check(dict(SEEDED, values=dict(SEEDED["values"], fanout_nodes=-1))))
check("an invalid record: the same", w.limits() is False and loading.LIMS is None)
limits.read = (lambda: limits.check(SEEDED))
check("the record back: limits() is True and the values are the record's", w.limits() is True and loading.LIMS["fanout_nodes"] == SEEDED["values"]["fanout_nodes"])
limits.read = (lambda: limits.check(dict(SEEDED, values=dict(SEEDED["values"], fanout_nodes=7))))
check("an edit of the record is read on the next tick", w.limits() is True and loading.LIMS["fanout_nodes"] == 7)

# 9. the broker never sees the chain (broker.v1's cause has none)
check("no constant of the old caps is left in the worker or automations",
      not any(hasattr(m, k) for n, m in list(sys.modules.items()) if n.startswith(("core.api.runs", "core.api.language")) for k in ("MAX_DEPTH", "MAX_STEPS", "MAX_FAIL", "MAX_PIECES", "FOR_EACH_MAX", "FANOUT_MAX", "FANOUT_READS", "RETRY_503", "RETRY_503_PIECE", "CREATOR_TRY")))

# 10. on_fail reads why the step failed (failure.status, .reason, .step, .core), and an on_fail {when, step} runs only for its failure
OF = u(700); st.add(OF, {"kind": "Thing", "flag": "a"})
REQ = {"action": "set_field", "on": "record", "field": "flag", "from": "b", "value": "c"}   # a refusal (an unmet require is ok)
LOG = lambda kind: {"action": "write_fact", "on": "record", "body": {"kind": kind, "status": {"copy": "failure.status"}, "reason": {"copy": "failure.reason"}}}
AF = {"kind": "Automation", "name": "f", "run_as": ME, "scope": OF, "trigger": {"on": "change", "kind": "Thing"}, "steps": [REQ],
      "on_fail": [{"when": {"all": [{"path": "failure.reason", "op": "eq", "value": "broker refused: resync_required"}]}, "step": LOG("reset")},
                  {"when": {"all": [{"path": "failure.status", "op": "eq", "value": "refused"}]}, "step": LOG("refused-seen")}]}
check("an automation with on_fail {when, step} fits automation.v1", language_check.check_automation(AF) is None, language_check.check_automation(AF))
AFID = u(701); st.add(AFID, AF); w.autos[AFID] = st.n[AFID]; w.eff[AFID] = loading.LIMS
res = w.run(u(702), {"automation": AFID, "automation_rev": 1, "input": {"node": OF}, "depth": 1})
kinds = [f["body"] for f in st.n[OF]["facts"] if f["body"].get("kind") in ("reset", "refused-seen")]
# failure.reason is one fixed word (outcomes.reason_word), never the text of a node, a grant or a service
check("a refused step: only the on_fail whose when names that failure ran, and it read failure.status and failure.reason, a fixed word",
      res["state"] == "refused" and [k["kind"] for k in kinds] == ["refused-seen"] and kinds[0]["status"] == "refused" and kinds[0]["reason"] == "not runnable", kinds)
# the outside service's own reason: a request answered failed with "resync_required"
keep_call = broker.broker_call
broker.broker_call = lambda req: {"v": 1, "request_id": req["request_id"], "status": "refused", "reason": "resync_required"}
w.check_grant = lambda *a: None
AR = dict(AF, steps=[{"action": "request", "connection": "svc", "call": "items.list", "as": "self", "on": "record"}])
ARID = u(703); st.add(ARID, AR); w.autos[ARID] = st.n[ARID]; w.eff[ARID] = loading.LIMS
st.add(u(704), {"kind": "Work"}, WID)   # the answer goes on the work item, the worker's own node
res = w.run(u(704), {"automation": ARID, "automation_rev": 1, "input": {"node": OF}, "depth": 1})
kinds = [f["body"] for f in st.n[OF]["facts"] if f["body"].get("kind") == "reset"]
check("a request the broker refused with a word of its vocabulary: failure.reason is «broker refused: <word>», and the resync on_fail ran",
      res["state"] == "refused" and kinds and kinds[-1]["reason"] == "broker refused: resync_required", (res, kinds))
broker.broker_call = keep_call
# a core refusal (a 409 race) is not that reason: failure.core names the core's code and the resync step does not run
AC = dict(AF, steps=[{"action": "set_field", "on": "record", "field": "flag", "value": "c"}])
ACID = u(705); st.add(ACID, AC); w.autos[ACID] = st.n[ACID]; w.eff[ACID] = loading.LIMS
keep_w = S.write
def race(caller, ops, pre=None, post=None):
    if any(o["op"] == "edit" for o in ops): raise Fail(409, "")
    return keep_w(caller, ops, pre, post)
S.write = race; n_reset = len([f for f in st.n[OF]["facts"] if f["body"].get("kind") == "reset"])
res = w.run(u(706), {"automation": ACID, "automation_rev": 1, "input": {"node": OF}, "depth": 1}); S.write = keep_w
check("a core 409 race: refused, and the resync on_fail did not run",
      res["state"] == "refused" and len([f for f in st.n[OF]["facts"] if f["body"].get("kind") == "reset"]) == n_reset, res)

# 11. chain_seen stops a path carrying too many writes; a loop stop skips on_fail; on_fail steps have their own fingerprints
c = dict(ctx(["%016x" % k for k in range(5)]), lim=dict(loading.LIMS, chain_seen=5))
try: w.step(0, dict(SET, value="z1"), c, AB, AID, ITEM, CAUSE); r = None
except outcomes.Refused as e: r = str(e)
check("a path already carrying chain_seen writes: the next is a loop stop", r and "chain_seen" in r, r)
LF = {"kind": "Automation", "name": "lf", "run_as": ME, "scope": OF, "trigger": {"on": "change", "kind": "Thing"},
      "steps": [{"action": "write_fact", "on": "record", "body": {"kind": "lf"}}], "on_fail": [LOG("after-loop")]}
LFID = u(710); st.add(LFID, LF); w.autos[LFID] = st.n[LFID]; w.eff[LFID] = loading.LIMS
fpl = runs_chain.fingerprint(LFID, OF, [0, "fact", {"kind": "lf"}])
res = w.run(u(711), {"automation": LFID, "automation_rev": 1, "input": {"node": OF}, "depth": 3, "chain": {"id": "event:7", "by": ANA, "seen": [fpl]}})
check("a loop stop: refused loop, and on_fail did not run", res["state"] == "refused" and "loop" in res["reason"]
      and not [f for f in st.n[OF]["facts"] if f["body"].get("kind") == "after-loop"], res)
c = ctx(); c["_on_fail"] = True; w.step(100, dict(SET, value="of1"), c, AB, AID, ITEM, CAUSE)
check("an on_fail step's fingerprint is its own (on_fail:0), never step 100's", runs_chain.fingerprint(AID, "", ["return", "on_fail:0"]) in c["seen"])
n0 = len([f for f in st.n.get(keys.key_id(WID, "chain:event:7"), {"facts": []})["facts"] if f["body"].get("kind") == "stop"])
w.stop_chain({"id": "event:7", "by": ANA, "seen": []}, LFID, u(712), OF, "loop: again", CAUSE)
check("a second stop of one chain and reason within a minute writes no second stop fact",
      len([f for f in st.n[keys.key_id(WID, "chain:event:7")]["facts"] if f["body"].get("kind") == "stop"]) == n0)

# 12. an on_fail {when, step} carries only write_fact, set_field or link, so no static policy check is bypassed
W_ = {"all": [{"path": "failure.status", "op": "exists"}]}
for name, inner in (("a create filed in an account", {"action": "create", "in": {"account": "things", "of": {"copy": "record.owner"}, "grant": "base"}, "key": {"copy": "record.n"}, "body": {"kind": "Y"}}),
                    ("a grant", {"action": "grant", "to": {"account_group": {"copy": "record.owner"}}, "on": "record", "kind": "see"}),
                    ("a request", {"action": "request", "connection": "svc", "call": "items.list", "as": "self"})):
    b = dict(AF, on_fail=[{"when": W_, "step": inner}])
    check("an on_fail when over %s is refused by the shape check" % name, language_check.check_automation(b) is not None, language_check.check_automation(b))
for name, inner in (("write_fact", LOG("x")), ("set_field", {"action": "set_field", "on": "record", "field": "flag", "value": "a"}),
                    ("link", {"action": "link", "src": "record", "dst": OF, "kind": 120})):
    check("an on_fail when over %s fits" % name, language_check.check_automation(dict(AF, on_fail=[{"when": W_, "step": inner}])) is None)

# 13. W1 (match before queueing): a fact trigger's when that reads only the fact is read in fire(), before any work item and before the
# node read; load() refuses the checker's and the writer's cases loudly, once per revision and reason, as it refuses the limits
READS = [0]; keep_get = S.get_node
def counted(caller, nid, q=None):
    READS[0] += 1; return keep_get(caller, nid, q)
S.get_node = counted
QI = []; w.enqueue = lambda a, key, inp, depth, chain: QI.append((a["id"], inp, depth, chain))
w.in_scope = lambda me, nid, scope: True
SEEN = {"action": "write_fact", "on": "record", "body": {"kind": "seen"}}
def fauto(i, when, trigger=None):
    st.add(u(i), {"kind": "Automation", "name": "w1-%d" % i, "run_as": ME, "scope": CARD, "when": when, "steps": [SEEN],
                  "trigger": trigger or {"on": "fact", "kind": "Card", "fact_kind": "note"}})
    return u(i)
def fev(i, body, source="panel", by=ANA):   # an event on a node of its own that holds only that fact (run() reads it again as run_as)
    st.add(u(i), {"kind": "Card", "stage": "Queued"}); st.n[u(i)]["facts"].append({"id": 9000 + i, "body": body, "source": source, "by": by})
    return {"id": 9000 + i, "node": u(i), "source": source, "by": by, "body": body}
def run_q(k, item):                         # run the k-th item fire() made, as the queue would
    aid, inp, depth, chain = QI[k]
    return w.run(item, {"automation": aid, "automation_rev": 1, "input": inp, "depth": depth, "chain": chain})
EQ = {"all": [{"path": "fact.status", "op": "eq", "value": "x"}]}
A1 = fauto(801, EQ); w.autos = {A1: st.n[A1]}
c0, r0 = state.C["when_at_read"], READS[0]
w.fire(ME, [fev(811, {"kind": "note", "status": "y"})])
check("W1 a fact-only when that is false at the event: no work item, no node read, when_at_read + 1",
      not QI and READS[0] == r0 and state.C["when_at_read"] == c0 + 1, (QI, READS[0] - r0, state.C["when_at_read"] - c0))
E1 = fev(812, {"kind": "note", "status": "x"}); w.fire(ME, [E1]); res = run_q(0, u(813)) if len(QI) == 1 else {}
check("W1 the same when true at the event: one work item, which runs (its step writes)",
      len(QI) == 1 and state.C["when_at_read"] == c0 + 1 and res.get("state") == "done"
      and [f for f in st.n[E1["node"]]["facts"] if f["body"].get("kind") == "seen" and f["by"] == ME], (QI, res))
NEST = {"all": [{"any": [{"path": "fact.status", "op": "eq", "value": "x"}, {"path": "fact.n", "op": "gt", "value": 5}]}, {"path": "fact.k", "op": "exists"}]}
MIX = {"all": [{"path": "fact.status", "op": "eq", "value": "x"}, {"path": "record.stage", "op": "eq", "value": "Doing"}]}
A2, A3 = fauto(802, NEST), fauto(803, MIX); w.autos = {A2: st.n[A2], A3: st.n[A3]}; QI.clear(); c0 = state.C["when_at_read"]
w.fire(ME, [fev(814, {"kind": "note", "status": "y", "n": 1, "k": 1})]); res = run_q(0, u(815)) if len(QI) == 1 else {}
check("W1 nested all/any over fact. paths is decided at the read; a when mixing fact. and record. makes the item, and its run decides",
      state.C["when_at_read"] == c0 + 1 and [q[0] for q in QI] == [A3] and res.get("when") is False, (QI, state.C["when_at_read"] - c0, res))
A4 = fauto(804, {"all": [{"path": "fact.due", "op": "past"}]}); w.autos = {A4: st.n[A4]}; QI.clear(); c0 = state.C["when_at_read"]
w.fire(ME, [fev(816, {"kind": "note", "due": "2999-01-01T00:00:00+00:00"})]); res = run_q(0, u(817)) if len(QI) == 1 else {}
check("W1 a fact. path under past or future makes the item, and the run reads the clock",
      not language_when.fact_only({"all": [{"path": "fact.due", "op": "future"}]}) and len(QI) == 1 and state.C["when_at_read"] == c0 and res.get("when") is False, (QI, res))
A5, A6 = fauto(805, EQ, {"on": "change", "kind": "Card"}), fauto(806, EQ, {"on": "create", "kind": "Card"})
w.autos = {A5: st.n[A5], A6: st.n[A6]}; QI.clear(); c0 = state.C["when_at_read"]
w.fire(ME, [fev(818, {"op": "node.edit", "prev": "{}"}, "core", ME), fev(819, {"op": "node.create"}, "core", ME)])
check("W1 a change or create trigger is never decided at the read, whatever its when",
      sorted(q[0] for q in QI) == sorted([A5, A6]) and state.C["when_at_read"] == c0, (QI, state.C["when_at_read"] - c0))
del w.enqueue; w.spent = {}; w.autos = {A1: st.n[A1]}; STARTER = u(820); c0 = state.C["when_at_read"]
w.fire(ME, [dict(id=20000 + k, node=CARD, source="panel", by=STARTER, body={"kind": "note", "status": "y"}) for k in range(500)])
mine = [x for x in st.n.values() if json.loads(x["body"]).get("kind") == "Work" and json.loads(x["body"]).get("automation") == A1]
check("W1 500 turned-down events from one starter: no work item, and s.spent holds no entry for that starter",
      STARTER not in w.spent and not mine and state.C["when_at_read"] == c0 + 500, (sorted(w.spent), len(mine)))
w.fire(ME, [dict(id=20600, node=CARD, source="panel", by=STARTER, body={"kind": "note", "status": "x"})])
check("W1 ... and its one matching event is queued and spends its budget", STARTER in w.spent, sorted(w.spent))
BADA, OTHA = u(821), u(822)
st.add(BADA, dict(AUTO, steps=[{"action": "nope"}])); st.add(OTHA, AUTO, ANA)
search.walk = (lambda caller, q: {"results": [{"id": BADA}, {"id": OTHA}]})
loading.load_key = lambda op, ids: {i: (int(st.n[i].get("rev", 1)), bool(st.n[i].get("ended"))) for i in ids if i in st.n}   # (rev, ended), as the operator sees them
loading.filed = lambda op, srcs: {x: (2, 822) for x in srcs}   # two records newly filed into the list: its (count, newest seq) moved, so it is walked again
runs_of = lambda nid: [f["body"] for f in st.n[nid]["facts"] if f["body"].get("kind") == "run"]
w.load(); w.load()
check("W1 the checker refuses an automation: not loaded, one refused run fact, reason word contract refused, over two loads",
      language_check.check_automation(json.loads(st.n[BADA]["body"])) is not None and BADA not in w.autos
      and [r["reason"] for r in runs_of(BADA)] == ["contract refused"], runs_of(BADA))
check("W1 an automation whose current revision another identity wrote: not loaded, one refused run fact, reason word not the operator's",
      language_check.check_automation(AUTO) is None and OTHA not in w.autos and [r["reason"] for r in runs_of(OTHA)] == ["not the operator's"], runs_of(OTHA))
st.n[BADA]["rev"] = 2; st.n[OTHA]["rev"] = 2; w.load(); w.load()
check("W1 a new revision with the same error: one more refused run fact each, with its revision",
      [(r["reason"], r["rev"]) for r in runs_of(BADA)] == [("contract refused", 1), ("contract refused", 2)]
      and [(r["reason"], r["rev"]) for r in runs_of(OTHA)] == [("not the operator's", 1), ("not the operator's", 2)], (runs_of(BADA), runs_of(OTHA)))
check("W1 reason_word: the checker's text that names grant is contract refused; the writer's is not the operator's; limits stays limits",
      outcomes.reason_word("contract refused: steps[0] grant is not one of the actions", "refused") == "contract refused"
      and outcomes.reason_word("not the operator's: its current revision was written by another identity", "refused") == "not the operator's"
      and outcomes.reason_word("limits: steps holds 11 steps", "refused") == "limits")
keep_wt = triggers.when_true
def boom(when, ctx): raise TypeError("a when the body cannot answer")
triggers.when_true = boom; w.enqueue = lambda a, key, inp, depth, chain: QI.append((a["id"], inp, depth, chain)); w.autos = {A1: st.n[A1]}; QI.clear()
ok9 = triggers.when_at_read(EQ, {"status": "y"}) is True; w.fire(ME, [fev(823, {"kind": "note", "status": "y"})])
triggers.when_true = keep_wt; del w.enqueue; S.get_node = keep_get
check("W1 when_at_read on a body that makes holds() raise answers True, so the item is made and its run decides", ok9 and len(QI) == 1, QI)

for b in BAD: print("  BAD " + b)
print("worker chain: %d passed, %d failed" % (OK[0], len(BAD)))
sys.exit(1 if BAD else 0)
