"""get_nodes by key (records/nodes.py), offline (the database stood in for): two different keys that name one record (an alias and
the record's own key) each get their own entry, carrying its own key, and the record is read once; one key asked twice is answered
once; a key that names nothing is in missing.
  python3 core/tests/api/records/test_nodes_offline.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import budget
from core.api.records import keys as records_keys
from core.api.records import life
from core.api.records import nodes
from core.api.request import transaction
from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import contextlib, datetime

C = client.Checks()
ME, A, B, NONE = records_keys.fid(7), records_keys.fid(8), records_keys.fid(9), records_keys.fid(10)
NAMES = {"a": A, "alias-of-a": A, "b": B, "gone": NONE}
READ = []
records_keys.key_ids = lambda caller, ks, of=None, space=None: [NAMES[k] for k in ks]
budget.limit = lambda what: 1 << 20
transaction.tx = lambda *a, **k: contextlib.nullcontext()
nodes._node_q = lambda caller, i, q: {"room": 0}
life.now_of = lambda c, ids: {}                # the present of each: read in the same transaction, none here
def nodes_read(c, qs, ids):
    READ.extend(ids)
    return {i: (None if i == NONE else {"id": i, "at": datetime.datetime(2026, 1, 1)}) for i in ids}
nodes._nodes_read = nodes_read
def node_done(n, d):                       # as the real one: it changes the read it is given (at becomes text)
    d["at"] = d["at"].isoformat(); return d
nodes._node_done = node_done


def asked(*ks):
    READ.clear()
    try: return nodes.get_nodes(ME, {"key": list(ks)})
    except Exception as e: return "%s: %s" % (type(e).__name__, e)


got = asked("a", "alias-of-a", "b")
C.add("a key and its alias: an entry for each, with its own key, in the order asked", isinstance(got, dict)
      and [(n["id"], n["key"]) for n in got["nodes"]] == [(A, "a"), (A, "alias-of-a"), (B, "b")] and got["missing"] == [], got)
C.add("... and the record is read once", READ == [A, B], READ)
got = asked("alias-of-a", "gone", "a")
C.add("an alias, a key of nothing and the record's key: two entries and one missing", isinstance(got, dict)
      and [n["key"] for n in got["nodes"]] == ["alias-of-a", "a"] and got["missing"] == ["gone"], got)
got = asked("a", "a")
C.add("one key asked twice: one entry", isinstance(got, dict) and [n["key"] for n in got["nodes"]] == ["a"], got)
got = nodes.get_nodes(ME, {"ids": [",".join([A, A, B])]})
C.add("ids: a repeated id is answered once", [n["id"] for n in got["nodes"]] == [A, B], got)
C.done("nodes_offline")
