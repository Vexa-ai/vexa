"""python3 pkg/tests/private_actions_test.py · Calls 0.14.5 (A6a): an action point stays the person's own. add_action_point
compiled: it links the new ActionPoint About its Meeting and files it in the person's call records, and nowhere else, whatever
`filed` the caller passes (the Collection or space the Meeting is shared in); `filed` is optional so older callers still work."""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from pkg.corepath import packages_root  # noqa: E402
BRAIN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from pkg.compiler import compile_package
from pkg.disk import from_disk

failures = 0
def check(name, ok, why=""):
    global failures
    failures += not ok
    print(("ok  " if ok else "FAIL"), name, "" if ok else why)

def tools():
    out, found = compile_package(from_disk(packages_root()), "calls"), {}
    def walk(o):
        if isinstance(o, dict):
            if "calls" in o and "name" in o: found[o["name"]] = o
            for v in o.values(): walk(v)
        elif isinstance(o, (list, tuple)):
            for v in o: walk(v)
        elif isinstance(o, (str, bytes)) and o[:1] in ("{", b"{"):
            try: walk(json.loads(o))
            except ValueError: pass
    walk(out)
    return found

t = tools().get("add_action_point")
check("add_action_point is compiled", t is not None)
if t:
    calls = t["calls"]
    text = json.dumps(calls)
    links = [c for c in calls if c.get("op") == "link"]
    check("it makes two links", len(links) == 2, json.dumps(links))
    check("no link goes to the caller's `filed`", '"filed"' not in text, text[:600])
    check("one link is filed in the person's call records", "calls/call-records" in text, text[:600])
    check("one link is About the Meeting", '"meeting"' in json.dumps(links), json.dumps(links))
    sch = t.get("input_schema") or {}
    check("the tool has an input schema that names filed", "filed" in (sch.get("properties") or {}), json.dumps(sch)[:300])
    check("filed is not required", "filed" not in (sch.get("required") or []), str(sch.get("required")))

print("private actions: %s" % ("all hold" if not failures else "%d FAILED" % failures))
sys.exit(1 if failures else 0)
