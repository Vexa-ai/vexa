"""The run fact's wrote: how many ops a run's steps applied, summed over its steps, run for real
in the worker (Worker.run, last_run, act, applied) against an in-memory stand-in core that answers as core/api/records/batch.py write() does:
a node at a key already there answers one result marked existing and the whole batch is rolled back; the same link again is 409; an
end of an ended node answers end null. A run that applies n ops says wrote n; one whose every write is a repeat says 0; a refused or
failed run says 0 (its earlier steps stay applied: each step is its own transaction); a false automation when files no run fact.

  python3 core/tests/api/runs/test_wrote.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.language import check as language_check
from core.api.language import clock
from core.api.records import keys
from core.api.records import limits
from core.api.request import context
from core.api.runs import loading
from core.api.runs import steps as runs_steps
from core.api.runs import worker
from core.tests.api.stand_in import stand_in
import copy, itertools, json, os, sys, types

ROOT = BRAIN

OP = "99999999-9999-4999-8999-999999999999"; ME = "11111111-1111-4111-8111-111111111111"
OK = [0]; BAD = []
def check(name, c, got=None):
    if c: OK[0] += 1
    else: BAD.append("%s: %s" % (name, json.dumps(got, default=str)[:600]))
def u(i): return "%08x-0000-4000-8000-%012x" % (i, i)


class Fail(Exception):
    def __init__(s, status, msg=""): super().__init__(msg); s.status = status


class Store:
    """nodes, facts, links, ends; one write is all or none, as the core's"""
    def __init__(s): s.n = {}; s.links = set(); s.ended = set(); s.fid = itertools.count(1); s.fail_on = None
    def add(s, nid, body, by=OP): s.n[nid] = {"id": nid, "body": json.dumps(body), "rev": 1, "by": by, "facts": []}
    def get_node(s, caller, nid, q=None):
        if nid not in s.n: raise Fail(404)
        x = copy.deepcopy(s.n[nid]); x["can_change"] = True
        x["links"] = [{"id": d, "dir": "out", "kind": k} for (a, d, k) in s.links if a == nid]
        ks = q["fact_kinds"][0].split(",") if q and "fact_kinds" in q else None
        x["facts"] = [f for f in reversed(x["facts"]) if ks is None or f["body"].get("kind") in ks]
        return x
    def write(s, caller, ops, pre=None, post=None):
        if s.fail_on and s.fail_on(ops): raise Fail(503, "busy")
        keep = copy.deepcopy((s.n, s.links, s.ended)); out, named = [], {}
        for o in ops:
            if o["op"] == "node":
                nid = keys.key_id(caller, o["key"])
                if nid in s.n:                                    # a repeat: one answer, existing; the whole batch rolled back
                    s.n, s.links, s.ended = keep; return [{"id": nid, "rev": s.n[nid]["rev"], "existing": True}]
                s.add(nid, o["body"], caller); named[o.get("as")] = nid; out.append({"id": nid, "rev": 1})
            elif o["op"] == "link":
                k = (named.get(o["src"], o["src"]), named.get(o["dst"], o["dst"]), o["kind"])
                if k in s.links: s.n, s.links, s.ended = keep; raise Fail(409)
                s.links.add(k); out.append({"src": k[0], "dst": k[1], "kind": k[2]})
            elif o["op"] == "fact":
                nid = named.get(o["node"], o["node"])
                if nid not in s.n: s.n, s.links, s.ended = keep; raise Fail(404)
                f = next(s.fid); s.n[nid]["facts"].append({"id": f, "body": o["body"], "source": o["source"], "by": caller}); out.append({"node": nid, "id": f})
            elif o["op"] == "edit":
                n = s.n[o["id"]]
                if n["rev"] != o["rev"]: s.n, s.links, s.ended = keep; raise Fail(409)
                n["body"] = json.dumps(o["body"]); n["rev"] += 1; out.append({"id": o["id"], "rev": n["rev"]})
            elif o["op"] == "end":
                f = None if o["id"] in s.ended else next(s.fid); s.ended.add(o["id"]); out.append({"id": o["id"], "end": f})
        return out


st = Store()
S = types.SimpleNamespace(get_node=st.get_node, write=st.write, Fail=Fail, seedkeys=keys, op_writer=lambda by: by == OP,
                          AGENT=types.SimpleNamespace(v=None), kind_of=lambda k: k)
sys.path.insert(0, os.path.join(BRAIN, "shared", "stand")); from fixtures.limits import limits_record   # noqa: E402 (brain/shared/stand/)
loading.LIMS, loading.CEILS, _ = limits.check(limits_record())
stand_in(S)
keys.OPERATOR = OP
w = worker.Worker(OP)
WID = keys.key_id(OP, "core:worker"); w.wid = WID
CARD, BOX, OTHER, AID = u(1), u(2), u(3), u(4)
st.add(CARD, {"kind": "Card", "stage": "Queued"}); st.add(BOX, {"kind": "Collection"}); st.add(OTHER, {"kind": "Card"})
N = itertools.count(100)


def run(steps, when=None):
    """one claimed item through Worker.run, as work() sets it up -> (what run answers, the run fact it filed or None)"""
    body = {"kind": "Automation", "name": "t", "run_as": ME, "trigger": {"on": "change", "kind": "Card"}, "steps": steps}
    if when is not None: body["when"] = when
    st.add(AID, body); w.autos[AID] = dict(st.n[AID]); w.eff.pop(AID, None)
    item = u(next(N)); st.add(item, {"kind": "Work"})
    ib = {"automation": AID, "automation_rev": 1, "trigger": "t", "input": {"node": CARD}, "depth": 1}
    n0 = len(st.n[AID]["facts"])
    context.LOCAL.started, context.LOCAL.writes, context.LOCAL.applied, context.LOCAL.run_as, context.LOCAL.item = clock.now_text(), 0, 0, None, item
    r = w.run(item, ib)
    new = [f["body"] for f in st.n[AID]["facts"][n0:] if f["body"].get("kind") == "run"]
    return r, (new[-1] if new else None)


