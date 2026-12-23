"""A call is named from what it was about, never from the people in it: a booking's words for it ("web between Ana Silva and Ben Ode")
count as no title, so name_call names it; the recap and live practices say so; the recap replaces such a title always, so recap_again renames an old call (no lister)."""
import json, os, sys
BRAIN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path[:0] = [os.path.join(BRAIN, "installer"), os.path.join(BRAIN, "core", "api")]
from pkg.corepath import packages_root  # noqa: E402
from pkg import disk
from pkg.compiler import compile_package

parts = compile_package(disk.from_disk(packages_root()), "calls")
failed = 0


def check(what, ok, why=""):
    global failed
    failed += not ok
    print("ok  " if ok else "FAIL", what, "" if ok else why)


d = json.loads(parts["tools/name_call.json"])["description"]
check("name_call: a booking's words count as no title, and never the people in it", "booking" in d and "never the people" in d.lower())
for f in ("recap-this-call.md", "follow-a-live-call.md"):
    t = open(os.path.join(packages_root(), "3_calls", "practices", f)).read()
    check(f + ": names a booking-titled call from what it was about", "booking's words" in t and "never from the people" in t)
t = open(os.path.join(packages_root(), "3_calls", "practices", "recap-this-call.md")).read()
check("recap-this-call.md: a booking-words title is always replaced, an old call's too (recap_again)", "always" in t and "recap_again" in t and "30 min meeting with Ana" in t)
check("no lister: bin/list-booking-named-calls is gone, the recap renames", not os.path.exists(os.path.join(BRAIN, "bin", "list-booking-named-calls")))
sys.exit(failed > 0)
