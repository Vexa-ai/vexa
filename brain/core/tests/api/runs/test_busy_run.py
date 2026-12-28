"""A read that the core refuses for now (503: busy, or cut off at its bound) is never taken for "nothing there" by a queued run, a step or a
schedule. Run for real in the worker (Queue.run_held, guard, run, step, schedules) against a stand-in core, one kind of place a case:

  before   the item, its automation, the identity, the trigger's node or fact: the run waits and begins later, and is neither refused nor
           failed; the items of one key keep their order; a process that stops gives the item back; a lost lease leaves it to the run that
           holds it; busy past the last pause, it goes back to the queue; cut off at its own bound, it says so
  end      the item's end refused for now: asked again, so the run is not made twice
  step     a step's own reads, a hop included: the step is run again, and writes once
  locks    a step's write while a release of packages keeps the brain-wide locks: made again until it is taken, once
  outside  a request's checks before it is sent and after it came back: asked again, and sent once
  again    items queued once more after a right was added: a pass cut off halfway is done again under the same keys
  slots    a schedule's listing, its place and its state after a restart: the same share of the same slot later
  doors    the declarations or the broker's identity a door or a consent reads: 503 and "try again", not "no such path" or "connected"
  worker   the worker's own identity: looked at again, not refused until the process ends

  python3 core/tests/api/runs/test_busy_run.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

import contextlib
import copy
import io
import itertools
import json
import types

import psycopg

from core.api.connections import broker
from core.api.connections import calls
from core.api.connections import grants
from core.api.connections import hooks
from core.api.connections import own_services
from core.api.connections import connect_page
from core.api.connections import reader
from core.api.connections import connect_checks
from core.api.language import check as language_check
from core.api.language import clock
from core.api.records import keys
from core.api.limits import limits
from core.api.records import nodes
from core.api.records import settings
from core.api.records import writers
from core.api.request import context
from core.api.request import errors
from core.api.request import transaction
from core.api.runs import loading
from core.api.runs import outcomes
from core.api.runs import queue
from core.api.runs import schedules
from core.api.runs import state
from core.api.runs import step_kinds
from core.api.runs import worker
from core.tests.api.stand_in import library
from core.tests.api.stand_in import stand_in

sys.path.insert(0, os.path.join(BRAIN, "shared", "stand"))
from fixtures.limits import limits_record   # noqa: E402 (brain/shared/stand/)

loading.LIMS, loading.CEILS, _ = limits.check(limits_record())
state.BUSY_WAITS = (0.0,) * len(state.BUSY_WAITS)
OP, PERSON = "99999999-9999-4999-8999-999999999999", "11111111-1111-4111-8111-111111111111"
WID = keys.key_id(OP, "core:worker")


def u(i): return "%08x-0000-4000-8000-%012x" % (i, i)


AID, CARD, OTHER, SCOPE = u(0xA1), u(0xC1), u(0xC2), u(0x51)
ME = keys.key_id(OP, "automation-identity:%s" % AID)
HOP = keys.space_key_id(OP, "account:x")


class Fail(Exception):
    def __init__(s, status, msg="", **extra): super().__init__(msg); s.status, s.msg, s.extra = status, msg, extra


class Store:
    """nodes and facts. busy: {node: how many of its next reads are refused for now}; after: {node: so many reads pass first}"""
    def __init__(s):
        s.n, s.fid, s.busy, s.after, s.done, s.back, s.log = {}, itertools.count(1), {}, {}, [], [], []; s.left = set()   # nodes whose body find leaves out
        s.add(ME, {"kind": "Identity", "automation": AID}); s.add(SCOPE, {"kind": "Collection"})
        for c in (CARD, OTHER): s.add(c, {"kind": "Card", "name": "x", "account": "x"}, PERSON)
        s.add(HOP, {"kind": "Account", "card": OTHER})
    def add(s, nid, body, by=OP): s.n[nid] = {"id": nid, "body": json.dumps(body), "rev": 1, "by": by, "facts": [], "at": "2026-12-02T00:00:00Z"}
    def fact(s, nid, body, by=OP, source="t"):
        s.n[nid]["facts"].append({"id": next(s.fid), "body": body, "by": by, "source": source}); return s.n[nid]["facts"][-1]["id"]
    def refuse(s, nid):
        if s.after.get(nid, 0) > 0: s.after[nid] -= 1; return
        if s.busy.get(nid, 0) > 0: s.busy[nid] -= 1; raise Fail(503, "busy, retry", reason="busy")
    def get_node(s, caller, nid, q=None):
        s.refuse(nid)
        if nid not in s.n: raise Fail(404)
        x = copy.deepcopy(s.n[nid]); x["can_change"] = True; x["links"] = []; q = q or {}
        ks = q["fact_kinds"][0].split(",") if "fact_kinds" in q else None
        top = int(q["facts_before"][0]) if "facts_before" in q else None
        x["facts"] = [f for f in reversed(x["facts"]) if (ks is None or f["body"].get("kind") in ks) and (top is None or f["id"] < top)]
        return x
    def find(s, caller, q):
        s.refuse("find"); return {"results": [{"id": i, "left_out": True} if i in s.left else dict(s.n.get(i) or {"id": i}, depth=1) for i in (CARD, OTHER)]}   # a find gives each body it does not leave out
    def write(s, caller, ops, pre=None, post=None):
        out = []
        for o in ops:
            if o["op"] == "fact":
                i = s.fact(o["node"], o["body"], caller, o["source"]); out.append({"node": o["node"], "id": i})
                if o["body"].get("kind") in ("note", "sent"): s.log.append((o["node"], o["body"].get("text")))
            elif o["op"] == "edit": s.n[o["id"]]["body"] = json.dumps(o["body"]); s.n[o["id"]]["rev"] += 1; s.log.append((o["id"], o["body"].get("stage"))); out.append({"id": o["id"], "rev": 2})
            else: out.append({})
        return out
    def runs(s): return [f["body"] for f in s.n[AID]["facts"] if f["body"].get("kind") == "run"]


@contextlib.contextmanager
def quiet():
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()): yield


NOTE = {"action": "write_fact", "on": "record", "body": {"kind": "note", "text": "x"}}
SET = {"action": "set_field", "on": "record", "field": "stage", "value": "Doing"}


def world(todo, trigger=None, scope=SCOPE, **more):
    """-> (the core, its worker, with one automation loaded)"""
    st = Store()
    st.add(AID, dict({"kind": "Automation", "name": "t", "run_as": ME, "scope": scope, "trigger": trigger or {"on": "change", "kind": "Card"}, "steps": todo}, **more))
    flow = types.SimpleNamespace(done=lambda c, o: st.done.append((o["item"], o["result"])) or {}, release=lambda c, o: st.back.append(o["item"]) or {"released": True},
                             kept_at=lambda wid, node, slot: st.refuse(node) or (max(rs, key=lambda f: f["id"]) if slot == "run" and (rs := [f for f in st.n[node]["facts"] if f["body"].get("kind") == "run"]) else None),   # run_kept: the newest run, as busy as its node
                             newest_of=lambda wid, aid, lim=50: st.refuse(aid) or [{"id": str(f["id"]), "body": {}, "said": f["body"]} for f in reversed(st.n[aid]["facts"]) if f["body"].get("kind") == "run"][:lim])   # the run table (decision 9), as busy as its automation
    st.flow, st.fake = flow, types.SimpleNamespace(get_node=st.get_node, write=st.write, limit=lambda name: loading.LIMS[name], Fail=Fail, op_writer=lambda by: by == OP, AGENT=types.SimpleNamespace(v=None),
                                                   seedkeys=keys, kind_of=lambda k: k, reads=types.SimpleNamespace(find=st.find), flow=flow)
    stand_in(st.fake)
    w = worker.Worker(OP); w.wid, w.since, w.vals = WID, "2026-12-01T00:00:00+00:00", {}
    w.L = types.SimpleNamespace(up=False); w.autos = {AID: dict(st.n[AID], facts=[])}
    return st, w


ITEMS = itertools.count(0x7000)


def item(st, **inp):
    """a claimed item of the automation"""
    i = u(next(ITEMS))
    body = {"kind": "Work", "automation": AID, "automation_rev": 1, "trigger": "change/1", "input": dict({"node": CARD}, **inp), "depth": 1}
    st.add(i, body, WID); return {"item": i, "lease": "l", "until": "2999-01-01T00:00:00+00:00", "by": WID, "at": "2026-12-02T00:00:00Z", "body": json.dumps(body)}


BAD = []


def check(name, ok, got=None):
    print("%s %s%s" % ("ok " if ok else "BAD", name, "" if ok else ": %s" % (got,)))
    if not ok: BAD.append(name)


def once(name, todo, busy, after=None, want=1, trigger=None, given=None, **inp):
    """the run ends done, its write is made once, and nothing says that it was refused or failed"""
    st, w = world(todo, trigger)
    if given: inp.update(given(st))
    c = item(st, **inp)
    st.busy = {(c["item"] if k == "item" else k): v for k, v in busy.items()}; st.after = dict(after or {})
    with quiet(): w.run_held(c, None)
    r = [x["state"] for x in st.runs()]
    check(name, len(st.log) == want and r == ["done"] and len(st.done) == 1 and st.done[0][1].get("ok") is True and not any(st.busy.values()), (st.log, r, st.done, st.busy))
    return st


# before the first step
once("nothing refused", [NOTE], {})
st, w = world([NOTE]); c = item(st); st.busy = {c["item"]: 2}
with quiet(): w.run_held(c, None)
check("before: the item comes whole with its claim and is not read again", st.busy[c["item"]] == 2 and [x["state"] for x in st.runs()] == ["done"], (st.busy, st.runs()))
once("before: the automation", [NOTE], {AID: 2})
once("before: the identity", [NOTE], {ME: 1})
once("before: the trigger's node", [NOTE], {CARD: 3})
FACT = {"on": "fact", "kind": "Card", "fact_kind": "seen"}
once("before: the trigger's fact", [NOTE], {CARD: 1}, trigger=FACT, given=lambda st: {"on": "fact", "event": st.fact(CARD, {"kind": "seen"})})

st, w = world([NOTE]); w.autos = {}; w.load = lambda why="": (_ for _ in ()).throw(Fail(503)) if st.busy.pop("list", 0) else w.autos.update({AID: dict(st.n[AID], facts=[])})
c = item(st); st.busy["list"] = 1
with quiet(): w.run_held(c, None)
check("before: an automation not loaded here, and the list refused for now", [x["state"] for x in st.runs()] == ["done"] and len(st.log) == 1, (st.runs(), st.done))

st, w = world([NOTE]); c = item(st); st.busy = {CARD: 99}; back = state.C["busy_given_back"]
with quiet(): w.run_held(c, None)
check("before: busy past the last pause: it goes back to the queue, neither failed nor refused, nothing is said, and it is counted", st.runs() == []
      and st.done == [] and st.back == [c["item"]] and st.log == [] and state.C["busy_given_back"] == back + 1, (st.runs(), st.done, st.back))

# right after an item busy past its last pause, the next gets only the first BUSY_STEP pauses: the runners do not all sleep a minute each
st, w = world([NOTE]); st.busy = {CARD: 99}
with quiet(): w.run_held(item(st), None)
st.busy = {CARD: state.BUSY_STEP + 1}; c = item(st)
with quiet(): w.run_held(c, None)
check("overload: after an item busy past its last pause, the next one gets only the first pauses, and goes back too", st.runs() == [] and c["item"] in st.back, (st.runs(), st.back))
w.busy_cut_till = 0.0; st.busy = {CARD: state.BUSY_STEP + 1}
with quiet(): w.run_held(item(st), None)
check("overload: ...and once that has passed, every pause again", [x["state"] for x in st.runs()] == ["done"], st.runs())

st, w = world([NOTE]); st.busy = {CARD: 99}; real_r = st.refuse
def bound(nid):
    if st.busy.get(nid, 0) > 0: st.busy[nid] -= 1; raise Fail(503, "the transaction ran past the bound", reason="bound")
    real_r(nid)
st.refuse = bound
with quiet(): w.run_held(item(st), None)
check("overload: an item whose own read runs past its bound does not make the other items wait less",
      [x["state"] for x in st.runs()] == ["failed"] and getattr(w, "busy_cut_till", 0.0) == 0.0, (st.runs(), getattr(w, "busy_cut_till", None)))
st, w = world([NOTE]); c = item(st); st.busy = {CARD: 99}; real = st.refuse
def lost(nid):
    if st.busy.get(nid): context.LOCAL.kept.until = 0   # its lease has run out
    real(nid)
st.refuse = lost
with quiet(): w.run_held(c, None)
check("before: the lease lost during the pauses: nothing is filed or ended by this run", st.runs() == [] and st.done == [] and st.log == [], (st.runs(), st.done))

st, w = world([NOTE]); c = item(st); refused = [2]; done = st.flow.done
def done_busy(caller, o):
    if refused[0]: refused[0] -= 1; raise Fail(503, "busy, retry", reason="busy")
    return done(caller, o)
st.flow.done = done_busy
with quiet(): w.run_held(c, None)
check("end: the end refused for now is asked again, so the run is not made a second time", len(st.done) == 1 and st.done[0][1].get("ok") is True
      and len(st.log) == 1 and refused == [0], (st.done, st.log, refused))

st, w = world([dict(NOTE, body={"kind": "note", "text": {"copy": "prev.n"}})])
a, b = item(st), item(st)
for c, n in ((a, "first"), (b, "second")):
    e = st.fact(CARD, {"kind": "change", "prev": json.dumps({"n": n})}); ib = json.loads(st.n[c["item"]]["body"]); ib["input"].update(on="change", event=e)
    st.n[c["item"]]["body"] = c["body"] = json.dumps(ib)
w.holding["k"] = queue.collections.deque([b]); w.waiting = 1; st.busy = {a["item"]: 2, CARD: 1}
with quiet(): w.run_held(a, "k")
check("before: two items of one key keep their order", [t for _, t in st.log] == ["first", "second"] and [i for i, _ in st.done] == [a["item"], b["item"]], (st.log, st.done))

st, w = world([NOTE]); a, b = item(st), item(st); w.holding["k"] = queue.collections.deque([b]); w.waiting = 1; st.busy = {CARD: 1}
real = st.refuse
def leaving(nid):
    if st.busy.get(nid): w.stop = True
    real(nid)
st.refuse = leaving
with quiet(): w.run_held(a, "k")
check("before: the process stops during the pause: the item and those behind it go back to the queue", st.back == [a["item"], b["item"]] and not st.done and not st.log, (st.back, st.done, st.log))

# a step's own reads: the trigger's node is read once by the run, and then by the step
once("step: set_field, its node", [SET], {CARD: 2}, {CARD: 1})
once("step: require, its node", [{"action": "require", "on": "record", "field": "name", "value": "x"}, NOTE], {CARD: 2}, {CARD: 1})
VIA = {"space": OP, "prefix": "account", "key": {"copy": "record.account"}, "via": "card"}
st = once("step: a hop", [dict(NOTE, on=VIA)], {HOP: 2})
check("step: ...and the write lands where the hop leads", st.log == [(OTHER, "x")], st.log)
st, w = world([SET]); c = item(st); st.busy, st.after = {CARD: 99}, {CARD: 1}
with quiet(): w.run_held(c, None)
r = st.runs()
check("step: busy past the last pause: failed, and not refused as a node run_as may not see", [x["state"] for x in r] == ["failed"] and "503" in str(st.done) and st.log == [], (r, st.done))
check("step: one automation's step busy past its pauses does not make the other items wait less", getattr(w, "busy_cut_till", 0.0) == 0.0, getattr(w, "busy_cut_till", None))
check("step: ...and a read refused for now is not called a refused write", st.done[0][1].get("reason") == outcomes.BUSY % 503, st.done)
st, w = world([SET]); c = item(st); real_step = w.set_field
def twice(me, nid, *rest): step_kinds.act(me, [{"op": "fact", "node": nid, "body": {"kind": "note", "text": "kept"}, "source": "t"}], None); real_step(me, nid, *rest)
w.set_field = twice; st.busy, st.after = {CARD: 1}, {CARD: 1}
with quiet(): w.run_held(c, None)
check("step: one that already wrote is not run again", st.log == [(CARD, "kept")] and [x["state"] for x in st.runs()] == ["failed"], (st.log, st.runs()))

# a step's write while another write keeps a brain-wide lock
CLOCK = [0.0]
def slept(s): CLOCK[0] += s
for name, free_at, want, how in (("55 s", 55, [(CARD, "x")], "done"), ("90 s", 90, [(CARD, "x")], "done"), ("for ever", 1e9, [], "failed")):
    st, w = world([NOTE]); c = item(st); real = st.write; CLOCK[0] = 0.0
    def locked(caller, ops, pre=None, post=None):
        if caller == ME and CLOCK[0] < free_at: CLOCK[0] += 3; raise Fail(503, "another write kept a brain-wide write lock for 3 s: retry", reason="lock_wait")
        return real(caller, ops, pre, post)
    st.fake.write = locked; stand_in(st.fake)
    was = step_kinds.time; step_kinds.time = types.SimpleNamespace(monotonic=lambda: CLOCK[0], sleep=slept, time=was.time)
    with quiet(): w.run_held(c, None)
    step_kinds.time = was
    check("locks: kept %s: the run is %s, its write made %d time(s), and the item ended once" % (name, how, len(want)),
          st.log == want and [x["state"] for x in st.runs()] == [how] and len(st.done) == 1 and CLOCK[0] < 130, (st.log, st.runs(), st.done, CLOCK))
st, w = world([NOTE]); c = item(st); tried = []
def other(caller, ops, pre=None, post=None):
    if caller == ME: tried.append(1); raise Fail(503, "a conflicting write ran", reason="deadlock")
    return Store.write(st, caller, ops, pre, post)
st.fake.write = other; stand_in(st.fake)
with quiet(): w.run_held(c, None)
check("locks: another refusal for now is not tried again here", len(tried) == 1 and [x["state"] for x in st.runs()] == ["failed"], (tried, st.runs()))

# what reaches outside is sent once
st, w = world([NOTE]); sent = []; w.check_grant = lambda *a: st.refuse("grant"); w.answered = lambda *a, **k: st.refuse("answered")   # was this request mapped before: refused for now once
send, broker.broker_call = broker.broker_call, lambda req: sent.append(req["request_id"]) or {"status": "ok", "answer": {"n": 1}}
st.busy = {"grant": 2, CARD: 1, "answered": 1}; i = item(st)["item"]; context.LOCAL.run_as = ME
fits, language_check.check_request = language_check.check_request, lambda req: None
try: got = w.piece({"connection": "svc-x", "call": "get"}, {}, AID, ME, CARD, None, None, u(0x9), {}, PERSON, u(0x8), {}, i, CARD)
except Exception as e: got = repr(e)
broker.broker_call = send; language_check.check_request = fits
check("outside: a request's checks refused for now: asked again, and the request is sent once", got == {"n": 1} and sent == [u(0x9)] and not any(st.busy.values()), (got, sent, st.busy))
st, w = world([NOTE]); st.busy = {AID: 1}
try: got = w.kept_cursor(AID, u(0x77), CARD)
except Fail as f: got = f.status
check("outside: a kept cursor not read now is not none kept", got == 503 and w.kept_cursor(AID, u(0x77), CARD) is None, got)

st, w = world([NOTE]); st.busy = {broker.grants.grant_of(PERSON, "svc-x", ME): 1}
try: got = broker.door_grant(PERSON, "svc-x", ME, u(0xB))
except Fail as f: got = f.status
check("outside: a Grant refused for now at the connections door is not a person with no Grant", got == 503 and broker.door_grant(PERSON, "svc-x", ME, u(0xB))[0] is None, got)

# queued once more after a right was added
for where in ("automation", "item", "node"):
    st, w = world([NOTE]); q = []; w.enqueue = lambda a, key, *r: q.append(key)
    e = st.fact(CARD, {"kind": "seen"}); c = item(st, event=e)
    st.fact(AID, {"kind": "run", "state": "refused", "reason": outcomes.RIGHTS_WORD, "item": c["item"]}, WID)
    gen = state.AGAIN[0]; st.busy = {{"automation": AID, "item": c["item"], "node": CARD}[where]: 1}
    try: w.again(outcomes.RIGHTS_WORD); first = "done"
    except Fail as f: first = f.status
    kept = state.AGAIN[0]; n = w.again(outcomes.RIGHTS_WORD)
    check("again: the %s refused for now: the pass is done again, under the same generation" % where, first == 503 and kept == gen and n == 1 and q == ["change/1/again-%d-%d" % (state.AGAIN[1], gen + 1)], (first, n, q))

# schedules
T = [1_800_000_000.0]
library("runs", "time", types.SimpleNamespace(time=lambda: T[0], monotonic=lambda: T[0], sleep=lambda s: None))
EACH = {"every": 600, "for_each": {"kind": "Card"}}


def slots(name, busy, trigger=EACH, want=(CARD, OTHER), before=None):
    """the slot's items are all queued, in the slot, once the core answers, and no refusal is filed for the wait"""
    st, w = world([NOTE], trigger); q = []; w.enqueue = lambda a, key, inp, *r: q.append(inp.get("node"))
    if before: before(st, w)
    st.busy = dict(busy)
    with quiet():
        w.schedules(); at_once = list(q); held = AID not in w.slots
        for _ in range(6): T[0] += 61; w.schedules()
    check(name, sorted(q, key=str) == sorted(want, key=str) and held and at_once == [] and AID in w.slots and st.runs() == [], (q, at_once, held, w.slots, st.runs()))
    T[0] = 600.0 * (T[0] // 600 + 1)   # the next case begins with a slot of its own


slots("slots: the listing's find", {"find": 1})
def left_out(st, w): st.left = {OTHER}
slots("slots: a node whose body the find left out, its read refused for now", {OTHER: 1}, before=left_out)
LEAD = {"every": 600, "for_each": {"kind": "Card", "due": {"field": "when", "lead": {"on": {"copy": "record.of"}, "field": "lead", "default": 0}}}}
def due(st, w):
    for c in (CARD, OTHER): st.n[c]["body"] = json.dumps({"kind": "Card", "when": int(clock.now()) + 700, "of": SCOPE})
    st.n[SCOPE]["body"] = json.dumps({"kind": "Collection", "lead": 900})
slots("slots: the node that holds a due lead: not its default", {SCOPE: 1}, LEAD, before=due)


def queued(st, w):
    """this slot's items are queued already, by the process before"""
    e, slot = 600, int(T[0] // 600)
    b = {"kind": "Work", "automation": AID, "trigger": "every/600/%d/%s" % (slot, OTHER), "input": {"slot": slot, "fe": {"from": None, "next": None, "last": OTHER}}}
    i = keys.key_id(WID, "work:%s/every/%d/%d/%s" % (AID, e, slot, OTHER)); st.add(i, b, WID)
    st.fact(AID, {"kind": "run", "state": "done", "item": i, "at": iso(T[0])}, WID)


def iso(t): return schedules.datetime.datetime.fromtimestamp(t, schedules.datetime.timezone.utc).isoformat().replace("+00:00", "Z")


T[0] = 1_800_000_000.0
st, w = world([NOTE], EACH); q = []; w.enqueue = lambda a, key, inp, *r: q.append(inp.get("node")); queued(st, w); st.busy = {AID: 2}
with quiet():
    w.schedules(); early = (AID in w.restored, list(q), AID in w.slots)
    for _ in range(4): T[0] += 1; w.schedules()
check("slots: the state after a restart refused for now: rebuilt later, and what is queued is not listed again", early == (False, [], False) and q == [] and AID in w.slots, (early, q, w.slots))
st, w = world([NOTE], EACH); q = []; w.enqueue = lambda a, key, inp, *r: q.append(inp.get("node")); st.busy = {AID: 99}
with quiet():
    for _ in range(12): w.schedules(); T[0] += 1
check("slots: ...and past the last pause the slot goes on without it", sorted(q) == sorted((CARD, OTHER)), q)

# the declarations read at a door, or for a consent, while the core is busy
def busy_decl(): raise Fail(503, "busy, retry", reason="busy")
st, w = world([NOTE]); st.fake.declared = busy_decl
for name, door in (("a connect press", connect_page.presses), ("a sensor", hooks.sensors), ("a server press", connect_checks.server_presses),
                   ("the reader's door", reader.door_settings), ("the owner's own doors", own_services.own_settings)):
    try: door(); got = None
    except Fail as f: got = f.status
    check("doors: %s, declarations refused for now: 503, not no such path" % name, got == 503, got)
check("consent: declarations refused for now: not connected, and not a provider that feeds nothing", grants.account_grant_write(None, PERSON, "s", "google", u(0xC)) is False)
st.fake.declared = lambda: {}
check("consent: a provider declared nowhere still feeds nothing", grants.account_grant_write(None, PERSON, "s", "google", u(0xC)) is True)
settings._DECL[1] = 0.0

# the broker's identity read while the core is busy: its setting, then its check (core_broker_ok)
class BusyTx:
    def __init__(s, who): pass
    def __enter__(s): raise psycopg.OperationalError("the pool gave no connection in time")
    def __exit__(s, *a): return False
GIVEN = {"connection": "vexa-meetings", "automation": AID, "days": 30}
for name, setting, tx in (("its setting", lambda k: (_ for _ in ()).throw(Fail(503, "busy, retry", reason="busy")) if k == "broker_identity" else None, None),
                          ("its check", lambda k: u(0xB0) if k == "broker_identity" else None, BusyTx)):
    st, w = world([NOTE]); st.fake.declared = lambda: {"account.grant:google": GIVEN, "account.first_grant": GIVEN}
    st.fake.core_setting, st.fake.tx = setting, tx
    check("consent: the broker's %s refused for now: not connected with no Grant written" % name,
          grants.account_grant_write(None, PERSON, "s", "google", u(0xC)) is False and not st.log)
    for door_name, door in (("the reader's door", reader.door_settings), ("the owner's own doors", own_services.own_settings)):
        try: door(); got = None
        except Fail as f: got = f.status
        check("doors: %s, the broker's %s refused for now: 503, not no such path" % (door_name, name), got == 503, got)
    st.fake.tx = None
settings._DECL[1] = 0.0

# a fault that says the same at every try is no "busy": the broker counts as refused, as before, and nothing answers 503 for ever
class LastingTx:
    def __init__(s, who): pass
    def __enter__(s): return s
    def __exit__(s, *a): return False
    def execute(s, sql, *a): raise psycopg.errors.InsufficientPrivilege("permission denied for function core_broker_ok")
passes = getattr(errors, "passes", lambda e: True)
check("lasting: only a fault that clears on retry passes", passes(psycopg.OperationalError("no connection")) and
      passes(psycopg.errors.DeadlockDetected("x")) and not passes(psycopg.errors.InsufficientPrivilege("x"))
      and not passes(psycopg.errors.InvalidTextRepresentation("x")))
check("lasting: an error the client itself raised, with no SQLSTATE, is no busy database", not passes(psycopg.ProgrammingError("query parameters"))
      and not passes(psycopg.InterfaceError("the cursor is closed")) and not passes(psycopg.DataError("cannot dump")))
st, w = world([NOTE]); st.fake.tx = LastingTx
try: got = calls.broker_ok_now(u(0xB0))
except Fail as f: got = f.status
check("lasting: a broker check the database refuses at every try is not ok, not 503", got is False, got)
was = context.BROKER_IDENTITY_ENV
for value in ("not-a-uuid", str(u(0xB1))):
    context.BROKER_IDENTITY_ENV, settings._DEPLOYS[:] = value, [None, 0.0]
    try: got = settings.deploys_broker()
    except Fail as f: got = f.status
    check("lasting: the deploy's broker %s: refused, not 503" % ("named by no uuid" if value == "not-a-uuid" else "whose check is refused at every try"), got is None, got)
context.BROKER_IDENTITY_ENV, settings._DEPLOYS[:] = was, [None, 0.0]
st.fake.tx = None

# the worker's own identity
st, w = world([NOTE]); st.add(WID, {"kind": "Identity"}, WID); st.busy = {WID: 1}
class Row:
    def execute(s, sql, p=()): s.r = (False,) if "ensure" in sql else (OP, WID); return s
    def fetchone(s): return s.r
settings.core_setting = lambda k: True if k == "worker_on" else None
transaction.tx = lambda who: contextlib.nullcontext(Row())
w.limits = lambda: True; w.wid = None
try: first = w.on()
except Fail as f: first = f.status
check("worker: its identity refused for now is looked at again", first == 503 and w.on() is True and w.wid == WID, (first, w.op_ok))

check("a node read for now raises, a node not seen is None", nodes.node_or_none(OP, u(0xDEAD)) is None and writers.identity_of(OP, AID) == ME)
print("worker busy run: %d bad" % len(BAD))
sys.exit(1 if BAD else 0)
