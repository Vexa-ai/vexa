"""A time of day in a named zone, a list of triggers, a step for each of many, and the result a step leaves: the worker's own methods
over in-memory records, with the hour a clock skips and the hour it repeats.

  python3 core/tests/api/runs/test_language_gains.py"""

import datetime
import json
import os
import sys
import time as real_time
import types

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.language import check as language_check
from core.api.language import bounds
from core.api.language import triggers as language_triggers
from core.api.records import keys
from core.api.records import limits
from core.api.records import nodes
from core.api.request import context
from core.api.runs import fan_out
from core.api.runs import loading
from core.api.runs import outcomes
from core.api.runs import repeat
from core.api.runs import triggers
from core.api.runs import worker
from core.tests.api.stand_in import stand_in, library
sys.path.insert(0, os.path.join(BRAIN, "shared", "stand"))
from fixtures.limits import limits_record   # noqa: E402

loading.LIMS, loading.CEILS, _ = limits.check(limits_record())
OP, ME = "99999999-9999-4999-8999-999999999999", "11111111-1111-4111-8111-111111111111"
COUNT = [0, 0]


def check(name, good, got=None):
    COUNT[not good] += 1
    if not good: print("FAIL %s :: %s" % (name, json.dumps(got, default=str)[:600]))


def u(i): return "%08x-0000-4000-8000-%012x" % (i, i)
def ts(text): return datetime.datetime.fromisoformat(text).timestamp()


class Fail(Exception):
    def __init__(s, status, msg=""): super().__init__(msg); s.status = status


NODES, WRITES, NOTES, T, REFUSE = {}, [], [], [0.0], set()


def add(nid, body, at="2026-01-01T00:00:00Z"): NODES[nid] = {"id": nid, "body": json.dumps(body), "rev": 1, "by": OP, "at": at}; return NODES[nid]


def get_node(caller, nid, q=None):
    if nid not in NODES: raise Fail(404)
    return dict(NODES[nid], facts=[])


def write(caller, ops, pre=None, post=None):
    if any(o.get("node") in REFUSE for o in ops): raise Fail(403, "not yours")
    out = []
    for o in ops:
        if o["op"] == "node":
            nid = keys.key_id(caller, o["key"]) if isinstance(o.get("key"), str) else u(0x9000 + len(WRITES))
            out.append({"id": nid, "existing": True} if nid in NODES else {"id": nid}); NODES.get(nid) or add(nid, o["body"])
        else: out.append({"id": u(0x7000 + len(WRITES))})
    WRITES.append((caller, ops)); return out


stand_in(types.SimpleNamespace(get_node=get_node, write=write, Fail=Fail, seedkeys=keys, op_writer=lambda by: by == OP, AGENT=types.SimpleNamespace(v=None)))
loading.setups = lambda op: {}; loading.live_ids = lambda op: frozenset(); loading.listed = lambda n: True
for folder in ("runs", "language"): library(folder, "time", types.SimpleNamespace(time=lambda: T[0], sleep=lambda x: None, monotonic=real_time.monotonic))
loading.record = lambda by, node, body, cause: NOTES.append((node, body))


def auto(nid, trigger, steps=None, at="2026-01-01T00:00:00Z"):
    b = {"kind": "Automation", "name": "t", "run_as": ME, "scope": u(0x51), "trigger": trigger, "steps": steps or [{"action": "write_fact", "on": u(5), "body": {"kind": "seen"}}]}
    why = language_check.check_automation(b)
    check("the body is one the checker takes", why is None, why)
    return add(nid, b, at)


def new_worker(*autos):
    w = worker.Worker(OP); w.wid = keys.key_id(OP, "core:worker"); w.vals = {}; w.autos = {a["id"]: a for a in autos}; w.queued = []
    w.enqueue = lambda a, key, inp, depth, chain: w.queued.append((key, inp))
    w.fresh = lambda cid, by: {"id": cid, "by": by, "seen": []}
    w.restore = lambda *a: None
    return w


def slots_between(trigger, start, end, step=600):
    """the worker ticks every ten minutes: the (key, moment) it queued"""
    w = new_worker(auto(u(0xA1), trigger)); T[0] = ts(start); out = []
    while T[0] <= ts(end):
        w.schedules()
        out += [(k, datetime.datetime.fromtimestamp(i["at"], datetime.timezone.utc).strftime("%dT%H:%M")) for k, i in w.queued]; w.queued.clear(); T[0] += step
    return out


# 1. a time of day in a named zone
LISBON = {"daily": "01:30", "zone": "Europe/Lisbon"}
got = slots_between(LISBON, "2026-03-28T01:30:00+00:00", "2026-03-30T12:00:00+00:00")
check("the skipped hour: one run that day, as far past the gap as the time was into it",
      got == [("daily/0130/20260328", "28T01:30"), ("daily/0130/20260329", "29T01:30"), ("daily/0130/20260330", "30T00:30")], got)
