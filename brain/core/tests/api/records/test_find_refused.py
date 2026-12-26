"""GET /v1/find with a stand-in database: what the database refuses is answered only once the transaction has closed. Finding the answer may open a
transaction of its own, and a request that held two connections could wait for ever on others that do the same.
  python3 core/tests/api/records/test_find_refused.py"""

import json
import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

import psycopg

from core.api.records import budget
from core.api.records import find
from core.api.request import errors
from core.api.request import transaction
from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above

C = client.Checks()
ME, BOX, GROUP = ("00000000-0000-4000-8000-0000000000%s" % x for x in ("09", "0a", "0b"))
PLACES = [GROUP, BOX]
budget.limit = lambda name: 1000


def refusal(kind, words, **more):
    """what the database raises, with the words the core gave it"""
    said = dict({"message_primary": words, "message_detail": None, "constraint_name": None, "source_function": "exec_stmt_raise"}, **more)
    return type("Refused", (kind,), {"diag": type("Diag", (), said)})(words)


class SeveralPlaces(psycopg.Error):
    sqlstate = "VX006"


class Database:
    """one transaction at a time; it counts how many are open when another is asked for"""
    def __init__(s, refuses): s.refuses, s.open, s.most = refuses, 0, 0

    def __enter__(s): s.open += 1; s.most = max(s.most, s.open); return s
    def __exit__(s, *raised): s.open -= 1

    def execute(s, sql, args=()):
        if "core_box_read" in sql: raise s.refuses
        return s

    def fetchone(s): return (True,)


def ask(refuses):
    db = Database(refuses); transaction.tx = lambda caller: db
    try: find.find(ME, {"in": [BOX], "at": [GROUP]})
    except errors.Fail as f: return f, db
    return None, db


f, db = ask(refusal(psycopg.errors.InsufficientPrivilege, "not a place you work in, or not one where this holds"))
C.add("a place the caller does not work in is 403, in the core's words", f and f.status == 403 and "not a place you work in" in f.msg, f and (f.status, f.msg))
C.add("no second transaction is open beside the first", db.most == 1 and db.open == 0, (db.most, db.open))
f, db = ask(refusal(SeveralPlaces, "you work in several places where this holds: say which", message_detail=json.dumps(PLACES)))
C.add("several places are 409 which_place, with the places", f and (f.status, f.extra.get("reason"), f.extra.get("places")) == (409, "which_place", PLACES), f and (f.status, f.extra))
C.add("and it too is answered after the transaction", db.most == 1 and db.open == 0, (db.most, db.open))
C.done("find refused")
