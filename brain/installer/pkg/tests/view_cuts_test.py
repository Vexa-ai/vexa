"""view_cuts_test.py · an Entry's view.cuts (Shell 1.78, a list's own tab): a tab beside the stage tabs that lists the records with
one field set, whatever their stage. {name: {label, exists: field}}, at most 4; the field must be the Type's own; a name is never
"all". Run from brain/: python3 installer/pkg/tests/view_cuts_test.py"""
import json, os, sys
BRAIN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path[:0] = [os.path.join(BRAIN, "installer"), os.path.join(BRAIN, "core", "api"), os.path.dirname(os.path.abspath(__file__))]
from where import FULL  # noqa: E402
from pkg.read import from_disk
from pkg.release import compile_package

failed = 0


def check(what, ok, why=""):
    global failed
    failed += not ok
    print("ok  " if ok else "FAIL", what, "" if ok else why)


files_of = from_disk(FULL)
own = files_of("mail"); key = [k for k in own if k.endswith("package.py") and "/" not in k.strip("/")][0]
text = own[key].decode("utf-8") if isinstance(own[key], bytes) else own[key]
anchor = '"blanks": {"reply": "needs_you"},'
assert text.count(anchor) == 1, "the Inbound entry's view moved: update the anchor"


def with_cuts(cuts):
    mine = dict(own); t = text.replace(anchor, anchor + ' "cuts": ' + repr(cuts) + ',')
    mine[key] = t.encode("utf-8") if isinstance(own[key], bytes) else t
    try:
        return json.loads(compile_package(lambda n: mine if n == "mail" else files_of(n), "mail")["types/Inbound.json"])["list_view"].get("cuts"), None
    except Exception as e:
        return None, str(e)


good = {"waiting_long": {"label": "Worth most", "exists": "worth"}}
got, err = with_cuts(good)
check("a cut on a field of the Type compiles and reaches the Type's view", got == good and err is None, (got, err))
for why, bad in [("a field the Type does not have", {"x": {"label": "X", "exists": "nope"}}),
                 ("the name all (the Shell's every-stage tab)", {"all": {"label": "X", "exists": "worth"}}),
                 ("a label missing", {"x": {"exists": "worth"}}),
                 ("a key beyond label and exists", {"x": {"label": "X", "exists": "worth", "where": 1}}),
                 ("more than four", {k: {"label": k, "exists": "worth"} for k in "abcde"}),
                 ("none at all", {})]:
    got, err = with_cuts(bad)
    check("refused: " + why, got is None and bool(err), (got, err))

print("view cuts: %d failed" % failed if failed else "view cuts: all ok")
sys.exit(1 if failed else 0)
