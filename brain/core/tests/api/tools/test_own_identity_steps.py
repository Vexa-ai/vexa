"""R2 on the caller's own identity node (declared_call.step_id), offline: no database. A declared tool's step
may link TO or FROM the caller's own identity node only with a kind that passes no access (a number >= 100, not landing 110), and
only when the caller sent that id or the tool is vouched; every other step on it stays refused (edit, fact, end, unlink, a core kind)."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.tools import call
from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import os, sys, uuid

C = client.Checks()
me, other = str(uuid.uuid4()), str(uuid.uuid4())
SENT = {"n": me}


def refused(ops, args=SENT, vouched=False):
    return call.step_limits(me, [dict(a) for a in ops], args, vouched)


def own(bad):
    return any("own identity node" in b for b in bad)


C.add("to: a link to the caller's identity, kind 150, id sent: allowed", refused([{"op": "link", "src": "x", "dst": me, "kind": 150}]) == [])
C.add("from: a link from the caller's identity, kind 150, id sent: allowed", refused([{"op": "link", "src": me, "dst": "x", "kind": 150}]) == [])
C.add("from: a declared kind given as decimal text (\"150\") resolves and is allowed", refused([{"op": "link", "src": me, "dst": "x", "kind": "150"}]) == [])
C.add("from: kind 100 (the lowest declared number) allowed", refused([{"op": "link", "src": me, "dst": "x", "kind": 100}]) == [])
C.add("from: id not sent, tool not vouched: refused as a fixed id",
      any("did not send" in b for b in refused([{"op": "link", "src": me, "dst": "x", "kind": 150}], args={})))
C.add("from: id not sent, tool vouched: allowed", refused([{"op": "link", "src": me, "dst": "x", "kind": 150}], args={}, vouched=True) == [])
for k in ("member", "see", "change", "same-as", "in", "owned_by", "keeps"):
    C.add("from: a %s link (a core kind < 100) is refused" % k, refused([{"op": "link", "src": me, "dst": "x", "kind": k}]) != [])
    C.add("to: a %s link (a core kind < 100) is refused" % k, refused([{"op": "link", "src": "x", "dst": me, "kind": k}]) != [])
C.add("from: a landing link (110) is refused", refused([{"op": "link", "src": me, "dst": "x", "kind": 110}]) != [])
C.add("to: a landing link (110) is refused", refused([{"op": "link", "src": "x", "dst": me, "kind": 110}]) != [])
C.add("unlink from the caller's identity, kind 150: refused", own(refused([{"op": "unlink", "src": me, "dst": other, "kind": 150}])))
C.add("unlink to the caller's identity, kind 150: refused", own(refused([{"op": "unlink", "src": other, "dst": me, "kind": 150}])))
C.add("edit on the caller's identity: refused", own(refused([{"op": "edit", "id": me, "rev": 1, "body": {"kind": "Person"}}])))
C.add("fact on the caller's identity: refused", own(refused([{"op": "fact", "node": me, "source": "x", "body": {"a": 1}}])))
C.add("end on the caller's identity: refused", own(refused([{"op": "end", "id": me}])))
C.add("vouched or not: edit on the caller's identity still refused",
      own(refused([{"op": "edit", "id": me, "rev": 1, "body": {"kind": "Person"}}], vouched=True)))
C.add("a link from the caller's identity of kind 150 is not counted for the vouch check (no database read)", refused([{"op": "link", "src": me, "dst": me, "kind": 150}]) == [])
FILE = [{"op": "node", "as": "x", "body": {"kind": "Note"}}, {"op": "link", "src": "x", "dst": "box", "kind": "in"}]
C.add("a place that the caller did not send is refused, whatever the step", any("fixed place" in b for b in refused([FILE[0], {**FILE[1], "at": other}])))
C.add("one that the caller sent is allowed, and so is a vouched tool's own", refused([FILE[0], {**FILE[1], "at": me}]) == []
      and refused([FILE[0], {**FILE[1], "at": other}], vouched=True) == [])
C.add("a place or an end that is no text is refused in words", refused([FILE[0], {**FILE[1], "at": {"x": 1}}]) != [] and refused([FILE[0], {**FILE[1], "dst": {"x": 1}}]) != [])
C.add("a node pressed again was there before, so its name is not one that the call makes new",
      call.files_in_own_box(me, {**FILE[1], "dst": other, "at": me}, "link", {"x": False}, {me}) is False)
names, real = [], call.files_in_own_box
call.files_in_own_box = lambda me, a, op, made, known: names.append(dict(made)) or real(me, a, op, {}, known)
KEYED, AGAIN = {"op": "node", "key": "tool::k", "body": {"kind": "Note"}}, {"existing": "unend"}
for says, ops in (("before", [{**KEYED, **AGAIN, "as": "y"}, {**KEYED, "as": "x"}, FILE[1]]), ("after", [{**KEYED, "as": "x"}, FILE[1], {**KEYED, **AGAIN, "as": "y"}])):
    names.clear(); refused(ops); C.add("nor is one whose key another step presses again, " + says, names and names[-1].get("x") is False, names)
names.clear(); refused([{**KEYED, "as": "x"}, FILE[1]]); C.add("a keyed one that no step presses again is", names and names[-1].get("x") is True, names)
call.files_in_own_box = real
C.add("with no place named a fixed collection is refused", refused([FILE[0], {**FILE[1], "dst": other}]) != [])
C.done("declared_r2")
