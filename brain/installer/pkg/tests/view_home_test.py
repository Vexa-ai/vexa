"""view_home_test.py · an Entry's view.home (core, 16 Dec 2026): the page drawn as a home of blocks (head, ask, cards, recent, rows)
whose kinds, where clauses and texts are all the package's. The loader checks each block whole; the compiler carries the list as
written into the Type's list_view and the sidebar entry, where the Shell reads it. Run from brain/: python3 installer/pkg/tests/view_home_test.py"""
import json, os, sys
BRAIN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path[:0] = [os.path.join(BRAIN, "installer"), os.path.join(BRAIN, "core", "api"), os.path.dirname(os.path.abspath(__file__))]
from where import FULL  # noqa: E402
from pkg.read import from_disk
from pkg.release import compile_package
from pkg.read import Refused

failed = 0


def check(what, ok, why=""):
    global failed
    failed += not ok
    print("ok  " if ok else "FAIL", what, "" if ok else why)


files_of = from_disk(FULL)


def patched(pkg, anchor, home):
    """the package with its Entry's view.home (the one after anchor) replaced by home: the shipped one, if any, never stays beside it"""
    own = files_of(pkg)
    key = [k for k in own if k.endswith("package.py") and "/" not in k.strip("/")][0]
    text = own[key].decode("utf-8") if isinstance(own[key], bytes) else own[key]
    assert text.count(anchor) == 1, "%s: the anchor moved: update it" % pkg
    at = text.index(anchor) + len(anchor)
    i = text.find('"home": [', at)
    if i < 0 or i > text.find("\n    view = {", at) > 0:
        t = text[:at] + ' "home": ' + repr(home) + "," + text[at:]
    else:
        i += len('"home": ')
        d, j = 0, i
        while True:
            d += {"[": 1, "]": -1}.get(text[j], 0); j += 1
            if d == 0: break
        t = text[:i] + repr(home) + text[j:]
    mine = dict(own)
    mine[key] = t.encode("utf-8") if isinstance(own[key], bytes) else t
    return lambda n: mine if n == pkg else files_of(n)


WIKI_ANCHOR = '"headers": {"name": "Article", "links": "Linked from", "at": "Edited"},'
SPACES_ANCHOR = 'view = {"sub": ["about"], "headers": {"name": "Space",'

WIKI_HOME = [
    {"type": "head", "title": "Wiki", "ref": "What your agent knows",
     "counts": [{"label": "Articles", "kind": "Article"}, {"label": "Categories", "kind": "Category"}]},
    {"type": "ask", "kind": "Article", "placeholder": "Search the wiki"},
    {"type": "cards", "kind": "Article", "title": "Start here", "lim": 6,
     "where": {"all": [{"path": "record.lead", "op": "exists"}]}},
    {"type": "recent", "kind": "Article", "lim": 10, "title": "Recently edited"},
]
SPACES_HOME = [
    {"type": "head", "title": "Spaces", "ref": "Everything is private until it is in a shared space.",
     "counts": [{"label": "Spaces", "kind": "Space"}, {"label": "People", "kind": "Person"}]},
    {"type": "ask", "kind": "Space", "label": "Find a space"},
    {"type": "cards", "kind": "Space", "title": "Your spaces", "lim": 20, "line": "about", "links": ["people", "companies"],
     "foot": {"field": "last_call", "label": "Last call"}},
    {"type": "recent", "kind": "Meeting", "lim": 5, "title": "Latest calls", "sub": "started_at"},
    {"type": "cards", "kind": "ActionPoint", "title": "Open actions", "lim": 8,
     "where": {"any": [{"path": "record.state", "op": "eq", "value": "open"}, {"path": "record.state", "op": "missing"}]}},
]


def compiled(pkg, anchor, home, type_file):
    out = compile_package(patched(pkg, anchor, home), pkg)
    lv = json.loads(out[type_file])["list_view"]
    sb = [e for s in json.loads(out["release.json"])["sidebar"] for e in s["entries"] if e.get("view", {}).get("home")]
    return lv.get("home"), sb


def refused(pkg, anchor, home, words):
    try:
        compile_package(patched(pkg, anchor, home), pkg)
    except Refused as e:
        return all(w in str(e) for w in words), str(e)
    return False, "loaded"