got = slots_between(LISBON, "2026-10-24T00:30:00+00:00", "2026-10-26T12:00:00+00:00")
check("the repeated hour: one run that day, at the first of the two",
      got == [("daily/0130/20261024", "24T00:30"), ("daily/0130/20261025", "25T00:30"), ("daily/0130/20261026", "26T01:30")], got)
got = slots_between({"daily": "09:00", "zone": "America/New_York", "days": [1, 5]}, "2026-07-03T13:00:00+00:00", "2026-07-10T14:00:00+00:00")
check("only the named weekdays", [k for k, _ in got] == ["daily/0900/20260703", "daily/0900/20260706", "daily/0900/20260710"], got)
w = new_worker(auto(u(0xA2), LISBON)); T[0] = ts("2026-07-10T11:00:00+00:00"); w.schedules(); w.schedules()
check("away over several days: the newest missed time, once", [k for k, _ in w.queued] == ["daily/0130/20260710"], w.queued)
w = new_worker(auto(u(0xA3), LISBON, at="2026-07-10T10:00:00Z")); w.schedules()
check("a time that passed before the automation was written does not run", w.queued == [], w.queued)
T[0] = ts("2026-07-11T00:30:00+00:00"); w.schedules()
check("...and its next one does", [k for k, _ in w.queued] == ["daily/0130/20260711"], w.queued)
check("every keeps its slots", language_triggers.slot({"every": 3600}, 7300.5) == ("every", 3600, 2, 7200))
check("the zone is a known one", language_check.check_automation(dict(nodes.body_of(NODES[u(0xA3)]), trigger={"daily": "09:00", "zone": "Europe/Nowhere"})) is not None)

# 2. a list of triggers
both = auto(u(0xB1), [{"on": "create", "kind": "Task"}, LISBON, {"on": "change", "kind": "Task", "field": "state"}])
w = new_worker(both); w.schedules()
check("the schedule of a list queues its slot", [k for k, _ in w.queued] == ["daily/0130/20260711"], w.queued)
check("an event sees each trigger that is one", [v["t"] for v in triggers.evented(w.autos)] == [0, 2])
check("an item's trigger is the one it names", triggers.trigger_of(both, {"t": 2})["on"] == "change" and triggers.trigger_of(both, {"t": 7}) == {} and triggers.trigger_of(both, {}) == {})
single = auto(u(0xB2), {"on": "create", "kind": "Task"})
check("an automation with one trigger is itself", triggers.views(single) == [single] and triggers.view_of(single, {}) is single)

# the queue: which trigger is in the item, and one event is one item
w = worker.Worker(OP); w.wid = keys.key_id(OP, "core:worker"); w.fresh = lambda cid, by: {"id": cid, "by": by, "seen": []}; w.vals = {}; w.autos = {both["id"]: both}; WRITES.clear()
for v in triggers.evented(w.autos): w.enqueue(v, "create/77", {"node": u(5), "on": "create"}, 1, {"id": "c", "by": ME, "seen": []})
items = [o["body"] for _, ops in WRITES for o in ops if o["op"] == "node"]
check("each item says which trigger queued it", items and items[0]["input"].get("t") == 0, items)
check("one event matched by two triggers is one item", len({o["key"] for _, ops in WRITES for o in ops if o["op"] == "node"}) == 1, WRITES)

# 3. each, save_as
TASKS = [u(0xC1), u(0xC2), u(0xC3)]
for i, t in enumerate(TASKS): add(t, {"kind": "Task", "title": "task %d" % i})
add(u(5), {"kind": "Project", "hosts": ["a.example", "b.example", "a.example"]})
fan_out.fanout = lambda me, t, ctx, op, cap=None, after=None: (TASKS[:cap], "capped" if cap < len(TASKS) else None, [], None)
LINKED = {"each_linked": {"to": "record", "link": 110, "direction": "in", "kind": "Task"}}
ITEM = u(0xD1)


def run(steps, on_fail=None, lim=None, item=ITEM):
    a = auto(u(0xE1), {"on": "create", "kind": "Project"}, steps)
    if on_fail:
        b = dict(nodes.body_of(a), on_fail=on_fail); why = language_check.check_automation(b); check("on_fail is taken", why is None, why); a = add(u(0xE1), b)
    w = worker.Worker(OP); w.wid = keys.key_id(OP, "core:worker"); w.vals = {}; w.autos = {a["id"]: a}; w.fresh = lambda cid, by: {"id": cid, "by": by, "seen": []}
    w.eff[a["id"]] = dict(bounds.effective(nodes.body_of(a), loading.LIMS, loading.CEILS)[0], **(lim or {}))
    WRITES.clear(); NOTES.clear(); context.LOCAL.item = None; context.LOCAL.auto = None
    out = w.run(item, {"automation": a["id"], "automation_rev": 1, "input": {"node": u(5), "on": "create"}, "depth": 1})
    return out, [o for by, ops in WRITES if by == ME for o in ops], [b for _, b in NOTES]


