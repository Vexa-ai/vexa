"""view_older_any_test.py · a View's read-time compares, older(...) and any(...) (words/view.py), compiled to $older and $any and
answered by the reference reader (doubles/page_reader.py) at a fixed now. The cases below are the contract of pkg/README.md ("A View's
read"): the Shell's own reader answers each of them the same. Neutral fixtures only: a Box with Parts linked to it.
Run from brain/: python3 installer/pkg/tests/view_older_any_test.py"""
import ast, os, sys
BRAIN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path[:0] = [os.path.join(BRAIN, "installer"), os.path.join(BRAIN, "core", "api")]
from pkg.words.view import projection
from doubles.page_reader import read, seconds
from pkg.read import Refused

failed = 0
def check(name, good, why=None):
    global failed
    print(("ok   " if good else "FAIL ") + name + ("" if good else " " + repr(why)))
    if not good: failed += 1

NAMES = {("link", "Holds"): "holds", ("link_code", "Holds"): 120, ("type", "Part"): "Part"}
def find(what, name):
    if (what, name) not in NAMES: raise Refused("no %s %s" % (what, name))
    return NAMES[(what, name)]
def shape(**fields):
    return projection({"read": {k: ast.parse(v, mode="eval").body for k, v in fields.items()}}, "Box.View", find)["shape"]
def refused(src):
    try: shape(x=src); return ""
    except Refused as e: return str(e)

NOW = seconds("2026-12-13T12:00:00Z")
H = 3600
BOX = {"id": "b1", "at": "2026-12-01T00:00:00Z",
       "body": {"kind": "Box", "name": "b", "checked": "2026-12-13T10:00:00Z", "every": 7200, "bad_every": "7200",
                "local": "2026-12-13T10:00:00", "shifted": "2026-12-13T12:30:00+02:00"},
       "facts": [{"id": "f1", "at": "2026-12-10T00:00:00Z", "body": {"kind": "seen"}},
                 {"id": "f2", "at": "2026-12-13T11:00:00Z", "body": {"kind": "seen"}},
                 {"id": "f3", "at": "2026-12-12T00:00:00Z", "body": {"kind": "seen"}},
                 {"id": "f4", "at": "2026-12-13T11:59:00Z", "body": {"kind": "other"}}],
       "ends": [{"kind": 120, "dir": "out", "id": "p1", "body": {"kind": "Part", "when": "2026-12-13T11:30:00Z", "every": 600}},
                {"kind": 120, "dir": "out", "id": "p2", "body": {"kind": "Part", "when": "2026-12-01T00:00:00Z", "every": 2592000}},
                {"kind": 120, "dir": "out", "id": "p3", "body": {"kind": "Part"}}]}

# ── compile: the JSON the Shell reads ───────────────────────────────────────────────────────────────────────────────────────
s = shape(a="older(it.checked, 3600)", b="older(it.checked, it.every, default=True)", c='older(facts(it, "seen").at, 86400)')
check("older(<path>, <seconds>): default False when not written", s["a"] == {"$older": "/p/0/body/checked", "than": 3600, "default": False}, s["a"])
check("older(<path>, <path to seconds>, default=True)", s["b"] == {"$older": "/p/0/body/checked", "than": "/p/0/body/every", "default": True}, s["b"])
check("older(facts(it, kind).at, ...): the newest such fact's field", s["c"] == {"$older": {"$first": {"$facts": "/p", "kinds": ["seen"]}, "of": "/at", "newest": "/at"},
      "than": 86400, "default": False}, s["c"])
s = shape(a='any(links(it, Holds, dir="out", kind=Part), older(at.body.when, at.body.every, default=True))',
          b='any(each(links(it, Holds, dir="out", kind=Part), t=at.body.when), older(at.t, 3600), default=True)',
          c='any(it.list, at.n == 3)')
check("any(links(...), <test>): the linked records as they are", s["a"] == {"$any": {"$each": {"$ends": "/p", "link": "holds", "code": 120, "dir": "out", "kind": "Part"}},
      "test": {"$older": "@/body/when", "than": "@/body/every", "default": True}, "default": False}, s["a"])
check("any(each(...), <test>): the picked rows", s["b"]["$any"]["pick"] == {"t": "@/body/when"} and s["b"]["test"]["$older"] == "@/t" and s["b"]["default"] is True, s["b"])
check("any(..., <a> == <b>)", s["c"] == {"$any": {"$each": "/p/0/body/list"}, "test": {"$eq": ["@/n", 3]}, "default": False}, s["c"])
check("older inside an each pick", shape(x='each(links(it, Holds, dir="out", kind=Part), late=older(at.body.when, 60))')["x"]["pick"]["late"]["$older"] == "@/body/when")

