"""python3 installer/pkg/tests/made_here_test.py · an edit on a record the same tool made takes a known revision, never an input"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import OPEN, PACKAGES                             # noqa: E402,F401
from pkg.tools import made_here                              # noqa: E402
from pkg.load import Refused                                 # noqa: E402

failures = 0
def check(name, ok, why=""):
    global failures
    failures += not ok
    print(("ok  " if ok else "FAIL"), name, "" if ok else why)

calls = [{"op": "node", "as": "b", "body": {"kind": "Box", "stage": "proposed"}},
         {"op": "edit", "id": "b", "rev": {"$in": "rev"}, "set": {"stage": "building"}},
         {"op": "edit", "id": "b", "rev": {"$in": "rev"}, "set": {"stage": "live"}},
         {"op": "edit", "id": {"$in": "other"}, "rev": {"$in": "rev"}, "set": {"x": 1}}]
made_here(calls)
check("made at rev 1: its edits are at 1, then 2", [c["rev"] for c in calls[1:3]] == [1, 2], calls)
check("an edit by argument keeps its rev input", calls[3]["rev"] == {"$in": "rev"}, calls[3])
try: made_here([{"op": "edit", "id": "b", "rev": {"$in": "rev"}, "set": {}}]); ok = False
except Refused: ok = True
check("an edit on a name no earlier create made is refused", ok)
for keyed in ({"key": "k"}, {"own_key": "k"}, {"existing": "unend"}):
    try: made_here([dict({"op": "node", "as": "b", "body": {}}, **keyed), {"op": "edit", "id": "b", "rev": {"$in": "rev"}, "set": {}}]); ok = False
    except Refused: ok = True
    check("an edit on a keyed create (%s) is refused: the record may be there already, past rev 1" % list(keyed)[0], ok)
print("all passed" if not failures else "%d failed" % failures)
sys.exit(failures > 0)
