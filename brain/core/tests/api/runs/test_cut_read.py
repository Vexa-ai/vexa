"""A read of the worker that the database cuts off, or refuses for now (503), loses no event and stops nothing: the next turn reads again
and each event fires exactly once. Run for real in the worker (triggers.tick) against a stand-in core, one fault a case:

  begin   a window whose beginning failed (its automations, or the operator's own part of the stream) is begun again
  place   the kept place not read now is not "no place": the worker does not start from now
  list    automations not read now are not "none": the window waits for them
  fire    a node, a scope, an account's declarations or a Grant not read now is not "does not match"; one refused for now turn after
          turn is filed as refused after FIRE_BUSY_TRIES turns and FIRE_BUSY_S, and the stream goes on

What a queued run does with the same refusal: test_busy_run.py.

  python3 core/tests/api/runs/test_cut_read.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

import contextlib
import io
import json
import types

from core.api.connections import broker
from core.api.connections import calls
from core.api.connections import grants
from core.api.records import keys
from core.api.limits import limits
from core.api.runs import figures
from core.api.runs import loading
from core.api.runs import state
from core.api.runs import step_kinds
from core.api.runs import triggers
from core.api.runs import worker
from core.tests.api.stand_in import stand_in

sys.path.insert(0, os.path.join(BRAIN, "shared", "stand"))
from fixtures.limits import limits_record   # noqa: E402 (brain/shared/stand/)

loading.LIMS, loading.CEILS, _ = limits.check(limits_record())
OP, PERSON = "99999999-9999-4999-8999-999999999999", "11111111-1111-4111-8111-111111111111"
WID = keys.key_id(OP, "core:worker")
COLL, PLACE = keys.key_id(OP, "worker:automations"), keys.key_id(WID, "worker:place")


def u(i): return "%08x-0000-4000-8000-%012x" % (i, i)


AUTO, SCOPE, CARD, GROUP = u(0xA1), u(0x51), u(0xC1), u(0x61)
ME = keys.key_id(OP, "automation-identity:%s" % AUTO)
ACCOUNT = keys.space_key_id(broker.account_group_of(PERSON), "items")
GRANT = grants.grant_of(PERSON, "svc-x", ME)


class Fail(Exception):
    def __init__(s, status, msg="", **extra): super().__init__(msg); s.status, s.extra = status, extra


class Cut(Exception):
    """what the driver raises for a statement cancelled at its bound: no Fail"""


def busy(): return Fail(503, "busy, retry", reason="busy")


class Core:
    """One automation, and two cards made at places 150 and 160. The place kept is 100 and the stream is at 200. faults: {what is read: [what the
    next reads of it raise, or None]}"""
    def __init__(s, where=SCOPE, trigger=None, **faults):
        s.faults, s.items, s.at, s.runs = faults, [], 200, []
        auto = {"kind": "Automation", "name": "on each card", "run_as": ME, "scope": where, "trigger": trigger or {"on": "create", "kind": "Card"},
                "steps": [{"action": "write_fact", "on": "record", "body": {"kind": "seen"}}]}
        s.nodes = {AUTO: (auto, OP), CARD: ({"kind": "Card"}, PERSON), SCOPE: ({"kind": "Collection"}, OP), ACCOUNT: ({"kind": "Collection"}, PERSON),
                   PLACE: ({"kind": "StreamPlace"}, WID), GRANT: ({"kind": "Grant"}, PERSON)}
        s.places = ["100"]
        s.events = [{"id": i, "place": p, "node": CARD, "body": {"op": "node.create"}, "source": "core", "by": PERSON, "at": "t"} for i, p in ((7, 150), (8, 160))]

    def fault(s, what):
        left = s.faults.get(what)
        e = left.pop(0) if left else None
        if e: raise e

    def get_node(s, caller, nid, q=None):
        s.fault({PLACE: "place", AUTO: "automation", CARD: "card", ACCOUNT: "collection", GRANT: "grant"}.get(nid))
        if nid not in s.nodes: raise Fail(404)
        body, by = s.nodes[nid]
        facts = [{"body": {"kind": "stream_place", "lo": lo}, "source": "worker", "by": WID} for lo in reversed(s.places)] if nid == PLACE else []
        return {"id": nid, "rev": 1, "by": by, "body": json.dumps(body), "facts": facts}

    def kept_at(s, wid, node, slot):
        """the worker's place, where it keeps it (run_kept, as runs/rows.kept_at answers)"""
        s.fault("place")
        return {"body": {"kind": slot, "pos": int(s.places[-1])}} if s.places else None

    def walk(s, caller, q):
        node, kind = q["node"][0], q["kind"][0]
        if node == COLL: s.fault("list"); return {"results": [{"id": AUTO}]}
        if node == CARD: s.fault("scope"); return {"results": [{"id": ACCOUNT}, {"id": SCOPE}]}
        if node == ACCOUNT and kind == "see": s.fault("holders"); return {"results": [{"id": GROUP}]}
        return {"results": []}

    def page(s, caller, after, hi, nodes, lim):
        """as stream/changes.read answers: the events after `after` up to hi, each with its position; the last position read; how many"""
        s.fault("own stream" if nodes else "stream")
        got = [dict(e, pos=e["place"]) for e in s.events if int(after) < e["place"] <= int(hi) and not nodes]
        return got, int(hi), len(got), False

    def write(s, caller, ops, pre=None, post=None):
        o = ops[0]
        if o["op"] == "node" and o["body"].get("kind") == "Work": s.items.append(o["key"])
        if o["op"] == "fact" and o["body"].get("kind") == "stream_place": s.places.append(str(o["body"]["pos"]))
        if o["op"] == "fact" and o["body"].get("kind") == "run": s.runs.append(o["body"])
        return [{}]

    def declared(s):
        s.fault("declarations")
        return {"account.new:items": {"body": {"kind": "Collection"}, "rights": []}, "account.right:items:%s" % GROUP: {"kind": "see"}}

    def setups(s, op): s.fault("setups"); return {}


