"""create_in_offline_test.py · security finding create-link-see, offline (no database): op_node refuses a field it does not read
("in", or any other) with 400 before it runs a single statement, so a refused create reads and writes nothing and answers the same
whether the named collection exists or not; the fields it does read still pass the check.
  python3 core/api/create_in_offline_test.py"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from client import Checks
import server as S

C = Checks()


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
        S.op_node(NoDb(), dict({"op": "node", "body": {"kind": "Note"}}, **extra), {}); out = "let through"
    except S.Fail as f: out = (f.status, f.extra.get("reason"))
    except RuntimeError: out = "reached the database"
    C.add("a node op with %s: 400 unknown_field, before any statement" % sorted(extra), out == (400, "unknown_field") and NoDb.ran == 0, out)

NoDb.ran = 0
try: S.op_node(NoDb(), {"op": "node", "body": {"kind": "Note"}, "key": "k", "as": "n"}, {}); out = "no database reached"
except S.Fail as f: out = (f.status, str(f))
except RuntimeError: out = "reached the database"
C.add("a node op with only its own fields passes the field check (and goes on to the database)", out == "reached the database", out)
C.add("NODE_FIELDS is OP_FIELDS['node'] without its marks", S.NODE_FIELDS == {"body", "key", "id", "as", "space"}, S.NODE_FIELDS)
C.done("create_in_offline_test")
