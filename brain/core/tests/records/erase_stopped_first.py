"""An erase stops the person before the broker is told to end what is theirs.
The API's own erase order (connections/hooks.py erase_stopped) runs against the database, with the calls to the broker recorded instead of
sent. At each call the person must already be refused as ended by every door and hold no grant, so no connection can be made between the
broker's end of theirs and the erase. When the broker refuses, the stop is taken back and nothing is erased."""

import contextlib
import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.connections import calls
from core.api.connections import hooks
from core.api.records import erase as api_erase
from core.tests.api.stand_in import stand_in
from lc import *

C = Checks(); numbers = {}
w, op = world("core_erase_stopped_first")
P = person(w, 2, "P"); Q = person(w, 3, "Q")
g = group(w, op, "a group P is in"); w.link(op, P, g, CHANGE)
w.run(P, "INSERT INTO fact (node, body, source) VALUES (%s, %s, %s)", (g, J({"kind": "group-hook", "hook_id": "hk_" + "a" * 32}), hooks.HOOK_RECORD))


class FakeS:
    class Fail(Exception):
        def __init__(s, status, msg, **k): s.status, s.msg = status, msg
    @staticmethod
    @contextlib.contextmanager
    def tx(me):
        with As(w.app, me) as c: yield c


def door(who):
    """what a door answers the person now: 'refused' when it refuses them as ended"""
    try: api_erase.not_ended(who); return "let in"
    except FakeS.Fail as e: return "refused" if e.status == 403 else "status %s" % e.status


seen = []; answer = {"st": 200}
def call(cfg, role, actor, session, m, path, body):
    who = session.split(":", 1)[1]
    seen.append((path.split("/")[2], door(who), api_erase.stopped(who)))
    return answer["st"], {}


stand_in(FakeS); calls.CFG = {"stand-in": True}; calls.call = call
C.add("before the erase P is let in by the doors", door(P) == "let in", door(P))

out = hooks.erase_stopped(P, lambda: erase(w, P))
numbers["calls to the broker"] = len(seen)
C.add("the broker is told twice: the group's hook, then P's connections", [s[0] for s in seen] == ["hooks", "connections"], seen)
C.add("at each call P is already refused by the doors", all(s[1] == "refused" for s in seen), seen)
C.add("... and holds no grant (the broker's check of a grant says no)", all(s[2] for s in seen), seen)
C.add("the erase then runs", out[0] == "done" and erased(w, P), out)

seen.clear(); answer["st"] = 502
try: hooks.erase_stopped(Q, lambda: erase(w, Q)); r = "erased"
except FakeS.Fail as e: r = "refused %s" % e.status
C.add("when the broker refuses, the erase is refused", r == "refused 502" and not erased(w, Q), r)
C.add("... Q was stopped while the broker was asked", [s[1] for s in seen] == ["refused"], seen)
C.add("... and the stop is taken back: Q is let in again and holds grants again", door(Q) == "let in" and not api_erase.stopped(Q), door(Q))
C.add("the application cannot write the stop's mark itself", w.act(Q, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'erase')",
                                                                    (Q, J({"op": "begin"}))) != "done")
stand_in(None)

finish("erase_stopped_first", C, "an erase stops the person before the broker is told, and takes the stop back when it fails", numbers,
       "one fresh database; the API's own erase order with the calls to the broker recorded; acts as core_app")
