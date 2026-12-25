"""python3 brain/packages/shell/tests/package_test.py · the Shell as it installs: its components and tools compile, it
installs on Base in a fake brain and a second plan writes nothing, its four tools run through the core's own placeholder fill,
and what the panel's presses write is what its sidebar reads.

The four tools act on the open record ($open), which the core's fill does not resolve. The compiler carries
them in the release and writes them nowhere; this test prints each such step as "held", never as a pass."""
import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
OPEN = os.path.join(HERE, "..", "..", "..", "installer")
sys.path.insert(0, os.path.join(OPEN, "pkg", "tests"))
from where import FULL, PACKAGES, SAMPLES                    # noqa: E402  (where.py makes `import pkg` work)
from in_memory import brain_with, changed, look, records as sent  # noqa: E402

from pkg.compiler import compile_package                     # noqa: E402
from pkg.disk import from_disk                               # noqa: E402
from pkg.corepath import core_path                           # noqa: E402

DISK, TESTED = from_disk(PACKAGES, SAMPLES), from_disk(FULL)


OLDER = b'''class OlderPage(Named):
    """A page kept from before."""


class OlderPages(Entry):
    label = "Older pages"
    kind = OlderPage
    icon = "doc"
    rank = 90


'''


def SOURCES(name):
    """a package's files; Documents is the installer's own test package, set to use this Shell and to list a second Type"""
    if name != "documents":
        return DISK(name)
    files = TESTED(name)
    return dict(files, **{"package.py": files["package.py"].replace(b'"Shell": "^2.1"', b'"Shell": "^3.0"').replace(b'label = "Documents"', b'label = "Documents"\n    rank = 10').replace(b"class DocumentView(", OLDER + b"class DocumentView(")})


SOURCES.names = DISK.names        # what stands beside them: a name one of those declares is no misspelt one


TOOLS = ("pin", "unpin", "move_pin", "switch_group")
failures, holds = 0, 0


def check(name, ok, why=""):
    global failures
    failures += not ok
    print(("ok  " if ok else "FAIL"), name, "" if ok else why)


def hold(name, why):
    global holds
    holds += 1
    print("held ·", name, "·", why)


parts = compile_package(SOURCES, "shell")
release = json.loads(parts["release.json"])
tool = lambda name: json.loads(parts["tools/%s.json" % name])
components = json.loads(parts["contracts/composition.v1/components.json"])["components"]
held = {h["name"]: h for h in release.get("held", [])}

# ── What it declares ─────────────────────────────────────────────────────────────────────────────────────────────────────
check("components: Board and Tally beside Frame, Section, Kv and Thread",
      {"board", "tally", "frame", "section", "kv", "thread"} <= set(components), sorted(components))
check("Board: names a Type on a Flow, and the records' id, name and stage", components["board"]["props"]["kind"] == {
    "type": "type", "required": True, "flow": True} and components["board"]["props"]["items"]["fields"] == ["id", "name", "stage"])
check("Tally: by stage or by when a move was made, rows of key, count, sum and unit",
      components["tally"]["props"]["by"]["enum"] == ["stage", "moved"]
      and components["tally"]["props"]["rows"]["fields"] == ["key", "count", "sum", "unit"])
check("tools: pin, unpin, move_pin and switch_group are carried in the release",
      all("tools/%s.json" % t in parts for t in TOOLS), sorted(parts))
offered = json.loads(parts["setup.json"]).get("tools", []) if "setup.json" in parts else []
for t in TOOLS:
    if t in held:
        check("tools: %s, held, is in no Setup" % t, t not in offered, offered)
        hold("%s is not offered" % t, "; ".join(held[t]["why"]))
    else:
        check("tools: %s is in the Shell's Setup" % t, t in offered, offered)
PINS_OPEN = {"all": [{"path": "record.kind", "op": "eq", "value": "Collection"},
                     {"path": "record.name", "op": "eq", "value": "Pins"}]}   # the right to change it is needs_change: a when reads
                                                                               # only the record's body and facts
check("tools: each is meant only for the person's own open Pins",
      all(tool(t)["on"] == "Node" and tool(t)["when"] == PINS_OPEN and tool(t)["needs_change"] for t in TOOLS))
check("switch_group: the choice is a fact on their Pins, never a copy of membership",
      tool("switch_group")["calls"] == [{"op": "fact", "node": {"$open": "id"}, "body": {"kind": "current_group",
                                         "group": {"$in": "group"}}, "source": "tool:switch_group"}])
check("tools: none grants, signs or erases", not any(c["op"] in ("sign", "erase") or c.get("kind") in ("see", "change", "member")
                                                    for t in TOOLS for c in tool(t)["calls"]))