def started(core):
    stand_in(types.SimpleNamespace(get_node=core.get_node, write=core.write, Fail=Fail, seedkeys=keys, op_writer=lambda by: by == OP,
                                   AGENT=types.SimpleNamespace(v=None), reads=types.SimpleNamespace(walk=core.walk), declared=core.declared,
                                   flow=types.SimpleNamespace(mark=lambda op: core.at, top=lambda op, lo, lim: (core.at, False), page=core.page,
                                                              kept_at=core.kept_at)))
    loading.setups, loading.live_ids, loading.listed = core.setups, lambda op: frozenset(), lambda n: True
    loading.load_key = lambda op, ids: {i: (1, False) for i in ids if i in core.nodes}   # (rev, ended) of what the operator sees, as get_node answers
    grants.grant_problem = lambda g, facts, *a, **k: None if g else "no grant"
    grants.new_account = lambda now=False: [{"key": "items"}] if (calls.declared_now if now else calls.declared)() else []   # as the real one
    step_kinds.own_groups = lambda me: {me, GROUP}
    w = worker.Worker(OP); w.wid, w.since, w.held = WID, "2026-12-01T00:00:00+00:00", False
    w.L = types.SimpleNamespace(up=False)   # no listener: each turn reads the stream
    return w


def turns(w, n=6):
    """n turns of the triggers loop (its tick) -> how many failed. A failed turn is counted, and the next one is taken."""
    failed = figures.PHASES["triggers"]
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        for _ in range(n): triggers.tick(w)
    return figures.PHASES["triggers"] - failed


BAD = []


def check(name, ok, got):
    print("%s %s%s" % ("ok " if ok else "BAD", name, "" if ok else ": %s" % (got,)))
    if not ok: BAD.append(name)


def once(name, core, failed, before=None):
    """after the fault each card's item is queued exactly once, in order, the place has moved past it, and only the refused turns failed"""
    w = started(core)
    if before: before(w, core)
    n = turns(w)
    check(name, core.items == ["work:%s/create/%d" % (AUTO, i) for i in (7, 8)] and core.places[-1] == str(core.at) and n == failed, {"queued": core.items, "places": core.places, "failed turns": n})


def later(w, core):
    """the worker has read everything once and nothing was named since: its next window asks the operator's own part of the stream"""
    events, core.events, hold = core.events, [], core.faults
    core.faults, core.at = {}, 120
    turns(w, 1); core.events, core.faults, core.at = events, hold, 200


ACCOUNTS, PERSONAL = {"account": "items"}, {"on": "create", "kind": "Card", "grant": "svc-x"}
once("nothing refused", Core(), 0)
once("an identity's stream is cut twice", Core(stream=[Cut(), Cut()]), 2)

once("begin: the list of automations is cut", Core(list=[Cut()]), 1)
once("begin: the operator's own stream is cut", Core(**{"own stream": [Cut()]}), 1, later)
once("begin: the operator's own stream is cut while an automation's revision is asked", Core(**{"own stream": [None, Cut()]}), 1, later)
once("begin: the list is cut, then an identity's stream", Core(list=[Cut()], stream=[Cut()]), 2)
# after a cut the automations are read again only where they moved (loading.read_part): the list, unmoved, is not walked, and its cut waits
three = Core(list=[Cut()], stream=[Cut()], **{"own stream": [Cut()]})
once("begin: the operator's own stream is cut, then an identity's stream; the unmoved list is not read again", three, 2, later)
check("...the list's cut is still waiting: it was not read", len(three.faults.get("list", [])) == 1, three.faults)

once("place: refused for now, twice", Core(place=[busy(), busy()]), 2)
none = Core(); none.places = []; w = started(none); n = turns(w)
check("place: none was ever kept: the worker starts from now", none.items == [] and n == 0 and w.win["lo"] == 200, (none.items, n, w.win))

once("list: the live Setups are refused for now", Core(setups=[busy()]), 1)
once("list: the list is refused for now", Core(list=[busy()]), 1)
once("list: one automation is refused for now", Core(automation=[busy()]), 1)
once("list: a refusal that is no wait keeps the last list and goes on", Core(list=[None, Fail(403)]), 0, lambda w, core: w.load())