# ── refusals, by name ──────────────────────────────────────────────────────────────────────────────────────────────────────
for src, why in [("older(it.t)", "older(<time>, <seconds"), ("older(it.t, -1)", "0 or more"), ("older(it.t, True)", "number of seconds"),
                 ('older(it.t, "3600")', "number of seconds"), ("older(it.t, 1 + 2)", "a path to one"), ('older("2026", 1)', "the time is"),
                 ("older(it.t, 1, default=1)", "True or False"), ("older(it.t, 1, other=True)", "default=True or default=False only"),
                 ('older(facts(it, "seen"), 1)', "name the fact's field"), ("any(it.list)", "any(<list>, <test>"),
                 ("any(it.list, at.n)", "the test is older"), ("any(it.list, any(at.x, at.n == 1))", "the test is older"),
                 ("any(older(it.t, 1), at.n == 1)", "the list is"), ('any(it.list, at.n == 1, default="no")', "True or False"),
                 ("each(it.list, x=any(at.y, at.n == 1))", "picks no any")]:
    got = refused(src)
    check("refused: %s" % src, why in got, got)

# ── read: what each answers at NOW ─────────────────────────────────────────────────────────────────────────────────────────
def answer(**fields): return read(shape(**fields), BOX, NOW)
r = answer(a="older(it.checked, 3600)", b="older(it.checked, 7200)", c="older(it.checked, 7199)", d="older(it.checked, it.every)",
           e="older(it.nothing, 1)", f="older(it.nothing, 1, default=True)", g="older(it.checked, it.bad_every, default=True)",
           h="older(it.local, 1, default=True)", i="older(it.shifted, 1)", j="older(it.shifted, 0)")
check("2 h old, span 1 h: true", r["a"] is True, r)
check("exactly the span is not older (strictly more)", r["b"] is False and r["c"] is True, r)
check("span from a field", r["d"] is False, r)
check("time missing: the default", r["e"] is False and r["f"] is True, r)
check("span not a number (a string): the default", r["g"] is True, r)
check("a time with no zone is missing: the default", r["h"] is True, r)
check("a zone offset is honoured (12:30+02:00 is 10:30Z)", r["i"] is True, r)
check("a time in the future is not older; span 0 is strictly after", answer(x="older(it.at_none, 0)").get("x") is False
      and read({"x": {"$older": "/p/0/body/f", "than": 0, "default": True}}, dict(BOX, body={"f": "2026-12-13T12:00:01Z"}), NOW)["x"] is False)
r = answer(a='older(facts(it, "seen").at, 3600)', b='older(facts(it, "seen").at, 3599)', c='older(facts(it, "none").at, 1, default=True)')
check("the newest fact of the kind (11:00Z, not the first written): 1 h is not older", r["a"] is False and r["b"] is True, r)
check("no fact of the kind: the default", r["c"] is True, r)
r = answer(a='any(links(it, Holds, dir="out", kind=Part), older(at.body.when, at.body.every))',
           b='any(links(it, Holds, dir="out", kind=Part), older(at.body.when, at.body.every, default=True))',
           c='any(links(it, Holds, dir="in", kind=Part), older(at.body.when, 1))',
           d='any(links(it, Holds, dir="in", kind=Part), older(at.body.when, 1), default=True)',
           e='any(each(links(it, Holds, dir="out", kind=Part), t=at.body.when), older(at.t, 3600))',
           f='any(each(links(it, Holds, dir="out", kind=Part), t=at.body.when), older(at.t, 31536000))')
check("any: p1 30 min old / 10 min span holds", r["a"] is True, r)
check("any: an item's own default counts as its answer", r["b"] is True, r)
check("any over an empty list: the default", r["c"] is False and r["d"] is True, r)
check("any over picked rows", r["e"] is True and r["f"] is False, r)
r = answer(a='any(facts(it, "seen"), older(at.at, 86400))', b='any(facts(it, "seen"), older(at.at, 2592000))')
check("any over facts", r["a"] is True and r["b"] is False, r)
r = read(shape(a="any(it.list, at.n == 3)", b="any(it.list, at.n == it.want)", c="any(it.none, at.n == 3, default=True)"),
         dict(BOX, body={"list": [{"n": 1}, {"n": 3}], "want": 2}), NOW)
check("any with ==: a literal, a field of the record, a missing list", r == {"a": True, "b": False, "c": True}, r)
check("seconds(): ISO-8601 with a zone only", seconds("2026-12-13T12:00:00.5Z") == NOW + 0.5 and seconds("2026-12-13") is None
      and seconds(1765627200) is None and seconds("2026-13-01T00:00:00Z") is None)
print("view older/any: %s" % ("all passed" if not failed else "%d failed" % failed)); sys.exit(1 if failed else 0)