def fits(b): return language_check.check("automation.schema.json#/$defs/run", b) is None


FACT = {"action": "write_fact", "on": "record", "body": {"kind": "note", "text": "x"}}
MAKE = {"action": "create", "in": BOX, "key": "row-1", "body": {"kind": "Row"}}
SET = {"action": "set_field", "on": "record", "field": "stage", "value": "Doing"}
LINK = {"action": "link", "src": "record", "dst": OTHER, "kind": 120}
END = {"action": "end", "on": OTHER, "reason": "done"}

# 1. done with writes, summed over the steps: a create (its node and its link: 2), a set_field (1), a fact (1), a link (1), an end (1)
r, f = run([MAKE, SET, FACT, LINK, END])
check("done with writes: wrote is the ops its steps applied, summed over its steps (2 + 1 + 1 + 1 + 1)", r["state"] == "done" and f and f["wrote"] == 6, (r, f))
check("...writes stays what it was: the node and edit ops sent (create's node, set_field's edit)", f and f["writes"] == 2, f)
check("...the run fact fits automation.v1", f and fits(f), language_check.check("automation.schema.json#/$defs/run", f or {}))
# 2. done, every write a repeat: the create at the same key (existing), the same value (no edit), the same link again, an ended node
r, f = run([MAKE, SET, LINK, END])
check("done, every write a no-op repeat: wrote 0", r["state"] == "done" and f and f["wrote"] == 0, (r, f))
check("...though it sent ops (writes counts the create's node again)", f and f["writes"] == 1, f)
# 2b. a set_field alone, the same value twice: the first run wrote 1; the second leaves the node as it was, so set_field sends no
# edit at all (worker.py set_field: b == body_of(n), nothing written) and the run wrote 0
SET2 = dict(SET, value="Review"); rev0 = st.n[CARD]["rev"]
r1, f1 = run([SET2]); r2, f2 = run([SET2])
check("set_field, the same value twice: the first run wrote 1, the second wrote 0 and sent no edit",
      f1 and f1["wrote"] == 1 and f2 and f2["state"] == "done" and f2["wrote"] == 0 and f2["writes"] == 0 and st.n[CARD]["rev"] == rev0 + 1, (f1, f2))
# 3. a multi-step run that mixes: one repeat, one new fact, one new create
r, f = run([MAKE, FACT, dict(MAKE, key="row-2")])
check("a multi-step run sums only what applied: 0 + 1 + 2", r["state"] == "done" and f and f["wrote"] == 3, (r, f))
# 4. a false when: nothing runs and no run fact is filed (unchanged); nothing was written either
n0 = len(st.n[CARD]["facts"])
r, f = run([FACT], when={"all": [{"path": "record.stage", "op": "eq", "value": "Never"}]})
check("a false when: no step runs, no run fact (as before), nothing written", r.get("when") is False and f is None and len(st.n[CARD]["facts"]) == n0, (r, f))
# 5. refused after a step that applied: wrote 0, the earlier step's write stays (a set_field whose from does not hold; an unmet
# require is no longer a refusal: test_outcome.py)
REQ = {"action": "set_field", "on": "record", "field": "stage", "from": "Never", "value": "x"}
n0 = len(st.n[CARD]["facts"])
r, f = run([FACT, REQ])
check("refused: wrote 0", r["state"] == "refused" and f and f["state"] == "refused" and f["wrote"] == 0 and fits(f), (r, f))
check("...the step before it stays applied (its own transaction): the fact is there", len(st.n[CARD]["facts"]) == n0 + 1)
# 6. failed mid-run (the core answers 503 on the second write step): wrote 0, the first step's fact stays
n0 = len(st.n[CARD]["facts"])
st.fail_on = lambda ops: ops[0].get("op") == "node" and ops[0].get("key") == "row-3"
r, f = run([FACT, dict(MAKE, key="row-3"), FACT]); st.fail_on = None
check("failed mid-run: wrote 0", r["state"] == "failed" and f and f["state"] == "failed" and f["wrote"] == 0 and fits(f), (r, f))
check("...the first step stays applied, the step after the failure never ran", len(st.n[CARD]["facts"]) == n0 + 1)
# 7. the contract: a refused or failed run fact saying it wrote is refused; an old run fact with no wrote still fits
check("contract: a failed run with wrote 1 is refused", not fits(dict(f, wrote=1)))
check("contract: a run fact with no wrote still fits", fits({k: v for k, v in f.items() if k != "wrote"}))
# 8. applied() alone
check("applied: an existing answer is 0 (the batch rolled back)", runs_steps.applied([{"op": "node"}, {"op": "link"}], [{"id": CARD, "existing": True}]) == 0)
check("applied: an end of an ended node is 0, an unend of one not ended is 0", runs_steps.applied([{"op": "end"}, {"op": "unend"}], [{"end": None}, {"unend": None}]) == 0)
check("applied: every op of a committed batch otherwise", runs_steps.applied([{"op": "node"}, {"op": "link"}, {"op": "end"}], [{"id": CARD}, {}, {"end": 9}]) == 3)

print("\n".join(BAD))
print("worker wrote: %d green, %d red" % (OK[0], len(BAD)))
sys.exit(1 if BAD else 0)
