"""transaction.shared (request/transaction.py), offline: the transaction that several callers' writes share gets the same
lock_timeout and jit setting as tx, as its first statement, so a write that waits on another's lock is refused before the request's
bound instead of being cancelled at it, and no statement in it is compiled by jit.
  python3 core/tests/api/request/test_shared_transaction.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.request import postgres
from core.api.request import time_bound
from core.api.request import transaction
from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import contextlib

C = client.Checks()
SENT = []


class Conn:
    def execute(s, sql, args=None): SENT.append((" ".join(sql.split()), args)); return s
    @contextlib.contextmanager
    def transaction(s): yield


class Slot:
    def __enter__(s): return Conn()
    def __exit__(s, *a): return False


postgres.Slot = Slot
time_bound.wait_ms = lambda: "4321ms"
with transaction.shared() as c: transaction.act_as(c, "w")
C.add("shared: lock_timeout is the time left, as tx sets it, before anything else", bool(SENT) and "set_config('lock_timeout', %s, true)" in SENT[0][0]
      and SENT[0][1] == ("4321ms",), SENT)
C.add("shared: jit is off, as tx sets it, before anything else", bool(SENT) and "set_config('jit', 'off', true)" in SENT[0][0], SENT)
C.add("shared: the caller is named after it", len(SENT) == 2 and "core.caller" in SENT[1][0], SENT)
C.done("shared_transaction")