# valid declarations load, and home is carried as written into list_view and the sidebar entry
for pkg, anchor, home, tf in (("wiki", WIKI_ANCHOR, WIKI_HOME, "types/Article.json"), ("spaces", SPACES_ANCHOR, SPACES_HOME, "types/Space.json")):
    try:
        lv, sb = compiled(pkg, anchor, home, tf)
        check("%s: home loads and list_view carries it unchanged" % pkg, lv == home, repr(lv))
        check("%s: the sidebar entry carries it unchanged" % pkg, len(sb) == 1 and sb[0]["view"]["home"] == home, repr(sb))
    except Exception as e:
        check("%s: home loads" % pkg, False, repr(e))

# each kind of bad block is refused, with words that say what
W = lambda **b: [dict({"type": "recent", "kind": "Article", "lim": 5}, **b)]
BAD = [
    ("not a list", {"type": "head", "title": "x"}, ["view"]),
    ("empty list", [], ["view"]),
    ("13 blocks", [{"type": "ask", "kind": "Article"}] * 13, ["view"]),
    ("block not an object", ["head"], ["block 1", "object"]),
    ("unknown type", [{"type": "chart", "kind": "Article"}], ["/view/home/0/type", "is one of"]),
    ("head without title", [{"type": "head"}], ["/view/home/0", "needs title"]),
    ("ask without kind", [{"type": "ask"}], ["/view/home/0", "needs kind"]),
    ("recent without lim", [{"type": "recent", "kind": "Article"}], ["/view/home/0", "needs lim"]),
    ("unknown field", W(order="name"), ["/view/home/0/order", "not a key it may hold"]),
    ("where on recent", W(where={"all": [{"path": "record.name", "op": "exists"}]}), ["/view/home/0/where", "key it may not be"]),
    ("kind not declared", [{"type": "ask", "kind": "Invoice"}], ["'Invoice'", "declares or imports"]),
    ("kind of another package, not imported", [{"type": "rows", "kind": "Meeting"}], ["'Meeting'", "declares or imports"]),
    ("lim zero", W(lim=0), ["lim", "1 to 50"]),
    ("lim too big", W(lim=51), ["lim", "1 to 50"]),
    ("lim a bool", W(lim=True), ["lim"]),
    ("lim a text", W(lim="5"), ["lim"]),
    ("title empty", W(title=" "), ["/view/home/0/title"]),
    ("where not predicate", [{"type": "rows", "kind": "Article", "where": {"name": "x"}}], ["(rows)", "where", "core refuses"]),
    ("where outside record", [{"type": "cards", "kind": "Article", "where": {"all": [{"path": "by", "op": "eq", "value": "x"}]}}], ["where", "core refuses", "path is not of its form"]),
    ("where bad op", [{"type": "cards", "kind": "Article", "where": {"all": [{"path": "record.name", "op": "like", "value": "x"}]}}], ["where", "core refuses"]),
    ("where too many", [{"type": "cards", "kind": "Article", "where": {"any": [{"path": "record.name", "op": "eq", "value": str(i)} for i in range(17)]}}], ["16"]),
    ("counts empty", [{"type": "head", "title": "x", "counts": []}], ["counts"]),
    ("count missing label", [{"type": "head", "title": "x", "counts": [{"kind": "Article"}]}], ["/view/home/0/counts/0", "needs label"]),
    ("count bad kind", [{"type": "head", "title": "x", "counts": [{"label": "X", "kind": "Nope"}]}], ["count 1", "'Nope'"]),
    ("line not a field name", W(line="About it"), ["/view/home/0/line"]),
    ("foot with an unknown key", W(foot={"field": "at", "words": "x"}), ["/view/home/0/foot"]),
    ("foot label empty", W(foot={"field": "at", "label": ""}), ["/view/home/0/foot"]),
    ("links empty", W(links=[]), ["/view/home/0/links", "at least 1"]),
    ("links five", W(links=["a", "b", "c", "d", "e"]), ["/view/home/0/links", "at most 4"]),
    ("links not names", W(links=["People!"]), ["links"]),
    ("shows on head", [{"type": "head", "title": "x", "line": "about"}], ["/view/home/0/line", "key it may not be"]),
    ("count bad where", [{"type": "head", "title": "x", "counts": [{"label": "X", "kind": "Article", "where": {"all": []}}]}], ["count 1", "where"]),
]
for what, home, words in BAD:
    ok, why = refused("wiki", WIKI_ANCHOR, home, words)
    check("refused: %s" % what, ok, why)

# an imported Type counts as the package's own (Spaces imports Meeting and ActionPoint from Calls, Person from People)
ok, why = refused("spaces", SPACES_ANCHOR, [{"type": "rows", "kind": "Article"}], ["'Article'"])
check("spaces: a kind it neither declares nor imports is refused", ok, why)

print("%d failed" % failed if failed else "all ok")
sys.exit(1 if failed else 0)
