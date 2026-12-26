"""Automation.v1 each_linked (a step's target fanned out over one link kind), run for real in the worker against
an in-memory stand-in of brain-api's get_node (ends, link_kind, ends_kinds, links_after paging, per-caller visibility) and write
(per-caller change, a refusal per node). The database's own check is proven on the image by shared/deploy/proofs/test/worker_test.py (F1-F6).

  python3 core/tests/api/runs/test_fanout.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.language import check as language_check
from core.api.records import keys
from core.api.records import limits
from core.api.records import nodes
from core.api.runs import fan_out
from core.api.runs import loading
from core.api.runs import outcomes
from core.api.runs import triggers
from core.api.runs import worker
from core.tests.api.stand_in import stand_in
import copy, itertools, json, os, sys, types

ROOT = BRAIN

OP = "99999999-9999-4999-8999-999999999999"; ME = "11111111-1111-4111-8111-111111111111"
OK = [0]; BAD = []
def check(name, c, got=None):
    if c: OK[0] += 1
    else: BAD.append("%s: %s" % (name, json.dumps(got, default=str)[:500]))


class Fail(Exception):
    def __init__(s, status, msg=""): super().__init__(msg); s.status = status


class Store:
    def __init__(s): s.n = {}; s.links = []; s.fid = itertools.count(1); s.hidden = set(); s.deny = set(); s.reads = []
    def add(s, nid, body): s.n[nid] = {"id": nid, "body": json.dumps(body), "rev": 1, "by": OP, "facts": []}
    def link(s, a, b, k): s.links.append((a, b, k))
    def get_node(s, caller, nid, q=None):
        q = q or {}; s.reads.append((caller, nid, copy.deepcopy(q)))
        if nid not in s.n or (caller == ME and nid in s.hidden): raise Fail(404)
        x = copy.deepcopy(s.n[nid]); x["can_change"] = not (caller == ME and nid in s.deny)
        lk = q.get("link_kind", [None])[0]; ek = (q.get("ends_kinds", [""])[0] or "").split(",")
        ls = [{"id": b, "kind": k, "dir": "out"} for a, b, k in s.links if a == nid] + [{"id": a, "kind": k, "dir": "in"} for a, b, k in s.links if b == nid]
        ls = [l for l in ls if (lk is None or l["kind"] == int(lk)) and not (caller == ME and l["id"] in s.hidden)]
        ls.sort(key=lambda l: ({"out": 0, "in": 1}[l["dir"]], l["kind"], l["id"]))
        for l in ls: l["node"] = {"id": l["id"], "body": s.n[l["id"]]["body"], "rev": 1}
        if q.get("ends_kinds"): ls = [l for l in ls if json.loads(l["node"]["body"]).get("kind") in ek]
        la = q.get("links_after", [None])[0]
        if la: d, k, i = la.split(":"); ls = [l for l in ls if ({"out": 0, "in": 1}[l["dir"]], l["kind"], l["id"]) > ({"out": 0, "in": 1}[d], int(k), i)]
        lim = int(q.get("links_limit", ["1000"])[0])
        x["links"] = ls[:lim]; x["links_next"] = ("%s:%s:%s" % (ls[lim - 1]["dir"], ls[lim - 1]["kind"], ls[lim - 1]["id"])) if len(ls) > lim else None
        if not q.get("ends"): [l.pop("node") for l in x["links"]]
        return x
    def write(s, caller, ops, pre=None, post=None):
        for o in ops:
            if o["op"] == "fact":
                if caller == ME and (o["node"] in s.deny or o["node"] in s.hidden): raise Fail(403)
                s.n[o["node"]]["facts"].append({"id": next(s.fid), "body": o["body"], "source": o["source"], "by": caller})
            elif o["op"] == "edit":
                if caller == ME and o["id"] in s.deny: raise Fail(403)
                n = s.n[o["id"]]
                if n["rev"] != o["rev"]: raise Fail(409)
                n["body"] = json.dumps(o["body"]); n["rev"] += 1
        return [{}]


st = Store()
S = types.SimpleNamespace(get_node=st.get_node, write=st.write, Fail=Fail, seedkeys=keys, op_writer=lambda by: by == OP, AGENT=types.SimpleNamespace(v=None))
sys.path.insert(0, os.path.join(BRAIN, "shared", "stand")); from fixtures.limits import limits_record   # noqa: E402 (brain/shared/stand/)
loading.LIMS, loading.CEILS, _ = limits.check(limits_record())
stand_in(S)
w = worker.Worker(OP)
CAUSE = {"automation": "a", "rev": 1, "item": "I", "depth": 1}
def u(i): return "%08x-0000-4000-8000-%012x" % (i, i)
CARD, ITEM = u(1), u(2)
st.add(CARD, {"kind": "Card", "name": "c"}); st.add(ITEM, {"kind": "Work"})
A1, A2, HID, NOTAG, CARD2, DENY, PIN = u(10), u(11), u(12), u(13), u(14), u(15), u(16)
for a in (A1, A2, HID, DENY): st.add(a, {"kind": "Person", "agent": True, "name": a})
st.add(NOTAG, {"kind": "Person", "name": "a person, not an agent"}); st.add(CARD2, {"kind": "Card", "name": "another card"})
st.add(PIN, {"kind": "Person", "agent": "true", "name": "agent as a string, not true"})
for a in (A1, A2, HID, NOTAG, CARD2, DENY, PIN): st.link(CARD, a, 114)
st.link(A1, CARD, 114)                                             # the other direction: not an out link of CARD
st.link(CARD, A1, 120)                                             # another link kind
st.hidden.add(HID); st.deny.add(DENY)
EL = {"to": "record", "link": 114, "direction": "out", "kind": "Person", "where": {"agent": True}}
STEP = {"action": "write_fact", "on": {"each_linked": EL}, "body": {"kind": "notice", "on": "finding", "text": {"copy": "fact.text"}}}
AB = {"run_as": ME, "steps": [STEP]}
CTX = lambda: {"node": CARD, "record": {"kind": "Card"}, "fact": {"kind": "finding", "text": "R2 silent 40 min"}}   # one per work item (the run makes one)
def notices(n): return [f for f in st.n[n]["facts"] if f["body"].get("kind") == "notice"]
def item_notes(op): return [f["body"] for f in st.n[ITEM]["facts"] if f["body"].get("op") == op]

# 1. the visible agents get one notice each; a hidden agent, a non-agent, a Card, a string "true", the other direction and kind: none
w.step(0, STEP, CTX(), AB, "a", ITEM, CAUSE)
check("each visible agent assigned out gets one notice", len(notices(A1)) == 1 and len(notices(A2)) == 1, (notices(A1), notices(A2)))
check("the notice copies the trigger fact, source automation:<id>, written as run_as",
      notices(A1)[0]["body"] == {"kind": "notice", "on": "finding", "text": "R2 silent 40 min"} and notices(A1)[0]["source"] == "automation:a" and notices(A1)[0]["by"] == ME, notices(A1))
check("a node run_as may not see is never reached", not notices(HID))
check("kind and where filter: a non-agent Person, a Card and agent \"true\" get nothing", not notices(NOTAG) and not notices(CARD2) and not notices(PIN))
check("all reads were run_as's", all(c == ME for c, n, q in st.reads), st.reads)
check("the read asked one link kind with ends", any(q.get("link_kind") == ["114"] and q.get("ends") == ["1"] for c, n, q in st.reads))
# 2. a node the core refuses: noted on the item, the others still written
check("the refused node got nothing and is named on the item", not notices(DENY) and [x["node"] for x in item_notes("fanout-skipped")] == [DENY], item_notes("fanout-skipped"))
# 3. a hidden `to`: refused, nothing written
before = sum(len(notices(a)) for a in (A1, A2))
try: w.step(0, dict(STEP, on={"each_linked": dict(EL, to=HID)}), CTX(), AB, "a", ITEM, CAUSE); r = None
except outcomes.Refused as e: r = str(e)
check("a `to` run_as may not see: refused", r and "may not see" in r, r)
check("and nothing written", sum(len(notices(a)) for a in (A1, A2)) == before)
# 4. every node refused: the step is refused
ONLY = u(20); st.add(ONLY, {"kind": "Card"}); st.link(ONLY, DENY, 114)
try: w.step(0, dict(STEP, on={"each_linked": dict(EL, to=ONLY)}), CTX(), AB, "a", ITEM, CAUSE); r = None
except outcomes.Refused as e: r = str(e)
check("when every node refuses, the step is refused", r is not None, r)
# 5. no node linked: nothing written, not refused
NONE = u(21); st.add(NONE, {"kind": "Card"})
try: w.step(0, dict(STEP, on={"each_linked": dict(EL, to=NONE)}), CTX(), AB, "a", ITEM, CAUSE); r = "ok"
except outcomes.Refused as e: r = str(e)
check("no linked node: done, nothing written", r == "ok", r)
# 6. 51 agents over several pages: 50 written, the cap noted
BIG = u(30); st.add(BIG, {"kind": "Card"})
many = [u(1000 + i) for i in range(260)]
for a in many: st.add(a, {"kind": "Person", "agent": True}); st.link(BIG, a, 114)
st.reads.clear(); w.step(0, dict(STEP, on={"each_linked": dict(EL, to=BIG)}), CTX(), AB, "a", ITEM, CAUSE)
got = [a for a in many if notices(a)]
check("over 50: exactly the first 50 in link order are written", got == sorted(many)[:50], len(got))
check("the cap is noted on the item", item_notes("fanout-capped") == [{"op": "fanout-capped", "written_at_most": 50}], item_notes("fanout-capped"))
check("it stopped reading at the cap (one page)", len([1 for c, n, q in st.reads if n == BIG]) == 1, len(st.reads))
# 7. paging: 120 links of another kind's ends filtered away; a match on the second page is found
PG = u(40); st.add(PG, {"kind": "Card"})
for i in range(230): x = u(5000 + i); st.add(x, {"kind": "Person", "agent": False}); st.link(PG, x, 114)
LATE = u(9000); st.add(LATE, {"kind": "Person", "agent": True}); st.link(PG, LATE, 114)
w.step(0, dict(STEP, on={"each_linked": dict(EL, to=PG)}), CTX(), AB, "a", ITEM, CAUSE)
check("a match past the first page of links is reached", len(notices(LATE)) == 1)
# 8. set_field over direction in (Waiting returns), with from: one moved, one not Waiting left alone
DONE = u(50); st.add(DONE, {"kind": "Card", "stage": "Done"})
WA, WB = u(51), u(52)
st.add(WA, {"kind": "Card", "stage": "Waiting"}); st.add(WB, {"kind": "Card", "stage": "Building"})
st.link(WA, DONE, 106); st.link(WB, DONE, 106)
SF = {"action": "set_field", "on": {"each_linked": {"to": "record", "link": 106, "direction": "in", "kind": "Card"}}, "field": "stage", "from": "Waiting", "value": "Queued"}
w.step(0, SF, {"node": DONE, "record": {"kind": "Card"}}, {"run_as": ME, "steps": [SF]}, "a", ITEM, CAUSE)
check("set_field on each node linked in: the Waiting card moved", json.loads(st.n[WA]["body"])["stage"] == "Queued")
check("the card not holding `from` is left alone and noted", json.loads(st.n[WB]["body"])["stage"] == "Building" and any(x["node"] == WB for x in item_notes("fanout-skipped")))
# 10. one item writes at most 50 nodes over all its steps: a second step on the same item writes nothing more
IC = {"node": CARD, "record": {"kind": "Card"}, "fact": {"kind": "finding", "text": "budget"}}
B2 = u(60); st.add(B2, {"kind": "Card"})
b2 = [u(7000 + i) for i in range(30)]
for a in b2: st.add(a, {"kind": "Person", "agent": True}); st.link(B2, a, 114)
before = sum(len(notices(a)) for a in many)
w.step(0, dict(STEP, on={"each_linked": dict(EL, to=BIG)}), IC, AB, "a", ITEM, CAUSE)
w.step(1, dict(STEP, on={"each_linked": dict(EL, to=B2)}), IC, AB, "a", ITEM, CAUSE)
check("the item's budget is 50 writes over all its fan-out steps", sum(len(notices(a)) for a in many) - before == 50 and not any(notices(a) for a in b2) and IC["fanout_left"] == 0, IC.get("fanout_left"))
# 11. a transient error reading `to` is not "may not see": it fails the run (S.Fail 503 goes up)
real = st.get_node
st.get_node = lambda c, n, q=None: (_ for _ in ()).throw(Fail(503)) if n == NONE else real(c, n, q)
nodes.get_node = st.get_node
try: w.step(0, dict(STEP, on={"each_linked": dict(EL, to=NONE)}), CTX(), AB, "a", ITEM, CAUSE); r = "ok"
except Fail as f: r = f.status
except outcomes.Refused as e: r = "refused: " + str(e)
check("a 503 on the read goes up as a failure, not a refusal", r == 503, r)
st.get_node = real; nodes.get_node = real
# 12. more links than FANOUT_READS reads: "unread" on the item, not "capped"
loading.LIMS["fanout_reads"] = 1
w.step(0, dict(STEP, on={"each_linked": dict(EL, to=PG)}), {"node": CARD, "record": {}, "fact": {"text": "u"}}, AB, "a", ITEM, CAUSE)
check("links left unread are named fanout-unread", any(x.get("op") == "fanout-unread" for x in [f["body"] for f in st.n[ITEM]["facts"]]))
loading.LIMS["fanout_reads"] = 5

# 9. a schedule whose fan-out starts at record reads the trigger (refused before running, rule 9)
check("reads_trigger sees each_linked.to = record", triggers.reads_trigger({"steps": [STEP]}) is True)
check("each_linked from a fixed node does not read the trigger", triggers.reads_trigger({"steps": [{"action": "write_fact", "on": {"each_linked": dict(EL, to=BIG)}, "body": {"kind": "n"}}]}) is False)

# 14. items: the rest of a capped step goes on as its own work item (that step alone, from the cursor); at most `items` of them
NXN = u(90); st.add(NXN, {"kind": "Card"})
pn = [u(20000 + i) for i in range(120)]
for a in pn: st.add(a, {"kind": "Person", "agent": True}); st.link(NXN, a, 114)
NSTEP = {"action": "write_fact", "on": {"each_linked": dict(EL, to=NXN, items=2)}, "body": {"kind": "notice", "text": "p"}}
NAB = {"run_as": ME, "steps": [{"action": "write_fact", "on": CARD, "body": {"kind": "x"}}, NSTEP]}
AID = u(91); w.autos = {AID: {"id": AID, "rev": 1, "body": json.dumps(NAB)}}
queued = []
w.enqueue = lambda a, key, inp, depth, chain: queued.append((a["id"], key, inp, depth, chain))
IB = {"automation": AID, "automation_rev": 1, "trigger": "fact/77", "input": {"node": NXN, "event": 77, "on": "fact"}, "depth": 1}
c1 = {"node": NXN, "record": {"kind": "Card"}, "fact": {}, "item_body": IB}
w.step(1, NSTEP, c1, NAB, AID, ITEM, CAUSE)
first = [a for a in pn if notices(a)]
check("item 1 writes the first 50", first == sorted(pn)[:50], len(first))
check("one next item queued: same automation, trigger, depth 1; that step and its cursor",
      len(queued) == 1 and queued[0][0] == AID and queued[0][1] == "fact/77/next-1-2" and queued[0][3] == 1
      and queued[0][2]["next"] == {"step": 1, "after": "out:114:" + sorted(pn)[49], "n": 2} and queued[0][2]["event"] == 77, queued)
check("the next item is recorded on the item", any(x.get("op") == "fanout-next" and x.get("next") == "fact/77/next-1-2" for x in [f["body"] for f in st.n[ITEM]["facts"]]))
pg = queued[0][2]["next"]
check("next_step accepts the item it queued", fan_out.next_step(NAB, pg, loading.LIMS) == 1)
check("next_step refuses: n past items, a non-fan-out step, a bad cursor, n 1",
      fan_out.next_step(NAB, dict(pg, n=3), loading.LIMS) is None and fan_out.next_step(NAB, dict(pg, step=0), loading.LIMS) is None
      and fan_out.next_step(NAB, dict(pg, after="out:114:x"), loading.LIMS) is None and fan_out.next_step(NAB, dict(pg, n=1), loading.LIMS) is None
      and fan_out.next_step(NAB, "x", loading.LIMS) is None and fan_out.next_step(NAB, dict(pg, step=9), loading.LIMS) is None)
c2 = {"node": NXN, "record": {"kind": "Card"}, "fact": {}, "item_body": dict(IB, trigger="fact/77/next-1-2", input=queued[0][2]),
      "next": pg, "next_after": pg["after"]}
w.step(1, NSTEP, c2, NAB, AID, ITEM, CAUSE)
second = [a for a in pn if notices(a)]
check("item 2 writes the next 50, none twice", second == sorted(pn)[:100] and all(len(notices(a)) == 1 for a in second), len(second))
check("items 2 of 2: no third item, the cap noted as before", len(queued) == 1)
# a depth-2 item never goes on: the cap holds down a chain
queued.clear(); NX2 = u(96); st.add(NX2, {"kind": "Card"})
for i in range(60): x = u(40000 + i); st.add(x, {"kind": "Person", "agent": True}); st.link(NX2, x, 114)
S2 = {"action": "write_fact", "on": {"each_linked": dict(EL, to=NX2, items=2)}, "body": {"kind": "notice", "text": "d2"}}
w.autos[AID] = {"id": AID, "rev": 1, "body": json.dumps({"run_as": ME, "steps": [S2]})}
w.step(0, S2, {"node": NX2, "record": {}, "fact": {}, "item_body": dict(IB, depth=2)}, {"run_as": ME, "steps": [S2]}, AID, ITEM, CAUSE)
check("depth 2: 50 written, no next item, the refusal recorded", queued == [] and sum(1 for i in range(60) if notices(u(40000 + i))) == 50
      and any(x.get("op") == "fanout-next-refused" for x in [f["body"] for f in st.n[ITEM]["facts"]]), queued)
# no budget left (an earlier fan-out step took all 50): the step goes on from the first link
queued.clear(); NX3 = u(97); st.add(NX3, {"kind": "Card"})
for i in range(5): x = u(41000 + i); st.add(x, {"kind": "Person", "agent": True}); st.link(NX3, x, 114)
S3 = {"action": "write_fact", "on": {"each_linked": dict(EL, to=NX3, items=2)}, "body": {"kind": "notice", "text": "b0"}}
w.step(1, S3, {"node": NX3, "record": {}, "fact": {}, "item_body": IB, "fanout_left": 0}, {"run_as": ME, "steps": [STEP, S3]}, AID, ITEM, CAUSE)
check("no budget: a next item from the first link", len(queued) == 1 and queued[0][2]["next"] == {"step": 1, "after": "", "n": 2}, queued)
check("next_step accepts after \"\" (from the first link)", fan_out.next_step({"run_as": ME, "steps": [STEP, S3]}, queued[0][2]["next"], loading.LIMS) == 1)
# again of the first item: its next keys are the first's (so a repeat writes nothing), never .../again-.../next-
queued.clear()
w.step(1, S3, {"node": NX3, "record": {}, "fact": {}, "item_body": dict(IB, trigger="fact/77/again-3-3"), "fanout_left": 0}, {"run_as": ME, "steps": [STEP, S3]}, AID, ITEM, CAUSE)
check("again: the next key drops /again-", len(queued) == 1 and queued[0][1] == "fact/77/next-1-2", queued)
# an on_fail step never goes on
queued.clear()
w.step(100, S3, {"node": NX3, "record": {}, "fact": {}, "item_body": IB, "fanout_left": 0}, {"run_as": ME, "steps": [STEP, S3]}, AID, ITEM, CAUSE)
check("on_fail (index 100+): never a next item", queued == [], queued)
# items absent: today's behaviour, never a next item
queued.clear()
w.step(0, dict(STEP, on={"each_linked": dict(EL, to=NXN)}), {"node": NXN, "record": {}, "fact": {"text": "z"}, "item_body": IB}, AB, AID, ITEM, CAUSE)
check("no items: no next item (back-compatible)", queued == [])
# unread with items: goes on from the next unread link
_fr = loading.LIMS["fanout_reads"]; loading.LIMS["fanout_reads"] = 1; queued.clear()
UPG = u(95); st.add(UPG, {"kind": "Card"})
for i in range(210): x = u(30000 + i); st.add(x, {"kind": "Person", "agent": False}); st.link(UPG, x, 114)
ULATE = u(39999); st.add(ULATE, {"kind": "Person", "agent": True}); st.link(UPG, ULATE, 114)
US = {"action": "write_fact", "on": {"each_linked": dict(EL, to=UPG, items=3)}, "body": {"kind": "notice", "text": "u"}}
UAB = {"run_as": ME, "steps": [US]}; w.autos[AID] = {"id": AID, "rev": 1, "body": json.dumps(UAB)}
w.step(0, US, {"node": UPG, "record": {}, "fact": {}, "item_body": IB}, UAB, AID, ITEM, CAUSE)
check("unread: a next item from the next unread link", len(queued) == 1 and queued[0][2]["next"]["after"].startswith("out:114:") and not notices(ULATE), queued)
pu = queued[0][2]["next"]
check("next_step accepts the unread cursor (the core's own links_next)", fan_out.next_step(UAB, pu, loading.LIMS) == 0, pu)
w.step(0, US, {"node": UPG, "record": {}, "fact": {}, "item_body": IB, "next": pu, "next_after": pu["after"]}, UAB, AID, ITEM, CAUSE)
check("the unread next item reaches the late match", len(notices(ULATE)) == 1)
loading.LIMS["fanout_reads"] = _fr

# 15. items is for steps only, and never on a step that copies answer (the worker's own check; the schema cannot say it)
_el = {"to": "record", "link": 121, "direction": "in", "kind": "Task", "where": {"status": "open"}, "items": 2}
_b = {"kind": "Automation", "run_as": ME, "scope": CARD, "name": "x", "trigger": {"on": "change", "kind": "Group", "field": "state"}}
r65 = language_check.check_automation(dict(_b, steps=[{"action": "write_fact", "on": "record", "body": {"kind": "x"}}],
                              on_fail=[{"action": "set_field", "on": {"each_linked": _el}, "field": "status", "value": "closed"}]))
r66 = language_check.check_automation(dict(_b, steps=[{"action": "request", "connection": "c", "call": "x.y"},
                                         {"action": "set_field", "on": {"each_linked": _el}, "field": "status", "value": {"copy": "answer.state"}}]))
r67 = language_check.check_automation(dict(_b, steps=[{"action": "set_field", "on": {"each_linked": _el}, "field": "status", "value": {"copy": "record.state"}}]))
check("items on an on_fail step: refused", r65 and "never on_fail" in r65, r65)
check("items on a step copying answer: refused", r66 and "copies no answer" in r66, r66)
check("items on a step copying record: accepted", r67 is None, r67)
r68 = language_check.check_automation(dict(_b, steps=[{"action": "request", "connection": "c", "call": "x.y"},
                                         {"action": "require", "on": {"copy": "answer.node"}, "field": "state", "value": "open"},
                                         {"action": "set_field", "on": {"each_linked": _el}, "field": "status", "value": "closed"}]))
check("items after a require copying answer: refused", r68 and "require step before" in r68, r68)
_fs = {"action": "set_field", "on": {"each_linked": _el}, "field": "status", "value": "closed"}
r69 = language_check.check_automation(dict(_b, steps=[{"action": "request", "connection": "c", "call": "x.y"}, _fs,
                                         {"action": "require", "on": {"copy": "answer.node"}, "field": "state", "value": "open"}, dict(_fs)]))
check("the second of two identical items steps, after a require copying answer: refused", r69 and "require step before" in r69, r69)


# 16. items above the record's fanout_items: the record wins (never more next items than fanout_items)
queued.clear(); _fi = loading.LIMS["fanout_items"]; loading.LIMS["fanout_items"] = 2
NX4 = u(98); st.add(NX4, {"kind": "Card"})
for i in range(70): x = u(42000 + i); st.add(x, {"kind": "Person", "agent": True}); st.link(NX4, x, 114)
S4 = {"action": "write_fact", "on": {"each_linked": dict(EL, to=NX4, items=5)}, "body": {"kind": "notice", "text": "r"}}
AB4 = {"run_as": ME, "steps": [S4]}
w.autos[AID] = {"id": AID, "rev": 1, "body": json.dumps(AB4)}
w.step(0, S4, {"node": NX4, "record": {}, "fact": {}, "item_body": IB}, AB4, AID, ITEM, CAUSE)
q1 = len(queued); nx = queued[0][2]["next"] if queued else {}
w.step(0, S4, {"node": NX4, "record": {}, "fact": {}, "item_body": IB, "next": nx, "next_after": nx.get("after")}, AB4, AID, ITEM, CAUSE)
check("items 5 under fanout_items 2: one next item, then none", q1 == 1 and len(queued) == 1, len(queued))
check("next_step refuses n above the record", fan_out.next_step(AB4, {"step": 0, "after": "", "n": 3}, loading.LIMS) is None)
loading.LIMS["fanout_items"] = _fi
# a next item carries the first item's chain as queued (a sibling, never a revisit)
queued.clear(); CH = {"id": "hook:1", "by": "x", "seen": []}
w.step(0, S4, {"node": NX4, "record": {}, "fact": {}, "item_body": IB, "chain": CH}, AB4, AID, ITEM, CAUSE)
check("the next item carries the item's chain as queued", bool(queued) and queued[0][4] is CH and CH["seen"] == [], queued[:1])

print("\n".join(BAD))
print("worker_fanout: %d checked, %d wrong" % (OK[0] + len(BAD), len(BAD)))
sys.exit(1 if BAD else 0)
