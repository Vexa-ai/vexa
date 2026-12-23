"""python3 pkg/tests/brief_private_test.py · Calls 0.14.7 (A6a part 2): a planned call's brief is its own Brief record, the
person's only. write_brief makes a Brief About the Meeting, filed in the person's call records and nowhere else, and writes no
brief field on the Meeting (a Meeting is filed where it is shared); edit_brief changes the Brief, and only the goal on the Meeting.
The Meeting's page reads the brief from the Brief, never from the Meeting's own body."""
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

out = compile_package(from_disk(packages_root()), "calls")
tools = {}
for k, v in out.items():
    if k.startswith("tools/") and k.endswith(".json") and not k.endswith(".seed.json"):
        t = json.loads(v); tools[t["name"]] = t
BRIEF = ("agenda", "watch_out", "questions")

w = tools.get("write_brief")
check("write_brief is compiled", w is not None)
WITH = ("company", "job", "industry", "headcount", "funding", "leadership", "people")   # required
KIND = set(json.loads(out["kinds/Brief.json"])["fields"]) | {"kind"}   # strict: the core refuses any other
for t, at in (("write_brief", "body"), ("edit_brief", "set")):
    wrote = set((tools.get(t) or {"calls": [{at: {}}]})["calls"][0][at])
    check("every field %s writes on the Brief is declared there" % t, wrote and wrote <= KIND, sorted(wrote - KIND))
for t in ("write_brief", "edit_brief"):
    need = json.dumps(next((v["required"] for v in (tools.get(t) or {}).values() if isinstance(v, dict) and "required" in v), []))
    check("%s asks who the call is with" % t, all('"%s"' % x in need for x in WITH), need[:300])
if w:
    c = w["calls"]; ops = [x.get("op") for x in c]
    creates = [x for x in c if x.get("op") == "node"]
    check("write_brief makes one Brief", len(creates) == 1 and '"Brief"' in json.dumps(creates), json.dumps(c)[:500])
    links = [x for x in c if x.get("op") == "link"]
    check("it links the Brief About the Meeting and files it in the call records, two links only",
          len(links) == 2 and "calls/call-records" in json.dumps(links), json.dumps(links))
    edits = [x for x in c if x.get("op") == "edit"]
    check("on the Meeting it sets prep only, no brief field", len(edits) == 1 and not any(f in json.dumps(edits) for f in BRIEF), json.dumps(edits))

e = tools.get("edit_brief")
check("edit_brief is compiled", e is not None)
if e:
    edits = [x for x in e["calls"] if x.get("op") == "edit"]
    check("edit_brief takes the Brief", "brief" in (e.get("input_schema") or {}).get("required", []), e.get("input_schema"))
    on_meeting = [x for x in edits if '"meeting"' in json.dumps(x.get("node") or x.get("id") or x)]
    check("its edit of the Meeting holds no brief field", all(not any(f in json.dumps(x) for f in BRIEF) for x in on_meeting), json.dumps(edits))
    check("its edit of the Brief holds all three", any(all(f in json.dumps(x) for f in BRIEF) for x in edits), json.dumps(edits))

page = json.dumps(json.loads(out["types/Meeting.json"])["composition"])
check("the Meeting page reads the brief from the Brief", '"Brief"' in page)
check("the Meeting page never reads agenda, watch_out or questions from the Meeting's own body",
      not any('"read": "it", "of": "/%s"' % f in page for f in BRIEF), [f for f in BRIEF if '"read": "it", "of": "/%s"' % f in page])

print("brief private: %s" % ("all hold" if not failures else "%d FAILED" % failures))
sys.exit(1 if failures else 0)