# PanelPresence: where the person's panel is, one record whose body is replaced; Contribution:
# what a package adds at an extension point of another's list or page (pkg/contributions.py); no other Type
check("Shell declares two Types, Contribution and PanelPresence", sorted(p for p in parts if p.startswith("types/") and not p.endswith(".seed.json"))
      == ["types/Contribution.json", "types/PanelPresence.json"], sorted(p for p in parts if p.startswith("types/")))
contribution = json.loads(parts["types/Contribution.json"])
check("Contribution: one kind, a slot field (columns, section, home), written by the install alone", contribution.get("written_by") == "install"
      and contribution["fields"]["slot"].get("values") == ["columns", "section", "home"]
      and {"slot", "on", "part", "package", "layer", "release"} <= set(contribution["fields"]), contribution)


# ── The four tools through the core's own fill (core/api/tools/call.py), not a resolver of this test's ──────────────────────────
def core_fill():
    """fill as the core has it, lifted out of core/api/tools/call.py unchanged; of errors it needs Fail"""
    source = open(core_path("api", "tools", "call.py")).read()       # brain/core once materialised, else the repo's core/ (pkg/corepath.py)
    found = [n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == "fill"]
    assert len(found) == 1, "core/api/tools/call.py has no single fill"

    class Fail(Exception):
        def __init__(self, status, message):
            super().__init__(status, message)
            self.status = status

    space = {"errors": type("errors", (), {"Fail": Fail})}
    exec(compile(ast.Module(body=found, type_ignores=[]), "core/api/tools/call.py", "exec"), space)
    return space["fill"], Fail


def opens(value):
    if isinstance(value, dict):
        return ("$open" in value) or any(opens(v) for v in value.values())
    return any(opens(v) for v in value) if isinstance(value, list) else False


fill, Fail = core_fill()
ARGS = {"pin": {"page": "page-1"}, "unpin": {"page": "page-1"}, "move_pin": {"order": ["page-2", "page-1"]},
        "switch_group": {"group": "group-b"}}
for t in TOOLS:
    body = tool(t)
    try:
        ops = fill(body["calls"], ARGS[t], set(body["input_schema"]["properties"]))
    except Fail as refused:
        check("core fill: %s's calls are filled" % t, False, refused.args)
        continue
    check("core fill: %s's inputs are filled" % t, json.dumps(ARGS[t][next(iter(ARGS[t]))]) in json.dumps(ops), ops)
    if opens(ops):
        hold("%s through the core's fill" % t, "the open record is left as {\"$open\": \"id\"}, so the batch names no Pins")
    else:
        check("core fill: %s names its Pins" % t, True)

# ── Base, Shell and a package that lists something, into a fake brain; a second plan writes nothing ──────────────────────
INSTALL = ("base", "shell", "documents")
brain = brain_with(*INSTALL, sources=SOURCES)
created = set(sent(SOURCES, "shell"))
check("install: the Shell's records are in force, its own Installed among them",
      created <= set(brain.in_force["Shell"]["records"]) and "Shell" in {body["package"] for body in brain.every("Installed")}, sorted(created))
check("install: no held tool is written", not any("tool:shell/%s" % t in created for t in held), sorted(created))
again = changed(look(brain, SOURCES, *INSTALL)[1])
check("install: a second install of Base, Shell and Documents writes nothing", again == {}, again)

# ── What the panel's presses write is what sidebar() reads ───────────────────────────────────────────────────────────────
NODE = """
const ui = require(process.argv[1]);
const input = JSON.parse(require("fs").readFileSync(0, "utf8"));
if (input.mode === "ops") {
  const p = input.pins;
  process.stdout.write(JSON.stringify({
    start: ui.startOps(),
    pin: input.pages.map((page) => ui.pinOps(p, page)),
    unpin: ui.unpinOps(p, { pin: "pinned", id: input.pages[1] }, { pins: [] }),
    hide: ui.unpinOps(p, { pin: "shown", package: "Documents", kind: "Document" }, { unpinned: [] }),
    move: ui.moveOps(p, [input.pages[2], input.pages[0], input.pages[0]]),
    group: ui.switchOps(p, "group-b"),
  }));
} else {
  const w = input.world, get = (id) => w.records[id] || null;
  ui.sidebar({
    operator: async () => w.operator,
    byKey: async (key) => get(w.keys[key]),
    members: async (id) => w.members[id] || [],
    byId: async (id) => (w.hidden.includes(id) ? null : get(id)),
    whoami: async () => input.whoami,
    own: async (key, opts) => (key === ui.PINS_KEY ? Object.assign({}, w.pins,
      { facts: w.pins.facts.filter((f) => opts.fact_kinds.includes(f.body.kind)) }) : null),
    given: async () => Object.values(w.records).filter((r) => { const b = typeof r.body === "string" ? JSON.parse(r.body) : r.body; return b && b.kind === "Installed" && b.package === "Documents" }).map((r) => r.id), waiting: async () => ({ count: 4 }), shared: async () => ({ count: 0 }),
  }).then((model) => process.stdout.write(JSON.stringify(model)));
}
"""
SIDEBAR = os.path.join(HERE, "..", "ui", "sidebar.js")


