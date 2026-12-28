"""view_sort_ne_hop_test.py · a View's each(...) arranged (words/view.py): order_by/desc/lim (sort, newest first, the first n), where
!= ($ne) and `and` ($all), and a second hop (each(links(at, ...), ...) inside an each over links(it, ...)), compiled to the JSON the
Shell reads and answered by the reference reader (doubles/page_reader.py). The Shell's reader (host.js) answers the same cases:
packages/1_shell/tests/view_sort_ne_hop_test.js. Neutral fixtures only: a Box with Parts, each Part held by other Boxes.
Run from brain/: python3 installer/pkg/tests/view_sort_ne_hop_test.py"""
import ast, os, sys
BRAIN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path[:0] = [os.path.join(BRAIN, "installer"), os.path.join(BRAIN, "core", "api")]
from pkg.words.view import projection
from doubles.page_reader import read
from pkg.read import Refused

failed = 0
def check(name, good, why=None):
    global failed
    print(("ok   " if good else "FAIL ") + name + ("" if good else " " + repr(why)))
    if not good: failed += 1

NAMES = {("link", "Holds"): "holds", ("link_code", "Holds"): 120, ("type", "Part"): "Part", ("type", "Box"): "Box"}
def find(what, name):
    if (what, name) not in NAMES: raise Refused("no %s %s" % (what, name))
    return NAMES[(what, name)]
def compiled(**fields):
    return projection({"read": {k: ast.parse(v, mode="eval").body for k, v in fields.items()}}, "Box.View", find)
def shape(**fields): return compiled(**fields)["shape"]
def refused(src):
    try: shape(x=src); return ""
    except Refused as e: return str(e)

PARTS = 'each(links(it, Holds, dir="out", kind=Part)'   # + ", <keywords>)"
BOX = {"id": "b1", "at": "2026-12-01T00:00:00Z", "body": {"kind": "Box", "name": "Mine"},
       "facts": [{"id": "n1", "at": "2026-12-10T09:00:00Z", "body": {"kind": "note", "text": "old"}},
                 {"id": "n2", "at": "2026-12-12T09:00:00+02:00", "body": {"kind": "note", "text": "newest"}},
                 {"id": "n3", "at": "2026-12-11T09:00:00Z", "body": {"kind": "note", "text": "middle"}}],
       "ends": [{"kind": 120, "dir": "out", "id": "p1", "body": {"kind": "Part", "key": "lead", "part": "section", "order": 3},
                 "ends": [{"kind": 120, "dir": "in", "id": "b1", "body": {"kind": "Box", "name": "Mine"}},
                          {"kind": 120, "dir": "in", "id": "b2", "body": {"kind": "Box", "name": "Other"}},
                          {"kind": 120, "dir": "in", "id": "b3", "body": {"kind": "Box", "name": "Third"}}]},
                {"kind": 120, "dir": "out", "id": "p2", "body": {"kind": "Part", "key": "work", "part": "section", "order": 10}},
                {"kind": 120, "dir": "out", "id": "p3", "body": {"kind": "Part", "key": "team", "part": "section", "order": 2}},
                {"kind": 120, "dir": "out", "id": "p4", "body": {"kind": "Part", "key": "aside", "part": "other"}},
                {"kind": 120, "dir": "out", "id": "p5", "body": {"kind": "Part", "part": "section"}}]}
def keys(rows, k="key"): return [r.get(k) for r in rows]
def answer(**fields): return read(shape(**fields), BOX, 1797000000)

# ── compile: the JSON the Shell reads ───────────────────────────────────────────────────────────────────────────────────────
s = shape(a=PARTS + ", order_by=at.body.order, key=str(at.id))", b=PARTS + ", order_by=at.body.order, desc=True, lim=2, key=str(at.id))",
          c='each(facts(it, "note"), order_by=at.at, desc=True, lim=1, text=str(at.body.text))')
