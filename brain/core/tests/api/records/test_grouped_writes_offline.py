"""grouped_writes._run (records/grouped_writes.py), offline (the database stood in for): once one write of a batch has waited on
the node's lock until lock_timeout, the writes after it get the same error without running, so the batch commits what came before.
  python3 core/tests/api/records/test_grouped_writes_offline.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import above
from core.api.records import grouped_writes
from core.api.records import operations
from core.api.request import transaction
from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import contextlib, psycopg

C = client.Checks()
RAN, COMMITTED = [], []


class Conn:
    def transaction(s): return contextlib.nullcontext()


@contextlib.contextmanager
def shared():
    yield Conn()
    COMMITTED.append(True)


transaction.shared = shared
transaction.act_as = lambda c, who: None
above.declared_tools.before_write = lambda *a, **k: None
def op_fact(c, op, made):
    RAN.append(op["n"])
    if op["n"] == 2: raise psycopg.errors.LockNotAvailable("lock timeout")
    return ({"id": op["n"]},)
operations.op_fact = op_fact

batch = [grouped_writes._Item("p%d" % n, {"n": n}) for n in (1, 2, 3, 4)]
grouped_writes._run(batch)
C.add("the write before the wait is written and committed", batch[0].result == {"id": 1} and batch[0].error is None and COMMITTED == [True],
      (batch[0].result, batch[0].error, COMMITTED))
C.add("the write that waited gets its lock error", isinstance(batch[1].error, psycopg.errors.LockNotAvailable), batch[1].error)
C.add("the writes after it do not run, and get the same lock error", RAN == [1, 2]
      and all(isinstance(it.error, psycopg.errors.LockNotAvailable) and it.result is None for it in batch[2:]), (RAN, [it.error for it in batch[2:]]))
C.add("every caller is answered", all(it.done.is_set() for it in batch))
RAN.clear(); COMMITTED.clear()
operations.op_fact = lambda c, op, made: (RAN.append(op["n"]), ({"id": op["n"]},))[1]
batch = [grouped_writes._Item("p%d" % n, {"n": n}) for n in (1, 2, 3)]
grouped_writes._run(batch)
C.add("with no wait, every write runs", RAN == [1, 2, 3] and all(it.error is None for it in batch), RAN)
C.done("grouped_writes_offline")
