"""python3 installer/pkg/tests/view_test.py · words/view.py: a View written in Python compiles to the page and projection the Shell reads, and refuses what it cannot draw."""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import FULL as PACKAGES, SAMPLES, tree_range
from pkg.read import from_disk
from pkg.release import compile_package
from pkg.read import Refused

fails = []
def check(name, ok, why=""):
    print(("ok  " if ok else "FAIL"), name, "" if ok else why)
    if not ok: fails.append(name)

def tree(_):
    return from_disk(PACKAGES, SAMPLES)

T = json.loads(compile_package(tree("brain"), "sample")["types/Story.json"])
check("the page names only components the Shell declares", T["composition"]["page"]["c"] == "frame"
      and [k["c"] for k in T["composition"]["page"]["kids"]] == ["kv", "section", "section", "section"])
check("the page watches the record and its read", set(T["composition"]["reads"]) == {"it", "pv"})
check("the read is one projection, named after the View", list(T["projections"]) == ["story_view"])

SRC = open(os.path.join(SAMPLES, "sample", "package.py")).read()
def refused(old, new):
    files = tree("brain")
    def f(d):
        x = files(d)
        if d == "sample": x = dict(x, **{"package.py": SRC.replace(old, new).encode()})
        return x
    try: compile_package(f, "sample"); return None
    except Refused as e: return str(e)
check("a component the Shell does not declare is refused", "no component the Shell declares" in (refused("ui.kv(", "ui.chart(") or ""))
check("a prop the component has not is refused", "has no prop" in (refused('ui.section(title="Rules"', 'ui.section(heading="Rules"') or ""))
check("a field the read has not is refused", "no field of the read" in (refused("items=view.rules", "items=view.nothing") or ""))
def compiled(old, new):
    files = tree("brain")
    return json.loads(compile_package(lambda d: dict(files(d), **{"package.py": SRC.replace(old, new).encode()}) if d == "sample" else files(d),
                                      "sample")["types/Story.json"])
pt = compiled("items=view.rules", 'items=view.rules["/0/text"]')["composition"]["page"]
def walk(e): return [e] + [x for k in e.get("kids", []) for x in walk(k)]
ptr = [e["p"]["items"] for e in walk(pt) if isinstance(e.get("p", {}).get("items"), dict) and e["p"]["items"].get("of", "").startswith("/0/rules")]
check("view.<field>[\"/0/x\"] is a pointer into that field of the read", ptr == [{"read": "pv", "of": "/0/rules/0/text"}], ptr)
check("view.<not a field>[...] is refused", "no field of the read" in (refused("items=view.rules", 'items=view.nope["/x"]') or ""))
check("view.<field>[...] takes a pointer", "takes a pointer" in (refused("items=view.rules", 'items=view.rules["x"]') or ""))
check("a required prop missing is refused", "needs title" in (refused("ui.frame(eyebrow=it.number, title=it.name,", "ui.frame(eyebrow=it.number,") or ""))

# ── A Type prop: Board names a Type on a Flow by its class, and reads that Flow's stages from its Kind/2 ──────────────────
PIPELINE = '''"""Pipeline · a test package: deals on a Flow, and a desk whose page draws them by stage."""
from pkg import Field, Shape, List, Flow, Stage, Move, View, each, it, at, view, ui, Package
from base import Named


class Sales(Flow):
    """A deal from first word to its end."""
    lead = Stage("active", start=True)
    won = Stage("final")
    lost = Stage("final")
    win = Move(frm="lead", to="won")
    lose = Move(frm="lead", to="lost")


class Deal(Named):
    """A deal."""
    flow = Sales


class Row(Shape):
    """One deal as the desk lists it."""
    id = Field(max=40, required=True)
    name = Field(max=80)
    stage = Field(max=40)


class Desk(Named):
    """A desk and the deals it works."""
    deals = List(Row)


class DeskView(View):
    on = Desk
    deals = each(it.deals, id=str(at.id), name=str(at.name), stage=str(at.stage))
    page = ui.frame(title=it.name, kids=[ui.board(kind=Deal, items=view.deals, empty="None"),
                                         ui.tally(kind=Deal, by="stage", rows=[])])


package = Package("Pipeline", "1.0.0", uses={"Base": "^1.0", "Shell": "''' + tree_range("shell", PACKAGES) + '''"})
'''


def pipeline(source=PIPELINE):
    files = tree("brain")
    return lambda d: {"package.py": source.encode()} if d == "pipeline" else files(d)


def pipeline_refused(old, new):
    try: compile_package(pipeline(PIPELINE.replace(old, new)), "pipeline"); return None
    except Refused as e: return str(e)


