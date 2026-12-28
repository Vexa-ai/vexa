"""python3 installer/pkg/tests/view_refusals_test.py · a page the installer cannot compile is refused with words that name it, never
a traceback, and never compiled into something it did not say."""
import ast, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import FULL as PACKAGES, SAMPLES
from pkg.read import from_disk
from pkg.release import compile_package
from pkg.read import Refused
import importlib
V = importlib.import_module("pkg.words.view")   # the module, not the sdk's view name

comps = json.loads(compile_package(from_disk(PACKAGES, SAMPLES), "shell")["contracts/composition.v1/components.json"])["components"]
expr = lambda src: V._page_expr(ast.parse(src, mode="eval").body, "t", comps, {})
failed = 0


def ok(name, cond, got=None):
    global failed
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else " " + repr(got)))
    failed += 0 if cond else 1


def refused(run, why):
    try:
        run()
        return False
    except Refused as x:
        return why in str(x)
    except Exception:
        return False


ok("kids given one component, not a list, is refused", refused(lambda: expr('ui.section(title="x", kids=ui.text(value="y"))'), "is a list"))
ok("kids given a list compiles", expr('ui.section(title="x", kids=[ui.text(value="y")])')["kids"][0]["c"] == "text")
conn = lambda src: V.connection_read(ast.parse(src, mode="eval").body, "t")
ok("a connection read of it.<a field> is refused", refused(lambda: conn('connection("vexa", "get", node=it.vexa_id)'), "it.id only"))
ok("in args too", refused(lambda: conn('connection("vexa", "get", args={"meeting": it.vexa_id})'), "it.id only"))
ok("a connection read of it.id is bound to the record", conn('connection("vexa", "get", node=it.id)')["args"]["node"] == {"subject": True})
print("view_refusals " + ("FAILED %d" % failed if failed else "all passed"))
sys.exit(1 if failed else 0)
