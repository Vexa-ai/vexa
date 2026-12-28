"""A change trigger with a field fires for an edit only when that edit itself changed the field: the edit's earlier body (prev) is
compared with the body at the edit's own revision, not with the node as it is when the event is read. Two edits of one node, the first
sets f and the second g, both read after the second: a trigger on g queues one item, a trigger on f one item. Triggers.fire runs for
real; the node, its history and the queue are stand-ins, so no database is needed.
  python3 core/tests/api/runs/test_change_field.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
from core.api.records import nodes as records_nodes
from core.api.records import nodes as records_revisions
from core.api.runs import triggers
import json, types

C = client.Checks()
ME, NODE, BY = "00000000-0000-0000-0000-0000000000d1", "00000000-0000-0000-0000-0000000000d2", "00000000-0000-0000-0000-0000000000d3"
BODY = {1: {"kind": "Thing", "f": 0, "g": 0}, 2: {"kind": "Thing", "f": 1, "g": 0}, 3: {"kind": "Thing", "f": 1, "g": 1}}   # by revision


reads = []
def get_revision(caller, nid, rev, q=None): reads.append(rev); return {"id": nid, "rev": rev, "body": BODY[rev]}


triggers.records_revisions = types.SimpleNamespace(get_revision=get_revision)
triggers.records_nodes = types.SimpleNamespace(body_of=records_nodes.body_of,
                                               node_or_none=lambda caller, nid, kinds=None: {"id": NODE, "rev": 3, "body": BODY[3]})
triggers.runs_steps = types.SimpleNamespace(resolve=lambda *a: None)
queued = []
w = types.SimpleNamespace(op=None, from_hook=lambda *a: False, in_scope=lambda *a: True, fresh=lambda k, by: {"id": k, "by": by},
                          enqueue=lambda a, key, inp, depth, chain: queued.append((a["id"], inp["event"])))
w.body_after = lambda *a: triggers.Triggers.body_after(w, *a)
w.body_before = triggers.Triggers.body_before
EVS = [{"id": 10, "source": "core", "node": NODE, "by": BY, "body": {"op": "node.edit", "rev": 2, "prev": json.dumps(BODY[1])}},
       {"id": 11, "source": "core", "node": NODE, "by": BY, "body": {"op": "node.edit", "rev": 3, "prev": json.dumps(BODY[2])}}]


def auto(aid, field):
    return {"id": aid, "rev": 1, "body": {"trigger": {"on": "change", "kind": "Thing", "field": field}, "run_as": ME, "scope": {}, "steps": []}}


triggers.Triggers.fire(w, ME, EVS, [auto("on-g", "g"), auto("on-f", "f")])
C.add("a trigger on g queues one item, for the edit that set g", sorted(x for x in queued if x[0] == "on-g") == [("on-g", 11)], queued)
C.add("a trigger on f queues one item, for the edit that set f", sorted(x for x in queued if x[0] == "on-f") == [("on-f", 10)], queued)
C.add("the earlier edit's body is read once for both automations, the latest edit's not at all", reads == [2], reads)

queued.clear()
def unreadable(caller, nid, rev, q=None): raise triggers.errors.Fail(410, "revision %d is not kept" % rev)
triggers.records_revisions.get_revision = unreadable
triggers.Triggers.fire(w, ME, EVS, [auto("on-g", "g")])
C.add("a revision that cannot be read: the node as it is now decides, as before", sorted(queued) == [("on-g", 10), ("on-g", 11)], queued)
queued.clear()
def failing(caller, nid, rev, q=None): raise RuntimeError("no free connection")
triggers.records_revisions.get_revision = failing
try: triggers.Triggers.fire(w, ME, EVS, [auto("on-g", "g")]); got = "fired"
except RuntimeError: got = "raised"
C.add("a read that fails with a database error: fire() raises and is tried again, never judging by the node as it is now", got == "raised" and queued == [], (got, queued))
queued.clear()
def busy(caller, nid, rev, q=None): raise triggers.errors.Fail(503, "busy, retry", reason="busy")
triggers.records_revisions.get_revision = busy
try: triggers.Triggers.fire(w, ME, EVS, [auto("on-g", "g")]); got = "fired"
except triggers.errors.Fail as f: got = f.status
C.add("a revision read refused for now: fire() raises and is tried again, the node as it is now does not decide", got == 503 and queued == [], (got, queued))
C.done("change_field")