desk = json.loads(compile_package(pipeline(), "pipeline")["types/Desk.json"])
board = desk["composition"]["page"]["kids"][0]
check("Board: names its Type by the class, written as the Type's name", board == {"c": "board", "p": {
    "kind": "Deal", "items": {"read": "pv", "of": "/0/deals"}, "empty": "None"}}, board)
check("Board: the Type's Kind/2 carries the Flow's stages, in order, for the Board to read",
      list(json.loads(compile_package(pipeline(), "pipeline")["kinds/Deal.json"])["base"]["flow"]["stages"]) == ["lead", "won", "lost"])
check("Tally: by is one of its values", desk["composition"]["page"]["kids"][1]["p"]["by"] == "stage")
check("Board: a Type on no Flow is refused", "is on no Flow" in (pipeline_refused("ui.board(kind=Deal", "ui.board(kind=Desk") or ""))
check("Board: a Shape is refused: the prop names a Type", "the prop names a Type" in (pipeline_refused("ui.board(kind=Deal", "ui.board(kind=Row") or ""))
check("Board: a Type written as text is refused", "names a Type by its class" in (pipeline_refused("ui.board(kind=Deal", 'ui.board(kind="Deal"') or ""))
check("Board: its Type is required", "needs kind" in (pipeline_refused("ui.board(kind=Deal, ", "ui.board(") or ""))
check("Tally: a by it does not list is refused", "is not one of" in (pipeline_refused('by="stage"', 'by="week"') or ""))

# ── links(it, <LinkKind>, dir=, kind=...): the Type at the other end by its class, or by its name with no import ──────────────
LINKS = PIPELINE.replace("from base import Named", "from base import Named, About").replace("each, it,", "each, links, it,").replace(
    "    deals = each(it.deals,", "    linked = each(links(it, About, dir=\"in\", kind=Deal), key=str(at.id), name=str(at.body.name))\n    deals = each(it.deals,")
def listed(source):
    """the Pipeline beside every package on disk, listed as read.from_disk lists them: what kind="<Type>" is checked against"""
    files, f = tree("brain"), pipeline(source)
    f.names = lambda: list(files.names()) + ["pipeline"]
    return f
def links_read(old, new):
    d = json.loads(compile_package(listed(LINKS.replace(old, new)), "pipeline")["types/Desk.json"])["projections"]["desk_view"]
    return d["reads"][0]["read"], d["shape"]["linked"]["$each"]
typed = links_read("", "")
check("links(kind=<Type>): the read asks for that Type's ends only", typed[0].get("ends") == ["Deal"] and "ends_any" not in typed[0], typed)
check("links(kind=\"<Type>\"): by name, the same ends_kinds and the same $ends as the class", links_read("kind=Deal)", 'kind="Deal")') == typed)
by_name = links_read("kind=Deal)", 'kind="Space")')
check("links(kind=\"Space\"): a Type only another package declares, by name, with no import",
      by_name[0].get("ends") == ["Space"] and "ends_any" not in by_name[0] and by_name[1]["kind"] == "Space", by_name)
core_kind = links_read("kind=Deal)", 'kind="Collection")')
check("links(kind=\"Collection\"): one of the core's own kinds, which no package declares a Type of, is taken by its name",
      core_kind[0].get("ends") == ["Collection"] and core_kind[1]["kind"] == "Collection", core_kind)
kindless = links_read(", kind=Deal)", ")")
check("links(...) with no kind: every end (ends_any), no kinds", kindless[0].get("ends_any") is True and kindless[0].get("ends") == []
      and "kind" not in kindless[1], kindless)
def links_refused(new):
    try: compile_package(listed(LINKS.replace("kind=Deal)", new)), "pipeline"); return None
    except Refused as e: return str(e)
for bad in ('kind="deal")', 'kind="Deal s")', 'kind="")', 'kind="Deal.x")', 'kind="1Deal")', 'kind="Deal\\n")'):
    check("links(kind=%s): no Type name, refused" % bad[5:-1], "is no Type name" in (links_refused(bad) or ""), links_refused(bad))
check("links(kind=\"<Shape>\"): a class it sees by that name must be a Type", "is no Type with records" in (links_refused('kind="Row")') or ""))
check("links(kind=\"Nope\"): a name no package declares a Type of is refused",
      "kind='Nope' names no Type in any package" in (links_refused('kind="Nope")') or ""), links_refused('kind="Nope")'))
check("links(kind=\"Deall\"): a typo of a Type's name is refused", "names no Type in any package" in (links_refused('kind="Deall")') or ""))
unlisted = json.loads(compile_package(pipeline(LINKS.replace("kind=Deal)", 'kind="Space")')), "pipeline")["types/Desk.json"])
check("links(kind=\"<Type>\"): a compile that cannot list every package (an install) takes the name the author's compile checked",
      unlisted["projections"]["desk_view"]["reads"][0]["read"]["ends"] == ["Space"])
