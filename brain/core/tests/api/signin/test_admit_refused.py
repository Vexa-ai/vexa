"""An open sign-in refused for its rate is counted and logged: past rate_minute new people a minute in this process the next one is
refused, admit.REFUSED counts it under its kind, and one log line a minute for each rate gives the count, written outside the rate lock
(never the address). An invite list that cannot be read admits nobody, and the sign-in says so by a word of its own. No database.
  python3 core/tests/api/signin/test_admit_refused.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
from core.api.request import transaction
from core.api.signin import admit
from core.api.signin import session
import contextlib, io, threading

C = client.Checks()
CFG = {"rate_address": 100, "rate_minute": 30}
out = io.StringIO()
with contextlib.redirect_stdout(out):
    got = [admit.rate_ok(CFG, "person%d@example.test" % i, True) for i in range(31)]
C.add("30 new people pass, the 31st is refused", got == [True] * 30 + [False], got)
C.add("...and the refusal is counted under new", dict(getattr(admit, "REFUSED", {})).get("new") == 1, getattr(admit, "REFUSED", None))
lines = [x for x in out.getvalue().splitlines() if "refused" in x]
C.add("...and logged once, naming the rate and not the address", len(lines) == 1 and "rate_minute" in lines[0] and "@" not in lines[0], out.getvalue())

out = io.StringIO()
with contextlib.redirect_stdout(out):
    again = [admit.rate_ok(CFG, "same@example.test", False) for _ in range(101)]
C.add("a returning address past rate_address is refused and counted under address",
      again[-1] is False and dict(getattr(admit, "REFUSED", {})).get("address") == 1, (again[-3:], getattr(admit, "REFUSED", None)))


class Free(io.StringIO):
    """stdout that, at each write, asks from another thread whether the rate lock is free"""
    free = []
    def write(s, text):
        if text.strip():
            got = []; t = threading.Thread(target=lambda: got.append(session.LOCK.acquire(timeout=0.5) and (session.LOCK.release() or True)))
            t.start(); t.join(); Free.free.append(bool(got and got[0]))
        return super().write(text)


admit.SAID.clear(); out = Free()
with contextlib.redirect_stdout(out):
    flood = [admit.rate_ok(CFG, "person%d@example.test" % (100 + i), True) for i in range(50)]
lines = [x for x in out.getvalue().splitlines() if "refused" in x]
C.add("a flood of 50 refusals within the minute: each counted, one log line, with the count at its first", not any(flood)
      and admit.REFUSED["new"] == 51 and len(lines) == 1 and "; 2 refused since" in lines[0], (admit.REFUSED, lines))
C.add("...written while the rate lock is free", Free.free == [True], Free.free)

LIST = {"open": True, "invited_only": True, "allow": [], "hd": ["example.com"]}
def down(*a, **kw): raise RuntimeError("no answer from the database")
real_tx, transaction.tx = transaction.tx, down
try:
    C.add("a list that cannot be read: nobody is admitted, and the word is not «not listed»", admit.admission(LIST, "ann@gmail.com", "", "s", True) == (None, "list_not_read"))
    C.add("...and a session's or a token's own check stays a plain no", admit.invited(LIST, "ann@gmail.com", "s") is False and admit.listed("ann@gmail.com", "s") is False)
    C.add("an address of ours is refused with no read of the list", admit.admission(LIST, "ann@mail.example.com", "", "s", True) == (None, "own_domain"))
    C.add("open sign-in off: not listed, with no read", admit.admission(dict(LIST, open=False), "ann@gmail.com", "", "s", True) == (None, "not_listed"))
finally: transaction.tx = real_tx
C.done("admit_refused")