check("order_by: the item's field as order, not picked", s["a"] == {"$each": {"$ends": "/p", "link": "holds", "code": 120, "dir": "out", "kind": "Part"},
      "order": "@/body/order", "pick": {"key": {"$str": "@/id"}}}, s["a"])
check("desc and lim beside order", (s["b"]["order"], s["b"]["desc"], s["b"]["lim"]) == ("@/body/order", True, 2) and "lim" not in s["b"]["pick"], s["b"])
check("newest: order_by=at.at, desc=True, lim=1", (s["c"]["order"], s["c"]["desc"], s["c"]["lim"]) == ("@/at", True, 1), s["c"])
s = shape(a=PARTS + ', where=at.body.key != "lead", key=str(at.id))',
          b=PARTS + ' , where=at.body.part == "section" and at.body.key != "lead", key=str(at.id))',
          c=PARTS + ", where=at.id != it.id, key=str(at.id))")
check("!=: $ne", s["a"]["where"] == {"$ne": ["@/body/key", "lead"]}, s["a"])
check("and: $all of the comparisons", s["b"]["where"] == {"$all": [{"$eq": ["@/body/part", "section"]}, {"$ne": ["@/body/key", "lead"]}]}, s["b"])
check("it.id in a where: the record's own id", s["c"]["where"] == {"$ne": ["@/id", "/p/0/id"]}, s["c"])
c = compiled(also=PARTS + ', name=str(at.body.key), people=each(links(at, Holds, dir="in", kind=Box), where=at.id != it.id, key=str(at.id), name=str(at.body.name)))')
p = c["shape"]["also"]["pick"]["people"]
check("two hops: each(links(at, ...)) over the item's ends", p["$each"] == {"$ends": "@", "link": "holds", "code": 120, "dir": "in", "kind": "Box"}, p)
check("two hops: the second kind is read as a hop", c["reads"][0]["read"].get("hops") == ["Box"], c["reads"][0]["read"])

# ── refusals, by name ──────────────────────────────────────────────────────────────────────────────────────────────────────
for src, why in [(PARTS + ", order_by=it.name, key=str(at.id))", "a field of each item"),
                 (PARTS + ', order_by="name", key=str(at.id))', "a path starts"),
                 (PARTS + ", desc=True, key=str(at.id))", "needs order_by"),
                 (PARTS + ", order_by=at.body.order, desc=1, key=str(at.id))", "True or False"),
                 (PARTS + ", lim=0, key=str(at.id))", "from 1 to 200"), (PARTS + ", lim=201, key=str(at.id))", "from 1 to 200"),
                 (PARTS + ", lim=True, key=str(at.id))", "from 1 to 200"), (PARTS + ', lim="1", key=str(at.id))', "from 1 to 200"),
                 (PARTS + ", where=at.body.order > 1, key=str(at.id))", "comparisons of two values"),
                 (PARTS + ', where=at.body.key == "a" or at.body.key == "b", key=str(at.id))', "comparisons of two values"),
                 (PARTS + ', where=not at.body.key == "a", key=str(at.id))', "comparisons of two values"),
                 ('each(links(at, Holds, dir="in", kind=Box), key=str(at.id))', "two hops at most"),
                 ('each(facts(it, "note"), x=each(links(at, Holds, dir="in", kind=Box), key=str(at.id)))', "two hops at most"),
                 (PARTS + ', x=each(links(at, Holds, dir="in"), key=str(at.id)))', "needs kind="),
                 (PARTS + ', x=each(links(at, Holds, dir="in", kind=Box), y=each(links(at, Holds, dir="out", kind=Part), k=str(at.id))))', "two hops at most"),
                 (PARTS + ', x=each(links(at, Holds, dir="in", kind=Box), y=links(at, Holds, dir="out", kind=Part).id))', "third hop")]:
    got = refused(src)
    check("refused: %s" % src[len(PARTS) + 2:] if src.startswith(PARTS) else "refused: %s" % src, why in got, got)

