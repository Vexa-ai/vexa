"""people_linked_test.py · People's Last met and Meetings are worked out from the Person's Attended links (Shell view.linked),
never read from the stored fields. Run from core/brain/: PYTHONPATH=.:core/api python3 pkg/tests/people_linked_test.py"""
import json, os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import PACKAGES   # the repo's packages/, wherever the test is run from
from pkg import disk
from pkg.compiler import compile_package

fails = []


def check(name, ok, got=None):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else "  got %r" % (got,)))
    if not ok: fails.append(name)


out = compile_package(disk.from_disk(PACKAGES), "people")
text = json.dumps(out, default=lambda o: o.decode("utf-8", "replace") if isinstance(o, bytes) else str(o))


def views(x):   # every list_view the compiled package holds, wherever it sits
    if isinstance(x, dict):
        if isinstance(x.get("list_view"), dict): yield x
        for v in x.values(): yield from views(v)
    elif isinstance(x, list):
        for v in x: yield from views(v)
    elif isinstance(x, (str, bytes)):
        s = x.decode("utf-8", "replace") if isinstance(x, bytes) else x
        if '"list_view"' in s and s.lstrip().startswith("{"):
            try: yield from views(json.loads(s))
            except ValueError: pass


person = [v for v in views(out) if (v.get("list_view") or {}).get("linked") and "last_met" in v["list_view"]["linked"]]
lv = person[0]["list_view"] if person else {}
spec = (lv.get("linked") or {}).get("last_met") or {}
check("People's list works Last met out from links (view.linked), compiled", bool(person), text[:200])
check("from the Person's Attended links (105, out) to Meetings", spec.get("link") == 105 and spec.get("dir") == "out" and spec.get("kind") == "Meeting", spec)
check("the newest started_at of a completed call, never a planned one", spec.get("newest") == "started_at" and spec.get("where") == {"status": ["completed"]}, spec)
check("and how many into Meetings", spec.get("count") == "meetings", spec)
check("the list still opens newest met first (the page sorts by the worked-out value)", "-last_met" in text)
pkg_py = open(os.path.join(PACKAGES, "2_people", "package.py")).read()
_pin = re.search(r'"Shell": "\^(\d+)\.(\d+)\.(\d+)"', pkg_py)
check("People uses the Shell that draws view.linked (1.70.0 or later)", bool(_pin) and tuple(int(x) for x in _pin.groups()) >= (1, 70, 0))

print("\npeople linked: %s" % ("all hold" if not fails else "%d FAIL" % len(fails)))
sys.exit(1 if fails else 0)
