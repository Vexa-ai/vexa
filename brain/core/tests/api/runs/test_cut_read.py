"""A read of the worker that the database cuts off loses no event and stops nothing: a window whose beginning failed (its automations, or
the operator's own part of the stream) is begun again on the next turn, from the same place, with the automations read again, and each
event fires exactly once. Run for real in the worker (triggers.tick) against a stand-in core, the faults of a case one after the other.

  python3 core/tests/api/runs/test_cut_read.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

import contextlib
import io
import json
import types

from core.api.records import keys
from core.api.records import limits
from core.api.runs import figures
from core.api.runs import loading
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


AUTO, SCOPE, CARD = u(0xA1), u(0x51), u(0xC1)
ME = keys.key_id(OP, "automation-identity:%s" % AUTO)


class Fail(Exception):
    def __init__(s, status, msg="", **extra): super().__init__(msg); s.status, s.extra = status, extra


class Cut(Exception):
    """what the driver raises for a statement cancelled at its bound: no Fail"""


class Core:
    """One automation, and two cards made at places 150 and 160. The place kept is 100 and the stream is at 200. faults: {what is read: [what the
    next reads of it raise, or None]}"""
    def __init__(s, **faults):
        s.faults, s.items, s.at = faults, [], 200
        auto = {"kind": "Automation", "name": "on each card", "run_as": ME, "scope": SCOPE, "trigger": {"on": "create", "kind": "Card"},
                "steps": [{"action": "write_fact", "on": "record", "body": {"kind": "seen"}}]}
        s.nodes = {AUTO: (auto, OP), CARD: ({"kind": "Card"}, PERSON), SCOPE: ({"kind": "Collection"}, OP),
                   PLACE: ({"kind": "StreamPlace"}, WID)}
        s.places = ["100"]
        s.events = [{"id": i, "place": p, "node": CARD, "body": {"op": "node.create"}, "source": "core", "by": PERSON, "at": "t"} for i, p in ((7, 150), (8, 160))]

    def fault(s, what):
        left = s.faults.get(what)
        e = left.pop(0) if left else None
        if e: raise e

    def get_node(s, caller, nid, q=None):
        if nid not in s.nodes: raise Fail(404)
        body, by = s.nodes[nid]
        facts = [{"body": {"kind": "stream_place", "lo": lo}, "source": "worker", "by": WID} for lo in reversed(s.places)] if nid == PLACE else []
        return {"id": nid, "rev": 1, "by": by, "body": json.dumps(body), "facts": facts}

    def walk(s, caller, q):
        node = q["node"][0]
        if node == COLL: s.fault("list"); return {"results": [{"id": AUTO}]}
        if node == CARD: return {"results": [{"id": SCOPE}]}
        return {"results": []}

    def window(s, caller, lo, hi, t, after, nodes, lim):
        s.fault("own stream" if nodes else "stream")
        return [e for e in s.events if int(lo) <= e["place"] < int(hi) and e["id"] > after and not nodes]

    def write(s, caller, ops, pre=None, post=None):
        o = ops[0]
        if o["op"] == "node" and o["body"].get("kind") == "Work": s.items.append(o["key"])
        if o["op"] == "fact" and o["body"].get("kind") == "stream_place": s.places.append(o["body"]["lo"])
        return [{}]


def started(core):
    stand_in(types.SimpleNamespace(get_node=core.get_node, write=core.write, Fail=Fail, seedkeys=keys, op_writer=lambda by: by == OP,
                                   AGENT=types.SimpleNamespace(v=None), reads=types.SimpleNamespace(walk=core.walk),
                                   flow=types.SimpleNamespace(mark=lambda op: (str(core.at), "t"), top=lambda op, lo, lim: (str(core.at), "t", False), window=core.window)))
    loading.setups, loading.live_ids, loading.listed = lambda op: {}, lambda op: frozenset(), lambda n: True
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


once("nothing refused", Core(), 0)
once("an identity's stream is cut twice", Core(stream=[Cut(), Cut()]), 2)

once("begin: the list of automations is cut", Core(list=[Cut()]), 1)
once("begin: the operator's own stream is cut", Core(**{"own stream": [Cut()]}), 1, later)
once("begin: the operator's own stream is cut while an automation's revision is asked", Core(**{"own stream": [None, Cut()]}), 1, later)
once("begin: the list is cut, then an identity's stream", Core(list=[Cut()], stream=[Cut()]), 2)
once("begin: the operator's own stream is cut, then the list, then an identity's stream", Core(list=[Cut()], stream=[Cut()], **{"own stream": [Cut()]}), 3, later)

print("worker cut read: %d bad" % len(BAD))
sys.exit(1 if BAD else 0)
