"""Security finding create-link-see, offline (no database): a write refuses a node op's field op_node does not read (operations.unknown_fields, at the write's door)
("in", or any other) with 400 before it runs a single statement, so a refused create reads and writes nothing and answers the same
whether the named collection exists or not; the fields it does read still pass the check.
  python3 core/tests/api/records/test_create_in_offline.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import operations
from core.api.request import errors
from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import os, sys

C = client.Checks()


class NoDb:
    """a connection that fails the test if op_node reaches the database"""
    ran = 0
    def execute(s, *a, **k):
        NoDb.ran += 1
        raise RuntimeError("reached the database")


for extra in ({"in": "9f0be8a6-0000-4000-8000-000000000000"}, {"in": "95dc2d6c-0000-4000-8000-000000000000"}, {"filed_in": "x"},
              {"links": [{"kind": "in", "dst": "x"}]}):
    NoDb.ran = 0
    try:
        a = dict({"op": "node", "body": {"kind": "Note"}}, **extra)
        operations.unknown_fields(a); operations.op_node(NoDb(), a, {}); out = "let through"   # as the write's door runs them (records/batch.py)
    except errors.Fail as f: out = (f.status, f.extra.get("reason"))
    except RuntimeError: out = "reached the database"
    C.add("a node op with %s: 400 unknown_field, before any statement" % sorted(extra), out == (400, "unknown_field") and NoDb.ran == 0, out)

NoDb.ran = 0
try: operations.op_node(NoDb(), {"op": "node", "body": {"kind": "Note"}, "key": "k", "as": "n"}, {}); out = "no database reached"
except errors.Fail as f: out = (f.status, str(f))
except RuntimeError: out = "reached the database"
C.add("a node op with only its own fields passes the field check (and goes on to the database)", out == "reached the database", out)
C.add("a node op reads body, and key, id, as and space when given", operations.OP_FIELDS["node"] == ("body", "key?", "id?", "as?", "space?"), operations.OP_FIELDS["node"])
C.done("create_in_offline_test")
