"""python3 installer/pkg/tests/phone_view_test.py · a page's phone key as words/view.py takes it from ui.x(phone=...).

out, fold and only compile beside c, p and kids; anything else is refused; fold only on a titled section (its title is what a
phone presses open); out never on a node holding a press (a phone would have no way to do it)."""
import ast, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import FULL as PACKAGES, SAMPLES
from pkg.read import from_disk
from pkg.release import compile_package
import importlib
V = importlib.import_module("pkg.words.view")   # the module, not the sdk's view name

comps = json.loads(compile_package(from_disk(PACKAGES, SAMPLES), "shell")["contracts/composition.v1/components.json"])["components"]
expr = lambda src: V._page_expr(ast.parse(src, mode="eval").body, "t", comps, {})
failed = 0


def ok(name, cond, got=None):
    global failed
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else " " + repr(got)))
    failed += 0 if cond else 1


def refused(src, why):
    try:
        expr(src)
        return False
    except Exception as x:
        return why in str(x)


n = expr('ui.section(title="Done when", id="done", phone="fold", kids=[ui.text(value="x")])')
ok("fold on a titled section: the key sits beside c, p and kids", n.get("phone") == "fold" and "phone" not in n.get("p", {}), n)
ok("only and out on any component that holds no press", expr('ui.figures(phone="only", kids=[ui.figure(label="n", take="count")])')["phone"] == "only"
   and expr('ui.text(value="x", phone="out")')["phone"] == "out")
ok("any other value is refused", refused('ui.text(value="x", phone="hide")', "out, fold or only"))
ok("fold is refused off a section", refused('ui.text(value="x", phone="fold")', "only a titled section folds"))
ok("fold is refused on a bare section (no title to press)", refused('ui.section(title="x", look="bare", phone="fold")', "only a titled section folds"))
ok("out is refused over a press", refused('ui.section(title="x", phone="out", kids=[ui.press(label="Go", connection="vexa")])', "holds a press"))
print("phone_view " + ("FAILED %d" % failed if failed else "all passed"))
sys.exit(1 if failed else 0)
