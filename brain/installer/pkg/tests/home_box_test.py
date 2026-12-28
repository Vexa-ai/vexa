"""home_box_test.py · HomeBox (words/extension.py): a box a package adds to the Shell's home page, as data. Sales' OpenDeals
compiles to one Contribution record (slot home, on page:home) filed in its Setup; its shape is the view catalog's homebox part,
its fields and its order its kind's, its where one the core takes; at most two a package, and at install at most six on the home,
each key once. Run from brain/: python3 installer/pkg/tests/home_box_test.py"""
import json, os, sys
BRAIN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path[:0] = [os.path.join(BRAIN, "installer"), os.path.join(BRAIN, "core", "api"), os.path.dirname(os.path.abspath(__file__))]
from where import PACKAGES  # noqa: E402
from pkg.read import from_disk  # noqa: E402
from pkg.release import compile_package  # noqa: E402
from pkg.read import Refused  # noqa: E402
from pkg.install.beside import check_beside  # noqa: E402
from pkg.words import HOME_MAX, contributions_of  # noqa: E402

failed = 0


def check(what, ok, why=""):
    global failed
    failed += not ok
    print("ok  " if ok else "FAIL", what, "" if ok else why)


files_of = from_disk(PACKAGES)
VIEWS = "views/deals.py"
BOX = '''    rank = 60
'''


def with_views(change):
    """Sales with its views file changed by change(text)"""
    own = dict(files_of("sales"))
    key = [k for k in own if k.endswith(VIEWS)][0]
    text = own[key].decode("utf-8") if isinstance(own[key], bytes) else own[key]
    new = change(text)
    assert new != text, "the anchor moved: update the test"
    own[key] = new.encode("utf-8") if isinstance(own[key], bytes) else new
    return lambda n: own if n == "sales" else files_of(n)


def refused(what, change, says):
    try:
        compile_package(with_views(change), "sales")
    except Refused as e:
        check(what, says in str(e), str(e))
        return
    check(what, False, "compiled")


parts = compile_package(files_of, "sales")
mine = contributions_of({k: v.decode() if isinstance(v, bytes) else v for k, v in parts.items()})
home = {k: b for k, b in mine.items() if b["slot"] == "home"}
check("OpenDeals is one Contribution at its key", list(home) == ["contribution:sales/open-deals"], list(mine))
body = home.get("contribution:sales/open-deals", {})
check("slot home, on page:home, stamped with package, layer and release",
      body.get("slot") == "home" and body.get("on") == "page:home" and body.get("package") == "Sales" and body.get("release", "").startswith("Sales@")
      and isinstance(body.get("layer"), int), body)
part = body.get("part", {})
check("its part is the declaration as data, its key the package's folder and the class name in small letters",
      part.get("key") == "sales_opendeals" and part.get("kind") == "Deal" and part.get("title") == "Open deals"
      and part.get("number") == {"sum": "monthly_value", "label": "USD per month"} and part.get("split") == "stage"
      and part.get("rows", {}).get("order") == "-monthly_value" and part.get("view", {}).get("label") == "Pipeline review", part)
check("it names no address, script or link", not any(x in json.dumps(part) for x in ("http", "javascript:", "<", "href")), part)
seed = json.loads(parts["contributions/open-deals.json.seed.json"])
check("filed in Sales' Setup", any(str(x).startswith("@seed:setup:sales/") for x in seed.get("in", [])), seed)

refused("a field its kind has not", lambda t: t.replace('split = "stage"', 'split = "colour"'), "no field of Deal")
refused("a sum of a field that is not a number", lambda t: t.replace('"sum": "monthly_value"', '"sum": "currency"'), "no number field")
refused("an order that is none of the kind's list orders", lambda t: t.replace('"order": "-monthly_value"', '"order": "-colour"'), "list orders")
refused("a where the core refuses", lambda t: t.replace('"op": "ne", "value": "won"', '"op": "nearly", "value": "won"'), "where")
refused("more rows than five (the catalog)", lambda t: t.replace('"lim": 3,', '"lim": 9,'), "OpenDeals")
refused("a key the catalog does not know", lambda t: t.replace(BOX, BOX + '    icon = "https://example.test/x.svg"\n'), "HomeBox holds")
refused("a third box of one package", lambda t: t + "\n\nclass Two(HomeBox):\n    title = \"Two\"\n    kind = Deal\n\n\nclass Three(HomeBox):\n    title = \"Three\"\n    kind = Deal\n",
        "at most 2")
refused("a split over a number field: a stage press could not find by it", lambda t: t.replace('split = "stage"', 'split = "monthly_value"'),
        "no text field")


def key_of(change):
    got = contributions_of({k: v.decode() if isinstance(v, bytes) else v for k, v in compile_package(with_views(change), "sales").items()})
    return sorted(b["part"]["key"] for b in got.values() if b["slot"] == "home")


check("a box named as one of the Shell's own (Tasks) keeps a key of its package, never the Shell's",
      key_of(lambda t: t.replace("class OpenDeals(HomeBox):", "class Tasks(HomeBox):")) == ["sales_tasks"])

from pkg.words.contract import misfit  # noqa: E402
from pkg.words import catalog  # noqa: E402
cat = catalog.read(dict(files_of("shell")).get(catalog.FILE) or [v for k, v in files_of("shell").items() if k.endswith(catalog.FILE)][0])
fit = {"key": "sales_x", "kind": "Deal", "title": "X"}
check("the catalog takes an order the Shell sends (letters and _)", not misfit(cat, "homebox", dict(fit, rows={"order": "-monthly_value"}), ""))
check("the catalog refuses an order the Shell would drop (a digit)", bool(misfit(cat, "homebox", dict(fit, rows={"order": "q2_value"}), "")))
check("the catalog refuses an order longer than the Shell sends (41)", bool(misfit(cat, "homebox", dict(fit, rows={"order": "a" * 41}), "")))

refused("no kind", lambda t: t.replace("    kind = Deal\n    where", "    where"), "needs kind and title")

# at install: what other packages already put on the home
manifest = {"package": "Sales"}
text_parts = {k: v.decode() if isinstance(v, bytes) else v for k, v in parts.items()}


def beside(others):
    try:
        check_beside(manifest, text_parts, lambda: {("home", "page:home"): others}, lambda on: [])
        return None
    except Refused as e:
        return str(e)


check("beside five others' boxes it installs", beside([("b%d" % i, "Other") for i in range(HOME_MAX - 1)]) is None)
why = beside([("b%d" % i, "Other") for i in range(HOME_MAX)])
check("beside six it is refused: at most six on the home", why is not None and "at most %d" % HOME_MAX in why, why)
why = beside([("sales_opendeals", "Other")])
check("a key another package holds is refused", why is not None and "sales_opendeals" in why, why)

print("%d failed" % failed)
sys.exit(1 if failed else 0)