check("links(kind=<a number>): refused", "its class or its name" in (links_refused("kind=3)") or ""))

# ── A read through a Connection: connection(...) in a View, row.<field> in a drawer, view.<read>.<field> or ["/pointer"] ──────
# A test package, written here: a Type whose View reads through the example-recorder Connection (Recorder) and lists the viewer's
# own Meetings (Calls' Meeting and Transcript), so these checks need no package outside tests/full
READS = '''"""Reads · a test package: a page that reads through a Connection and lists the viewer's own records."""
from pkg import connection, mine, row, Field, View, links, at, view, it, ui, Package
from base import Named, About
from calls import Meeting, Transcript


class Holder(Named):
    """A record whose page reads its calls, their words and an account through the Connection."""
    note = Field(max=80)


class HolderView(View):
    on = Holder
    calls = mine("meetings", Meeting, key=str(at.id), title=str(at.body.title), platform=str(at.body.platform),
                 status=str(at.body.status), native_meeting_id=str(at.body.native_meeting_id),
                 transcript=links(at, About, dir="in", kind=Transcript).id)
    lines = connection("example-recorder", "transcript.get", node=row.transcript, pick="call", live="transcript.live",
                       args={"platform": row.platform, "native_meeting_id": row.native_meeting_id},
                       each="/segments", shape={"who": "/speaker", "start": "/start", "end": "/end", "text": "/text"})
    balance = connection("example-recorder", "account.balance")
    page = ui.frame(title=it.name, kids=[
        ui.section(title="Calls", kids=[
            ui.table(columns=[{"key": "title", "label": "Call", "as": "text"}, {"key": "status", "label": "Status", "as": "chip"}],
                     rows=view.calls, opens="call", empty="None"),
            ui.drawer(id="call", title=row.title, sub=row.status, kids=[ui.transcript(lines=view.lines, empty="None")])]),
        ui.section(title="Account", kids=[ui.kv(rows=[{"label": "Balance", "value": view.balance.balance_usd}])]),
    ])


package = Package("Reads", "1.0.0", uses={"Base": "^1.0", "Shell": "''' + tree_range("shell", PACKAGES) + '''", "Recorder": "''' + tree_range("recorder", PACKAGES) + '''",
                  "Calls": "''' + tree_range("calls", PACKAGES) + '''"})
'''
PACKAGED = from_disk(PACKAGES)
api = json.loads(compile_package(lambda d: {"package.py": READS.encode()} if d == "reads" else PACKAGED(d),
                                 "reads")["types/Holder.json"])["composition"]
check("connection(): a View read through a Connection call, bound to the drawer's row, fed live",
      api["reads"]["lines"] == {"call": "connection", "pick": "call", "args": {"connection": "example-recorder", "call": "transcript.get",
      "node": {"row": "/transcript"}, "args": {"platform": {"row": "/platform"}, "native_meeting_id": {"row": "/native_meeting_id"}},
      "live": "transcript.live"}, "each": {"of": "/segments", "shape": {"who": "/speaker", "start": "/start",
      "end": "/end", "text": "/text"}}}, api["reads"]["lines"])
mr = api["reads"]["calls"]
check("mine(): the viewer's own account collection, one row per record of the Type, with one more hop",
      mr["call"] == "mine" and mr["args"]["account"] == "meetings" and mr["args"]["kind"] == "Meeting"
      and mr["args"]["each"]["pick"]["title"] == {"$str": "@/body/title"}
      and mr["args"]["each"]["pick"]["transcript"] == {"$first": {"$ends": "@", "link": "about", "code": 103, "dir": "in", "kind": "Transcript"}, "of": "/id"}
      and mr["args"]["each"]["hops"] == ["Transcript"] and "pv" not in api["reads"], mr)
check("connection(): without a node it goes under the person's own Grant", api["reads"]["balance"] == {"call": "connection",
      "args": {"connection": "example-recorder", "call": "account.balance"}}, api["reads"]["balance"])
def deep(e): return [e] + [x for k in e.get("kids", []) for x in deep(k)]
kv = [e for e in deep(api["page"]) if e["c"] == "kv"][0]["p"]["rows"][0]["value"]
check("view.<read>.<field> is a pointer into that read", kv == {"read": "balance", "of": "/balance_usd"}, kv)
check("row.<field> is the picked row's field", [e for e in deep(api["page"]) if e["c"] == "drawer"][0]["p"]["title"] == {"row": "/title"})
sys.exit(1 if fails else 0)
