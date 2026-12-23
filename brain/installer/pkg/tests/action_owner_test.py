"""One owner = one Person on Actions: an ActionPoint keeps the id of the Person who owes it (owner), set by assign_action beside the
Owes link; the Actions board groups its owner tabs and labels its cards by that Person (the Shell's board key owner, a field holding a
record id), and the name heard in the call (owner_name) is drawn only while no Person owes it. Needs the Shell's board owner key."""
import json, os, sys
BRAIN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path[:0] = [os.path.join(BRAIN, "installer"), os.path.join(BRAIN, "core", "api")]
from pkg.corepath import packages_root  # noqa: E402
from pkg import disk
from pkg.compiler import compile_package

parts = compile_package(disk.from_disk(packages_root()), "calls")
body = lambda path: json.loads(parts[path])
failed = 0


def check(what, ok, why=""):
    global failed
    failed += not ok
    print("ok  " if ok else "FAIL", what, "" if ok else why)


f = body("kinds/ActionPoint.json")["fields"]
check("ActionPoint keeps its owner's Person id, beside the name heard", "owner" in f and "owner_name" in f and not f["owner"].get("required"))
t = body("tools/assign_action.json"); calls = t["calls"]
check("assign_action links Owes (150) from the action to the person, then sets owner to that same person, in one call",
      calls[0] == {"op": "link", "src": {"$in": "action"}, "dst": {"$in": "person"}, "kind": 150}
      and calls[1]["op"] == "edit" and calls[1]["id"] == {"$in": "action"} and json.dumps(calls[1]).count('"owner": {"$in": "person"}') == 1
      and "rev" in t["input_schema"]["required"], calls)
r = body("tools/reassign_action.json"); rc = r["calls"]
check("reassign_action moves the Owes link (unlinks the one it owed, links the new) and the owner with it, so it never owes two",
      rc[0] == {"op": "unlink", "src": {"$in": "action"}, "dst": {"$in": "was"}, "kind": 150}
      and rc[1] == {"op": "link", "src": {"$in": "action"}, "dst": {"$in": "person"}, "kind": 150}
      and rc[2]["op"] == "edit" and json.dumps(rc[2]).count('"owner": {"$in": "person"}') == 1
      and set(r["input_schema"]["required"]) >= {"action", "was", "person"}, rc)
bd = body("types/ActionPoint.json")["list_view"]["board"]
check("the Actions board groups and labels by the owing Person (owner), the heard name only as its fallback (sub)",
      bd.get("owner") == "owner" and bd.get("sub") == "owner_name", bd)
check("no record id is written in the package", "ec01a758" not in json.dumps(parts, default=str))
sys.exit(failed > 0)