once("fire: the node is refused for now", Core(card=[busy()]), 1)
once("fire: the scope is refused for now", Core(scope=[busy()]), 1)
once("an account scope, nothing refused", Core(ACCOUNTS), 0)
for what in ("scope", "collection", "holders", "declarations"):
    once("fire: an account scope, its %s refused for now" % what, Core(ACCOUNTS, **{what: [busy()]}), 1)
once("a grant trigger, nothing refused", Core(SCOPE, PERSONAL), 0)
for what in ("scope", "collection", "grant", "declarations"):
    once("fire: a grant trigger, its %s refused for now" % what, Core(SCOPE, PERSONAL, **{what: [busy()]}), 1)
# a read that waits for a lock waits as long as the lock is held. One that is always past its bound holds the stream back a bounded number
# of turns, never for good: the automation's run is filed as refused by the core, and the stream goes on
TRIES = getattr(state, "FIRE_BUSY_TRIES", 8)
# a short overload loses no event: many more turns than FIRE_BUSY_TRIES within FIRE_BUSY_S, then the read answers again
brief = Core(scope=[busy() for _ in range(3 * TRIES)]); w = started(brief); n = turns(w, 3 * TRIES + 4)
check("fire: refused for now many turns within FIRE_BUSY_S: nothing is filed as refused, and each card is queued once it answers",
      brief.items == ["work:%s/create/%d" % (AUTO, i) for i in (7, 8)] and brief.runs == [], {"queued": brief.items, "runs": brief.runs, "failed turns": n})
state.FIRE_BUSY_S = state.FIRE_BOUND_S = 0.0   # below: only the turns count
waited = state.C["busy_waits"]
locked = Core(scope=[Fail(503, "lock", reason="lock_wait") for _ in range(4 * TRIES)]); w = started(locked); n = turns(w, 3 * TRIES)
check("fire: a scope that waits for a lock is never left out, however many turns: nothing is filed, the place stays, and each turn is counted",
      locked.items == [] and locked.runs == [] and n == 3 * TRIES and state.C["busy_waits"] - waited == n,
      {"queued": locked.items, "runs": locked.runs, "failed turns": n, "counted": state.C["busy_waits"] - waited})
cut = lambda: Fail(503, "the transaction ran past the bound", reason="bound")
stuck = Core(scope=[cut() for _ in range(4 * TRIES)]); w = started(stuck); n = turns(w, 3 * TRIES)
check("fire: a scope always cut off at its bound: each event is left after FIRE_BUSY_TRIES turns, filed as refused, and the place moves on",
      stuck.items == [] and stuck.places[-1] == "200" and n == 2 * (TRIES - 1) and [r["state"] for r in stuck.runs] == ["refused", "refused"]
      and all(r.get("reason") == "core refused" for r in stuck.runs), {"queued": stuck.items, "places": stuck.places, "failed turns": n, "runs": stuck.runs})
# the event's own node refused past its last try: only the automations the event could fire are filed, never one it rules out itself
shared = Core(); w = started(shared); filed = []
w.last_run = lambda aid, *_a, **_k: filed.append(aid)
on = lambda i, t: {"id": u(i), "rev": 1, "body": {"kind": "Automation", "trigger": t}}
can, cannot, fact = on(0xB1, {"on": "create", "kind": "Card"}), on(0xB2, {"on": "change", "kind": "Card"}), on(0xB3, {"on": "fact", "fact_kind": "note", "kind": "Card"})
ev = {"id": 9, "node": CARD, "source": "core", "by": None, "body": {"op": "node.create"}}
w.firing, w.firing_node = can, True
got = [w.busy_past((9, ME), ME, ev, cut(), [can, cannot, fact]) for _ in range(TRIES)]
check("fire: a shared node refused past its last try files only the automations the event could fire (not a change or a fact trigger)",
      got[-1] is True and filed == [can["id"]], {"filed": filed, "got": got})
gone = Core(card=[Fail(404), Fail(404)]); w = started(gone); n = turns(w)
check("fire: a node that run_as may not see fires nothing, and the worker goes on", gone.items == [] and n == 0 and w.win["lo"] == 200, (gone.items, n, w.win))

run = Core(SCOPE, PERSONAL, grant=[busy()]); w = started(run); card = {"id": CARD, "by": PERSON, "body": {"kind": "Card"}}
try: got = w.grant_owner(ME, CARD, card, "svc-x")
except Fail as f: got = f.status
check("grant_owner: a Grant refused for now raises, and is not nobody", got == 503 and w.grant_owner(ME, CARD, card, "svc-x") == PERSON, got)
# the declarations are read once for one owner: a second read could answer otherwise than the first
run = Core(SCOPE, PERSONAL); w = started(run); reads = [0]; real = run.declared
def counted(): reads[0] += 1; return real()
run.declared = counted
stand = calls.settings.declared; calls.settings.declared = counted
got = w.grant_owner(ME, CARD, card, "svc-x"); calls.settings.declared = stand
check("grant_owner: one read of the declarations", got == PERSON and reads[0] == 1, (got, reads))

print("worker cut read: %d bad" % len(BAD))
sys.exit(1 if BAD else 0)