CARD = {"action": "create", "each": LINKED, "in": u(0x51), "key": {"copy": "each.id"}, "body": {"kind": "Card", "title": {"copy": "each.record.title"}}, "save_as": "cards"}
COUNTED = {"action": "write_fact", "on": "record", "body": {"kind": "counted", "n": {"op": "len", "args": [{"op": "get", "args": ["steps.cards.all"]}]}}}
out, ops, notes = run([CARD, COUNTED])
check("one create for each linked record, each with its own values", [o["body"]["title"] for o in ops if o["op"] == "node"] == ["task 0", "task 1", "task 2"], (out, ops, notes))
check("a later step reads the list of results", [o["body"].get("n") for o in ops if o["op"] == "fact"] == [3], (out, ops, notes))

FACT = {"action": "write_fact", "each": LINKED, "on": {"copy": "each.id"}, "body": {"kind": "seen", "title": {"copy": "each.record.title"}}}
REFUSE.add(TASKS[1]); out, ops, notes = run([FACT])
check("one refused: the others go on, and it is noted", [o["node"] for o in ops] == [TASKS[0], TASKS[2]] and [n.get("node") for n in notes if n.get("op") == "each-skipped"] == [TASKS[1]], (out, ops, notes))
REFUSE.update(TASKS); out, ops, notes = run([FACT])
check("all refused: the step is", out.get("state") == "refused" and ops == [], (out, ops, notes)); REFUSE.clear()
out, ops, notes = run([FACT, FACT], lim={"fanout_nodes": 2})
check("one item repeats at most fanout_nodes times over its steps, and says so", len(ops) == 2 and sum(n.get("op") == "each-capped" for n in notes) == 2, (out, ops, notes))
out, ops, notes = run([{"action": "write_fact", "each": {"list": {"copy": "record.hosts"}}, "on": "record", "body": {"kind": "host", "name": {"copy": "each.item"}}}])
check("each member of a list, a repeated one too", [o["body"]["name"] for o in ops] == ["a.example", "b.example", "a.example"], (out, ops, notes))
out, ops, notes = run([{"action": "write_fact", "each": {"list": {"copy": "record.name"}}, "on": "record", "body": {"kind": "x"}}])
check("no list there: refused", out.get("state") == "refused" and ops == [], (out, ops))

NOTE = {"action": "create", "in": u(0x51), "key": {"copy": "node"}, "body": {"kind": "Note"}, "save_as": "note"}
out, ops, notes = run([NOTE, {"action": "link", "src": {"copy": "steps.note.id"}, "dst": "record", "kind": 110}])
made = keys.key_id(ME, next((o["key"] for o in ops if o["op"] == "node"), ""))
check("the record one step made is linked by the next", [o.get("src") for o in ops if o.get("kind") == 110] == [made], (out, ops))
out, ops, notes = run([NOTE, {"action": "link", "src": {"copy": "steps.note.id"}, "dst": "record", "kind": 110}])
check("a record that was there already leaves its id too", [o.get("src") for o in ops if o.get("kind") == 110] == [made], (out, ops))

# the ids of what a repeated step asks for
names = [k for k, _ in repeat.members(["a", "b", "a"])]
check("each member has its own name, whatever its place", len(set(names)) == 3 and set(names) == {k for k, _ in repeat.members(["b", "a", "a"])}, names)
asked = []
w = worker.Worker(OP); w.wid = keys.key_id(OP, "core:worker"); w.op = OP
w.act_out = lambda i, st, ctx, ab, aid, item, cause: (asked.append("%s/%d%s" % (item, i, repeat.tag(ctx))), ctx.update(answer={"n": len(asked)}))
ctx = {"lim": {"fanout_nodes": 100, "request_pieces": 2}, "record": {"hosts": ["a", "b", "c"]}, "node": u(5)}; NOTES.clear()
w.step(0, {"action": "request", "each": {"list": {"copy": "record.hosts"}}, "connection": "c", "call": "x.get", "args": {}, "save_as": "r"}, ctx, {"run_as": ME}, u(0xE1), ITEM, {})
check("each request has its own id, at most request_pieces of them, the rest noted", len(set(asked)) == 2 and [n["op"] for _, n in NOTES] == ["each-capped"], (asked, NOTES))
check("...and their answers are the list saved", ctx["steps"]["r"] == {"all": [{"answer": {"n": 1}}, {"answer": {"n": 2}}]}, ctx.get("steps"))
check("nothing of a repetition stays behind", "each" not in ctx and "_each" not in ctx)
check("no exception kinds are missed", issubclass(outcomes.NothingDone, outcomes.Refused))

print("%s: %d ok, %d failed" % ("ok" if not COUNT[1] else "FAILED", COUNT[0], COUNT[1])); sys.exit(1 if COUNT[1] else 0)