def node(payload):
    """sidebar.js is a browser script that also exports for node; a copy of ui/ in a folder of its own loads as CommonJS whatever
    package.json lies above this tree (the repository's root sets "type": "module", under which `module` is not defined)"""
    with tempfile.TemporaryDirectory() as folder:
        ui = os.path.join(folder, "ui")
        shutil.copytree(os.path.dirname(SIDEBAR), ui)
        answer = subprocess.run(["node", "-e", NODE, os.path.join(ui, "sidebar.js")], capture_output=True, text=True,
                                input=json.dumps(payload))
    if answer.returncode:
        print(answer.stderr)
    return json.loads(answer.stdout or "{}")


def apply(ops):
    """the ops of one press as the core's write takes them; the stand-in takes everything but an unlink"""
    for o in ops:
        if o["op"] == "unlink":
            brain.links.discard((o["src"], o["dst"], o["kind"]))
    brain.call_tool([o for o in ops if o["op"] != "unlink"], brain.caller)


pins = brain.sid("shell:pins")
pages = [brain.add("page:%d" % i, {"kind": "Document", "name": name}) for i, name in enumerate(["Plan", "Notes", "Gone"])]
if shutil.which("node") is None:
    print("skip the panel's presses and the sidebar: no node here to run ui/sidebar.js")
    print("%d failed, %d held" % (failures, holds))
    sys.exit(1 if failures else 0)
ops = node({"mode": "ops", "pins": pins, "pages": pages})
check("press: start makes the person's Pins at their own key", [o.get("key") for o in ops.get("start", [])] == ["shell:pins"],
      ops.get("start"))
apply(ops["start"])
for one in ops["pin"]:
    apply(one)
apply(ops["unpin"])
apply(ops["hide"])
apply(ops["move"])
apply(ops["group"])
check("press: pin and unpin leave the pages linked In their Pins",
      sorted(l["id"] for l in brain.get(pins)["links"] if l["kind"] == 133) == sorted([pages[0], pages[2]]))

OPERATOR = "operator"
records, keys, members = {}, {}, {}
for record_id, record in brain.records.items():
    got = brain.get(record_id)
    records[record_id] = {"id": record_id, "by": OPERATOR, "vouched": True, "body": record["body"], "facts": got["facts"]}
for key in ["collection:packages"] + ["release:" + body["release"] for body in brain.every("Installed")]:
    keys[key] = brain.sid(key)
for (src, dst, kind) in brain.links:
    if kind == "in":
        members.setdefault(dst, []).append(src)
mine = brain.get(pins)
# get_node names who made each link; the fake does not keep it, and every link on Pins here was the person's own press
mine["links"] = [dict(l, by=brain.caller) for l in mine["links"]]
WHOAMI = {"caller": brain.caller, "node": "person-node", "space": "space-1", "groups": [
    {"id": "group-a", "body": json.dumps({"kind": "Group", "name": "Larkfield"})},
    {"id": "group-b", "body": json.dumps({"kind": "Group", "name": "Beta"})}]}
world = {"operator": OPERATOR, "records": records, "keys": keys, "members": members, "pins": mine, "hidden": [pages[2]]}
model = node({"mode": "sidebar", "world": world, "whoami": WHOAMI})
check("sidebar: the group the press chose is current, named from whoami's JSON-text body",
      [(model.get("group") or {}).get(k) for k in ("id", "name")] == ["group-b", "Beta"],
      model.get("group"))
check("sidebar: Waiting, Documents' Older pages (still shown), then the pins in the pressed order, leaving out the one they can no longer read, then Settings",
      [e["label"] for e in model.get("entries", [])] == ["Waiting", "Older pages", "Plan", "Settings"], model.get("entries"))
check("sidebar: the hidden Documents entry is one whole-state fact, keyed by package and Type",
      model.get("hidden") == ["Documents:Document"] and [e["label"] for e in model.get("unpinned", [])] == ["Documents"],
      model)

world["pins"] = dict(mine, facts=[f for f in mine["facts"] if f["body"]["kind"] != "unpinned"])
model = node({"mode": "sidebar", "world": world, "whoami": WHOAMI})
shown = [e for e in model.get("entries", []) if e.get("pin") == "shown"]
check("sidebar: shown again, Documents lists its entries at layer 2 (it uses Shell, which uses Base), Documents before Older pages by rank",
      [(e["label"], e["layer"]) for e in shown] == [("Documents", 2), ("Older pages", 2)], shown)

print("%d failed, %d held" % (failures, holds))
sys.exit(1 if failures else 0)
