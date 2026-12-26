"""The webhooks an erase must switch off are found, whatever the person sees now.
A webhook of a group is made at the broker, and a fact on the group names it. When its maker is erased, the API switches off each one the
maker made and each one on a group that goes with them. This runs the API's own function against the database, with the call to the broker
recorded instead of sent."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.connections import calls
from core.api.connections import hooks
from core.tests.api.stand_in import stand_in
import contextlib, os, sys
from lc import *

C = Checks(); numbers = {}
w, op = world("core_erase_hooks")
P = person(w, 2, "P"); Q = person(w, 3, "Q")
def hook(who, g, letter):
    h = "hk_" + letter * 32
    w.run(who, "INSERT INTO fact (node, body, source) VALUES (%s, %s, %s)", (g, J({"kind": "group-hook", "hook_id": h}), hooks.HOOK_RECORD))
    return h
left, shared = group(w, op, "a group P left"), group(w, op, "a group P is in")
for g in (left, shared): w.link(op, P, g, CHANGE)
own = new(w, P, {"kind": "Group", "name": "a group of P's alone"}); w.link(P, P, own, MEMBER)
w.link(P, Q, own, CHANGE)
made_left, made_shared, others = hook(P, left, "a"), hook(P, shared, "b"), hook(op, shared, "c")
on_own, by_q = hook(P, own, "d"), hook(Q, own, "e")
w.unlink(P, Q, own, CHANGE); w.unlink(op, P, left, CHANGE)
C.add("P no longer sees the group they left", w.run(P, "SELECT core_may_see(%s)", (left,))[0][0] is False)
ask = lambda who: sorted(r[0] for r in w.run(who, "SELECT hook FROM core_erase_hooks()"))
C.add("the database names P's own, and each one on a group that goes", ask(P) == sorted([made_left, made_shared, on_own, by_q]), ask(P))
C.add("somebody else is told of their own, and of those on a group they alone run", (ask(Q), ask(op)) == ([by_q], sorted([others, made_left])), (ask(Q), ask(op)))


class FakeS:
    class Fail(Exception):
        def __init__(s, status, msg): s.status, s.msg = status, msg
    @staticmethod
    @contextlib.contextmanager
    def tx(me):
        with As(w.app, me) as c: yield c


off = []
stand_in(FakeS); calls.CFG = {"stand-in": True}
calls.call = lambda cfg, role, actor, session, m, path, body: (off.append(path.split("/")[3]), (200, {}))[1]
n = hooks.erase_hooks(P)
C.add("the API switches off exactly those", sorted(off) == sorted([made_left, made_shared, on_own, by_q]) and n == 4, (n, off))
w.run(P, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'note')", (shared, J({"meter": None, "use": 1.5})))
st, rc = erase(w, P)
C.add("a fact of theirs that only looks like a use neither stops the erase nor outlives it", w.one("SELECT count(*) FROM fact WHERE body ? 'meter'") == 0, st)
C.add("the erase runs, and names none that is still on", st == "done" and w.rows("SELECT body->>'hook_id' FROM fact WHERE body->>'kind' = 'group-hook'") == [(others,)], (st, rc))

finish("erase_hooks", C, "an erase finds the webhooks it must switch off, also on a group the person has left", numbers,
       "one fresh database; the API's own function with the call to the broker recorded; acts as core_app")
