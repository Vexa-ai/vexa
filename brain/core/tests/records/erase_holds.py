"""An erase that has begun to end things outside the brain ends erased, also when its transaction dies after the outside step.
The API's own erase order (connections/hooks.py erase_stopped) runs against the database, with the calls to the broker recorded instead of
sent. P's erase dies after the broker has ended P's hook and connections; the stop's clock is then moved on past STOP_MINUTES. P stays
refused by every door, and the delete sweep's pass on P's entry (erase/account_end_sweep.py run_one) erases P, any number of times with the same
result. An erase that told the broker nothing still lapses: Q is let in again once Q's stop is old. A member of the operator's group,
whom the sweep does not erase, is refused before anything outside is told."""

import contextlib
import os
import sys

import psycopg

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.connections import calls
from core.api.connections import hooks
from core.api import erase as api_erase
from core.api.signin import account_end
from core.api.signin import account_end_sweep
from core.api.records import keys as records_keys
from core.tests.api.stand_in import stand_in
from lc import *

C = Checks(); numbers = {}
w, op = world("core_erase_holds"); records_keys.OPERATOR = op   # the API reads the operator from the database at start
P = person(w, 2, "P"); Q = person(w, 3, "Q")
g = group(w, op, "a group P is in"); w.link(op, P, g, CHANGE)
w.run(P, "INSERT INTO fact (node, body, source) VALUES (%s, %s, %s)", (g, J({"kind": "group-hook", "hook_id": "hk_" + "a" * 32}), hooks.HOOK_RECORD))
H = "erase-holds:" + P


class FakeS:
    class Fail(Exception):
        def __init__(s, status, msg, **k): s.status, s.msg = status, msg
    @staticmethod
    @contextlib.contextmanager
    def tx(me):
        with As(w.app, me) as c: yield c
    @staticmethod
    def write(caller, ops, pre=None, **k):
        """the facts of `ops`, written as `caller` after `pre`, in one transaction"""
        with As(w.app, caller) as c:
            if pre: pre(c)
            for o in ops: c.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, %s)", (o["node"], J(o["body"]), o["source"]))


def door(who):
    """what a door answers the person now"""
    try: api_erase.not_ended(who); return "let in"
    except FakeS.Fail as e: return "refused" if e.status == 403 else "status %s" % e.status


told, queued = [], []
def call(cfg, role, actor, session, m, path, body):
    told.append(path.split("/")[2]); return 200, {}


def died():
    raise psycopg.OperationalError("terminating connection due to administrator command")


def later(who, minutes=16):
    """moves the person's erase clock on: their stop and their delete facts are `minutes` older"""
    w.su.execute("ALTER TABLE fact DISABLE TRIGGER USER")
    try: w.su.execute("UPDATE fact SET at = at - make_interval(mins => %s) WHERE node = %s AND source IN ('erase', 'signin')", (minutes, who))
    finally: w.su.execute("ALTER TABLE fact ENABLE TRIGGER USER")


def left(who):
    """the facts left on the person's own node, but the erase receipt"""
    return w.one("SELECT count(*) FROM fact WHERE node = %s AND NOT (source = 'erase' AND body->>'op' = 'erase')", (who,))


stand_in(FakeS); calls.CFG = {"stand-in": True}; calls.call = call; account_end.queue = lambda person, h, *when: queued.append({"kind": "delete-due", "person": person, "hash": h})

try: hooks.erase_stopped(P, died, H); r = "ended"
except psycopg.Error: r = "died"
numbers["broker calls before the transaction died"] = len(told)
C.add("P's erase dies after the broker ended P's hook and connections", r == "died" and told == ["hooks", "connections"], (r, told))
C.add("... P is not erased", not erased(w, P))
C.add("... and stays refused by the doors", door(P) == "refused", door(P))
later(P)
C.add("16 minutes later P is still refused: no one comes back half cut off", door(P) == "refused", door(P))
C.add("... and P's own delete state says it is being deleted", account_end.own_state(P)[0] == "deleting", account_end.own_state(P))
entries = [e for e in queued if e.get("kind") == "delete-due" and e.get("person") == P]
C.add("... and the delete sweep has P's erase on its queue", [e.get("hash") for e in entries] == [H], queued)

def sweep_pass():
    told.clear()
    try: return account_end_sweep.run_one(P, H, 0.0), told[:]
    except Exception as e: return type(e).__name__, told[:]
first = sweep_pass()
C.add("the sweep's pass ends the hook and connections again, then erases P", first == (True, ["hooks", "connections"]) and erased(w, P), first)
again = [sweep_pass() for _ in range(3)]
C.add("passes after it erase nothing more and tell the broker nothing", again == [(False, [])] * 3 and erased(w, P), again)
numbers["facts left on P's node but the receipt"] = left(P)
C.add("nothing of P's erase is left on P's node but the receipt", numbers["facts left on P's node but the receipt"] == 0, left(P))

told.clear(); mark = api_erase.stop(Q)
C.add("Q stopped, the broker not told yet: Q is refused", door(Q) == "refused" and told == [], (door(Q), told))
later(Q)
C.add("16 minutes later Q's stop has lapsed: Q is let in again, as before", door(Q) == "let in", door(Q))
HQ = "erase-holds:" + Q
mark = api_erase.stop(Q); account_end.hold(Q, mark, HQ); later(Q)
C.add("a held stop 16 minutes old still refuses Q", door(Q) == "refused", door(Q))
taken = api_erase.stop(Q)
C.add("... and is made anew by the sweep that takes it up, Q refused throughout", taken != mark and door(Q) == "refused", (taken, mark, door(Q)))
try: api_erase.stop(Q); second = "taken twice"
except api_erase.UnderWay: second = "under way"
C.add("... by one sweep only: a second one is told the erase is under way", second == "under way", second)
account_end.hold(Q, taken, HQ)
holds = w.one("SELECT count(*) FROM fact WHERE node = %s AND source = 'signin' AND body->>'kind' = 'delete-run'", (Q,))
C.add("... and the erase is held once: one hold and one queue entry", holds == 1 and [e.get("hash") for e in queued].count(HQ) == 1, (holds, queued))

M = person(w, 4, "M")
og = w.run(op, "SELECT id::text FROM core_node_key('operator:group', %s)", (J({"kind": "Group", "name": "Operator"}),))[0][0]
until = w.one("SELECT (now() + interval '1 day')::text")                     # M consents, and a member adds M
w.must(M, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'consent')", (M, J({"consent": "member", "group": og, "until": until})))
w.run(op, "SELECT core_member_add(%s, %s)", (M, og)); told.clear()
try: hooks.erase_stopped(M, lambda: erase(w, M), "erase-holds:" + M); r = "erased"
except FakeS.Fail as e: r = "refused %s" % e.status
C.add("a member of the operator's group is refused before the broker is told, and let in again", r == "refused 403" and told == []
      and door(M) == "let in" and not erased(w, M), (r, told, door(M)))
stand_in(None)

finish("erase_holds", C, "an erase that has begun to end things outside ends erased, also when its transaction dies after the outside step",
       numbers, "one fresh database; the API's own erase order with the calls to the broker recorded, and the sweep's pass on the entry; "
       "the clock moved by moving the erase facts back 16 minutes; acts as core_app")
