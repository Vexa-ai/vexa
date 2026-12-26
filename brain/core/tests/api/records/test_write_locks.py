"""What a write tells the database before its first change (records/kinds.py links_of), and how a write is begun again when the database asks
for it (records/batch.py): once more alone, at most STARTS times, never for another refusal. No database."""

import contextlib
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..")))

import psycopg

from core.api.records import batch, kinds
from core.api.request import errors, transaction
from core.tests import client
from core.tests.api import stand_in  # noqa: F401  hands each folder what it asks of the ones above

C = client.Checks()
A, B = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"

for name, ops, links in (
    ("a new record filed in a folder: the record is made here, so it is left out", [{"op": "node", "as": "n", "body": {}}, {"op": "link", "src": "$n", "dst": B, "kind": "in"}], [{"kind": 5, "dst": B}]),
    ("a record that was there before is named", [{"op": "link", "src": A, "dst": B, "kind": 5}], [{"kind": 5, "src": A, "dst": B}]),
    ("a grant that ends", [{"op": "unlink", "src": A, "dst": B, "kind": "see"}], [{"kind": 2, "src": A, "dst": B, "ends": True}]),
    ("a record in a group's names", [{"op": "node", "space": B, "body": {}}], [{"kind": 3, "ends": True}]),
    ("a link of a package's own kind, a fact and an unknown kind lock nothing", [{"op": "link", "src": A, "dst": B, "kind": 120}, {"op": "fact", "node": A}, {"op": "link", "src": A, "dst": B, "kind": "no-such"}], []),
):
    C.add(name, kinds.links_of(ops) == links, kinds.links_of(ops))


class Conn:
    """a connection that refuses the first statements asked for locks, with one SQLSTATE each"""
    def __init__(s, refusals): s.refusals, s.alone = list(refusals), []

    def execute(s, sql, args=()):
        if "core_write_locks" in sql:
            s.alone.append(args[1])
            if s.refusals: raise s.refusals.pop(0)
        return s

    def fetchone(s): return (None,)
    def fetchall(s): return []


@contextlib.contextmanager
def on(conn):
    real = transaction.tx
    transaction.tx = lambda *_a, **_k: contextlib.nullcontext(conn)
    try: yield
    finally: transaction.tx = real


def written(*refusals):
    conn, ran = Conn(refusals), []
    op = {"op": "link", "src": A, "dst": B, "kind": "in"}
    real = batch.operations.OPS["link"]
    batch.operations.OPS["link"] = lambda c, a, refs: (ran.append(1) or {"src": A, "dst": B, "kind": "in"}, [])
    try:
        with on(conn): out = batch.write(A, [op])
    except errors.Fail as f: out = (f.status, f.extra.get("reason"))
    finally: batch.operations.OPS["link"] = real
    return conn.alone, len(ran), out


def again(): return psycopg.errors.SerializationFailure("start again")


C.add("no conflict: one start, beside other filings", written()[:2] == ([False], 1), written())
C.add("one conflict: begun again, alone, and written once", written(again())[:2] == ([False, True], 1), written(again()))
three = written(again(), again(), again())
C.add("a conflict each time: 503, to be tried again by the caller, and nothing written", three == ([False, True, True], 0, (503, "deadlock")), three)
other = written(psycopg.errors.InsufficientPrivilege("no"))
C.add("any other refusal is not begun again", other[0] == [False] and other[1] == 0 and other[2][0] in (403, 404), other)
C.done("write locks")
