"""A search with no collection named leaves out the versions of a setup that gave way to a newer one, and only those.
Checks: what is filed in the version in force is found; what is filed in an older one alone is not, but is found inside it, by its id and with
the ended records; a version in force elsewhere, a setup that never landed and a Collection that landed twice are not left out; each way of
reading (by kind, by words, by a condition, newest first and sorted) agrees. A fresh database; callers act as core_app."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.path.insert(0, BRAIN)

import json
from lib import *
J = json.dumps

DB = "core_find_old_setups"
su, app = fresh_db(DB); w = World(DB, su, app); C = Checks()
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
OP = w.person(9701, "operator"); su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
P = w.person(9702, "a reader")
LAND = "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 110)"

def mk(body): return w.run(OP, "SELECT core_node_new(%s)::text", (J(body),))[0][0]
def folder(kind, name, version):
    n = mk({"kind": kind, "name": name, "version": version, "shape": kind + "/1"}); w.link(OP, ALL, n, SEE); return n
def land(n): return w.act(OP, LAND, (ALL, n))
def item(name, *places):
    n = mk({"kind": "Page", "name": name, "word": "zebra"})
    for p in places: w.link(OP, n, p, IN)
    return n
def found(who, words=None, inside=None, ended=False, order=False, cond=None):
    if order: r = w.run(who, "SELECT id::text FROM core_find_sorted('Page', %s, %s::jsonb, %s, NULL, NULL, %s, NULL, NULL, NULL, NULL, NULL, false, 50, 5000)", (words, cond, inside, ended))
    else: r = w.run(who, "SELECT id::text FROM core_find('Page', %s, %s::jsonb, %s, NULL, NULL, %s, NULL, false, 50, 1000) WHERE id IS NOT NULL", (words, cond, inside, ended))
    return {x[0] for x in r}

one, two = folder("Setup", "Notes", 1), folder("Setup", "Notes", 2)
c1, c2 = folder("Collection", "Shelf", 1), folder("Collection", "Shelf", 2)
never = folder("Setup", "Draft", 1)
kept, new = item("kept", one, two), item("new", two)
left, gone = item("left", one), item("gone", one)
mine, draft = item("mine", c1), item("draft", never)
before = [land(one), land(c1)]
C.add("the first versions land", all(x == "done" for x in before), before)
C.add("while version 1 is in force all it holds is found", found(P) == {kept, new, left, gone, mine, draft}, len(found(P)))
after = [land(two), land(c2)]
C.add("the second versions land", all(x == "done" for x in after), after)
w.run(OP, "SELECT core_end(%s, 'person')", (gone,))
COND = J({"all": [{"path": "record.word", "op": "eq", "value": "zebra"}]})
WAYS = {"by kind": {}, "by words": {"words": "zebra"}, "by a condition": {"cond": COND}, "sorted": {"order": True}, "sorted, by words": {"order": True, "words": "zebra"}}
want = {kept, new, mine, draft}
for name, way in WAYS.items():
    got = found(P, **way)
    C.add("%s: the version in force, a setup that never landed and both Collections; not what version 1 alone holds" % name, got == want, sorted(got ^ want))
r = w.run(P, "SELECT id::text FROM core_find('Setup', NULL, NULL, NULL, NULL, NULL, false, NULL, false, 50, 1000) WHERE id IS NOT NULL")
C.add("the older version itself is found, as a record", {x[0] for x in r} == {one, two, never}, len(r))
C.add("inside version 1 it is found", found(P, inside=one) == {kept, left}, len(found(P, inside=one)))
C.add("by its id it is read as before", w.run(P, "SELECT core_may_see(%s)", (left,))[0][0] is True, left)
C.add("with the ended records nothing is left out", found(P, ended=True) == want | {left, gone}, len(found(P, ended=True)))
w.link(OP, P, left, SEE)
C.add("a right of the reader's own finds it again", found(P) == want | {left}, len(found(P)))
su.close(); app.close()
finish("find_old_setups", C, "a search passes by the versions of a setup that gave way to a newer one, and nothing else")