# ── read: the reference answers ───────────────────────────────────────────────────────────────────────────────────────────────
a = answer(up=PARTS + ", order_by=at.body.order, key=str(at.id))", down=PARTS + ", order_by=at.body.order, desc=True, key=str(at.id))",
           two=PARTS + ", order_by=at.body.order, desc=True, lim=2, key=str(at.id))", first=PARTS + ", lim=1, key=str(at.id))",
           text=PARTS + ", order_by=at.body.key, key=str(at.id))")
check("order_by: numbers ascending (3 < 10 as numbers), the ones missing it last in their order", keys(a["up"]) == ["p3", "p1", "p2", "p4", "p5"], a["up"])
check("desc: largest first, missing still last", keys(a["down"]) == ["p2", "p1", "p3", "p4", "p5"], a["down"])
check("lim after the sort", keys(a["two"]) == ["p2", "p1"], a["two"])
check("lim alone: the first in the core's order", keys(a["first"]) == ["p1"], a["first"])
check("text sorts as text", keys(a["text"]) == ["p4", "p1", "p3", "p2", "p5"], a["text"])
a = answer(newest='each(facts(it, "note"), order_by=at.at, desc=True, lim=1, text=str(at.body.text))',
           oldest='each(facts(it, "note"), order_by=at.at, text=str(at.body.text))')
check("newest: times by the moment (+02:00 read as its UTC moment), one kept", keys(a["newest"], "text") == ["newest"], a["newest"])
check("times ascending", keys(a["oldest"], "text") == ["old", "middle", "newest"], a["oldest"])
a = answer(ne=PARTS + ', where=at.body.key != "lead", key=str(at.id))',
           sections=PARTS + ', where=at.body.part == "section" and at.body.key != "lead", order_by=at.body.order, key=str(at.id))')
check("!=: a missing side is unequal, so kept (p5 has no key)", keys(a["ne"]) == ["p2", "p3", "p4", "p5"], a["ne"])
check("and: sections but the lead, in their order", keys(a["sections"]) == ["p3", "p2", "p5"], a["sections"])
a = answer(also=PARTS + ', where=at.body.key == "lead", name=str(at.body.key), people=each(links(at, Holds, dir="in", kind=Box), where=at.id != it.id, '
                       'order_by=at.body.name, desc=True, key=str(at.id), name=str(at.body.name)))')
check("two hops: the other records the linked one holds, the record itself left out", a["also"] == [{"name": "lead", "people": [
      {"key": "b3", "name": "Third"}, {"key": "b2", "name": "Other"}]}], a["also"])
check("two hops: an item with no ends read has an empty list", answer(x=PARTS + ', where=at.body.key == "work", p=each(links(at, Holds, dir="in", kind=Box), key=str(at.id)))')["x"]
      == [{"p": []}])
# a malformed arrangement the reader is handed keeps nothing (never every row, never the unsorted list)
base = {"$each": {"$ends": "/p", "code": 120, "dir": "out", "kind": "Part"}, "pick": {"key": {"$str": "@/id"}}}
for name, extra in [("order no path", {"order": "body/order"}), ("order a number", {"order": 1}), ("desc no bool", {"order": "@/id", "desc": "yes"}),
                    ("lim 0", {"lim": 0}), ("lim text", {"lim": "2"}), ("lim bool", {"lim": True})]:
    check("reader: %s keeps nothing" % name, read({"x": dict(base, **extra)}, BOX, 1797000000)["x"] == [])
check("reader: $all of nothing is false", read({"x": dict(base, where={"$all": []})}, BOX, 1797000000)["x"] == [])
check("reader: $all with an unknown test is false", read({"x": dict(base, where={"$all": [{"$eq": ["@/body/part", "section"]}, {"$gt": [1, 0]}]})}, BOX, 1797000000)["x"] == [])

print("view_sort_ne_hop FAILED %d" % failed if failed else "view_sort_ne_hop all passed")
sys.exit(1 if failed else 0)
