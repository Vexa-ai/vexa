"""In limit mode a test account's make refused for the owner's write rate holds no claim, and one refused by the cap counts no writes.
Stand-ins for the database and the writes, so no database is needed.
  python3 core/tests/api/signin/test_accounts_for_tests_make.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
from core.api.signin import accounts_for_tests as aft
import contextlib, time, types

C = client.Checks()
ME, TP = "00000000-0000-0000-0000-0000000000c1", "00000000-0000-0000-0000-0000000000c2"
done = []   # what happened, in order


class Cursor:
    def __init__(s, fail): s.fail = fail
    def execute(s, sql, args=None):
        if s.fail and "core_erase_self" in sql: raise RuntimeError("the erase failed")
        done.append(("sql", sql.split()[0] + (" erase" if "core_erase_self" in sql else ""))); return s
    def fetchone(s): return ("receipt",)


def tx_of(fail=False):
    @contextlib.contextmanager
    def tx(*a, **k): yield Cursor(fail)
    return types.SimpleNamespace(tx=tx)


def write(caller, ops, **k):
    done.extend(("write", (o.get("body") or {}).get("kind")) for o in ops)
    return [{}]


aft.batch = types.SimpleNamespace(write=write)
aft.end_to_end_person = types.SimpleNamespace(end=lambda me, tp: done.append(("end", tp)))
aft.above = types.SimpleNamespace(hooks=types.SimpleNamespace(erase_hooks=lambda tp: None, erase_connections=lambda tp: None))
aft.test_of = lambda me, tp: "n1"

CFG = {"count_only": False}
aft.limits = types.SimpleNamespace(get=lambda k: 3, Missing=LookupError)
aft.keys = types.SimpleNamespace(OPERATOR="00000000-0000-0000-0000-0000000000c0")
aft.new_account = types.SimpleNamespace(own_nodes=lambda tp: False, budget_nodes=lambda cfg, tp: False)
counted = []


def writes(ok):
    def writes_ok(cfg, person, n, count=False, at=None): counted.append(n); return ok
    return writes_ok


def claims(): return [x for x in done if x == ("sql", "INSERT")]


done.clear(); counted.clear(); aft.transaction = tx_of(); aft.live_of = lambda c, me: 0
aft.admit = types.SimpleNamespace(writes_ok=writes(False), open_id=lambda op, s: TP)
st, why, n = aft.test_make(CFG, ME, {"kind": "test-account-entered"})
C.add("a make over the owner's write rate answers 429", st == 429, (st, why))
C.add("...and holds no claim", not claims(), done)

done.clear(); counted.clear(); aft.live_of = lambda c, me: 3
aft.admit = types.SimpleNamespace(writes_ok=writes(True), open_id=lambda op, s: TP)
st, why, n = aft.test_make(CFG, ME, {"kind": "test-account-entered"})
C.add("a make at the cap answers 429 (at most)", st == 429 and "at most" in why, (st, why))
C.add("...holds no claim and counts no writes", not claims() and not counted, (done, counted))

done.clear(); counted.clear(); aft.live_of = lambda c, me: 0
st, why, n = aft.test_make(CFG, ME, {"kind": "test-account-entered"})
C.add("a make under both is claimed once and its writes counted once", len(claims()) == 1 and counted == [aft.TEST_MAKE_WRITES], (done, counted))
# a claim whose transaction fails gives back the writes it counted, in limit mode and in count mode
from core.api.signin import admit as real_admit


class Broken(Cursor):
    def execute(s, sql, args=None):
        if sql.startswith("INSERT"): raise RuntimeError("the connection dropped")
        return super().execute(sql, args)


@contextlib.contextmanager
def broken_tx(*a, **k): yield Broken(False)


aft.admit = real_admit; aft.transaction = types.SimpleNamespace(tx=broken_tx)
for mode in (True, False):
    real_admit.RATE.clear()
    st, why, n = aft.test_make(dict(CFG, count_only=mode, writes_minute=aft.TEST_MAKE_WRITES), ME, {"kind": "test-account-entered"})
    left = [t for t in real_admit.RATE.get(("w", ME), [])]
    C.add("%s mode: a failed claim answers 503 and leaves no write counted" % ("count" if mode else "limit"), st == 503 and not left, (st, why, len(left)))
real_admit.RATE.clear(); t0 = time.time()
real_admit.writes_ok(dict(CFG, writes_minute=10), "p", 2, at=t0); real_admit.writes_ok(dict(CFG, writes_minute=10), "p", 1, at=t0 + 0.5)
real_admit.writes_back("p", 2, t0)
C.add("a failed claim gives back its own writes, and another write counted meanwhile stays", real_admit.RATE[("w", "p")] == [t0 + 0.5],
      real_admit.RATE.get(("w", "p")))
aft.transaction = tx_of()
st, why, n = aft.test_make(dict(CFG, writes_minute=aft.TEST_MAKE_WRITES), ME, {"kind": "test-account-entered"})
C.add("...so the next make within the minute is not refused for the rate", why != "too many test accounts made this minute", (st, why))
C.done("accounts_for_tests_make")
