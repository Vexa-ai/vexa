"""python3 installer/pkg/tests/own_read_test.py · own(): a View's read of the signed-in viewer's own record (one row, as mine() picks), and a
links item's query (Shell 3.0.48): each compiles to the shape the Shell reads, and refuses what it cannot draw."""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import FULL as PACKAGES, tree_range
from pkg.disk import from_disk
from pkg.compiler import compile_package
from pkg.load import Refused

fails = []
def check(name, ok, why=""):
    print(("ok  " if ok else "FAIL"), name, "" if ok else why)
    if not ok: fails.append(name)

# A test package, written here: a Type whose page links out with the viewer's own record's id and its first linked Meeting
# (Calls' Meeting) in the address's query, so these checks need no package outside brain/packages
OWN = '''"""Owns · a test package: a page that reads the viewer's own record and puts its ids in a link's query."""
from pkg import own, each, Field, View, links, at, view, it, ui, Package
from base import Named, With
from calls import Meeting


class Offer(Named):
    """A record whose page links out, carrying who the viewer is."""
    link = Field(max=160)


class OfferView(View):
    on = Offer
    me = own(key=str(at.id), name=str(at.body.name), meeting=links(at, With, dir="in", kind=Meeting).id)
    page = ui.frame(title=it.name, kids=[
        ui.links(title="Out", items=[{"name": "Go", "to": it.link, "sub": "out",
                                      "query": {"client_reference_id": view.me["/0/meeting"], "who": view.me.key, "src": "brain"}}])])


package = Package("Owns", "1.0.0", uses={"Base": "^1.0", "Shell": "''' + tree_range("shell", PACKAGES) + '''", "Calls": "''' + tree_range("calls", PACKAGES) + '''"})
'''
PACKAGED = from_disk(PACKAGES)
def build(src):
    return json.loads(compile_package(lambda d: {"package.py": src.encode()} if d == "owns" else PACKAGED(d), "owns")["types/Offer.json"])["composition"]
def refused(old, new):
    try: build(OWN.replace(old, new)); return None
    except Refused as e: return str(e)

api = build(OWN)
me = api["reads"]["me"]
check("own(): one row of the viewer's own record, picks as mine() has them, the hop to its first Meeting",
      me == {"call": "own", "args": {"each": {"pick": {"key": {"$str": "@/id"}, "name": {"$str": "@/body/name"},
             "meeting": {"$first": {"$ends": "@", "link": "with", "code": 134, "dir": "in", "kind": "Meeting"}, "of": "/id"}},
             "hops": ["Meeting"]}}}, me)
check("own(): no account, key or kind from the page (the Shell anchors it on whoami)", set(me["args"]) == {"each"}, me)
check("own(): it is the page's read, not the projection's", "pv" not in api["reads"], list(api["reads"]))
def deep(e): return [e] + [x for k in e.get("kids", []) for x in deep(k)]
item = [e for e in deep(api["page"]) if e["c"] == "links"][0]["p"]["items"][0]
check("a links item's query: each pair a text or a read's field, as compose.js queryOf reads it",
      item["query"] == {"client_reference_id": {"read": "me", "of": "/0/meeting"}, "who": {"read": "me", "of": "/key"}, "src": "brain"}
      and item["to"] == {"read": "it", "of": "/fields/link"}, item)

OWNLINE = 'own(key=str(at.id), name=str(at.body.name), meeting=links(at, With, dir="in", kind=Meeting).id)'
check("own(\"x\", ...): positional args refused", "keywords only" in (refused(OWNLINE, 'own("meetings", key=str(at.id))') or ""))
check("own(): no picks refused", "at least one field" in (refused(OWNLINE, "own()") or ""))
check("own(): links(at, ...).id without kind refused", "needs kind" in (refused(OWNLINE, 'own(m=links(at, With, dir="in").id)') or ""),
      refused(OWNLINE, 'own(m=links(at, With, dir="in").id)'))
r = refused(OWNLINE, 'own(key=str(at.id), m=links(at, With, dir="in", kind=Meeting).id, l=each(links(it, With, dir="in", kind=Meeting), k=str(at.id)))')
check("own(): an each over the viewer's links refused (one row, picks only)", "str(at.<path>) and links(at, ..., kind=<Type>).id only" in (r or ""), r)

Q = '"query": {"client_reference_id": view.me["/0/meeting"], "who": view.me.key, "src": "brain"}'
nine = '"query": {' + ", ".join('"q%d": "v"' % i for i in range(9)) + "}"
check("query: more than 8 pairs refused", "1 to 8 pairs" in (refused(Q, nine) or ""), refused(Q, nine))
check("query: an empty query refused", "1 to 8 pairs" in (refused(Q, '"query": {}') or ""))
check("query: a name not plain refused", "no plain name" in (refused(Q, '"query": {"a&b": "v"}') or ""))
check("query: a blank value refused", "a text, a number or a read" in (refused(Q, '"query": {"a": " "}') or ""))
check("query: a nested object refused", "a text, a number or a read" in (refused(Q, '"query": {"a": {"b": "c"}}') or ""))
check("query: view.<field> of an undeclared read refused", "no field of the read" in (refused(Q, '"query": {"a": view.nope["/0/x"]}') or ""))
sys.exit(1 if fails else 0)
