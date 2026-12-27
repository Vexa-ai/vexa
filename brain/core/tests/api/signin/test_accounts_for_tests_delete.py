"""A test account's delete writes its test-account-deleted fact only once the erase has returned: a failed erase leaves no such fact.
Stand-ins for the database and the writes, so no database is needed.
  python3 core/tests/api/signin/test_accounts_for_tests_delete.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
from core.api.signin import accounts_for_tests as aft
import contextlib, io, types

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
aft.above = types.SimpleNamespace(hooks=types.SimpleNamespace(erase_stopped=lambda tp, run, h=None: (done.append(("stopped", tp)), run())[1]))
aft.test_of = lambda me, tp: "n1"

done.clear(); aft.transaction = tx_of(fail=True)
st, a = aft.erase_test(ME, TP, "test-delete")
C.add("a failed erase answers 503", st == 503, (st, a))
C.add("...and writes no test-account-deleted fact", ("write", "test-account-deleted") not in done, done)

done.clear(); aft.transaction = tx_of()
st, a = aft.erase_test(ME, TP, "test-delete")
C.add("an erase that returned answers 200 with its receipt", st == 200 and a.get("receipt") == "receipt", (st, a))
deleted = [i for i, x in enumerate(done) if x == ("write", "test-account-deleted")]
erased = [i for i, x in enumerate(done) if x == ("sql", "SELECT erase")]
C.add("...and writes the test-account-deleted fact once, after the erase", len(deleted) == 1 and erased and deleted[0] > erased[0], done)
C.add("...and asks the end of its outside account before the erase, while the test person can still ask", done.index(("end", TP)) < erased[0], done)
C.add("...and the erase goes through the stop first (hooks.erase_stopped), after that end", done.index(("end", TP)) < done.index(("stopped", TP)) < erased[0], done)

def refused(caller, ops, **k): raise aft.errors.Fail(503, "the write failed")


done.clear(); aft.batch = types.SimpleNamespace(write=refused); out = io.StringIO()
with contextlib.redirect_stdout(out): st, a = aft.erase_test(ME, TP, "test-delete")
C.add("an erase that returned but whose fact cannot be written still answers 200", st == 200 and a.get("deleted") is True, (st, a))
C.add("...and logs the act, its test person and hash, so the receipt can be traced back",
      TP in out.getvalue() and ME in out.getvalue() and '"door":"test-delete"' in out.getvalue() and "hash " in out.getvalue(), out.getvalue())

C.done("accounts_for_tests_delete")
