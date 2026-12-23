"""python3 installer/pkg/tests/install_test.py · the install of brain/app's packages, end to end, with no brain.

A fake brain stands in for the core: it answers the install's reads and applies its ops the way write() would. Base, Shell and
Sample are installed onto it, then everything the compiler and the install must refuse is tried, then the data policy
is run over records that do and do not fit.
"""
import ast
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import PACKAGES, SAMPLES, used_range

from pkg.compiler import compile_package
from pkg.disk import folders, from_disk, layers
from pkg.fits import _shaped, fits
from pkg.install import plan
from pkg.load import Refused, load
from pkg.tools import read_tool, refused_calls
from fake import FakeBrain

SOURCES = from_disk(PACKAGES, SAMPLES)
SHELL_RANGE = used_range("sample", "Shell")   # the range Sample's package.py declares, never typed here


failures = 0


def check(name, ok, why=""):
    global failures
    failures += not ok
    print(("ok  " if ok else "FAIL"), name, "" if ok else why)


def refusal(run):
    """the refusal's message, or None when it ran"""
    try:
        run()
        return None
    except Refused as e:
        return str(e)


def install(brain, name, sources=SOURCES, **options):
    result = plan(name, sources(name), brain, deps=sources, **options)
    brain.apply(result["ops"])
    return result


def edited(name, *changes):
    """the package sources with one package's package.py changed: each (old, new) replaced once, in order"""
    def sources(folder):
        files = SOURCES(folder)
        if folder != name:
            return files
        source = files["package.py"]
        for old, new in changes:
            assert old in source, old
            source = source.replace(old, new, 1)
        return dict(files, **{"package.py": source})
    return sources


EVERYONE_ID = "00000000-0000-0000-0000-000000000001"


def body_of(brain, key):
    return json.loads(brain.read(key)["body"])


# ── Installing Base, Shell and Sample ──────────────────────────────────────────────────────────────────────────────────

BASE_VERSION = load("base", SOURCES("base")).line["version"]
BASE_NUMBER = (lambda major, minor, patch: major * 10000 + minor * 100 + patch)(*map(int, BASE_VERSION.split(".")))
brain = FakeBrain()
base = install(brain, "base")
check("Base: its Type, Kind, Setup and collection are created, then its release and Installed record",
      {"type:Installed", "kind:Installed", "setup:base/" + BASE_VERSION, "collection:packages"} <= set(base["report"]["created"])
      and base["report"]["created"][-2:] == ["release:Base@" + BASE_VERSION, "installed:base"], base["report"]["created"])
# Which of Base's tools are held is read from the core's source (pkg/tools.py held: mcp.py GENERIC and MCP_OFFER, toolsession.py
# fill_open and READ_OPS). The core has since learned $open and the reads, and offers only MCP_OFFER of its generic
# tools, so count, open_by_key, read_many, read_revision, rebuild, search and watch are written; four are still held.
BASE_WRITTEN = ["count", "learned_about", "open", "open_by_key", "read_many", "read_revision", "rebuild", "search", "watch"]
check("Base: the tools the core can run are written; the rest are held: the core could not run them as declared (G20)",
      [h["tool"] for h in base["report"]["held"]] == ["find", "merge", "walk", "whoami"]
      and sorted(k for k in base["report"]["created"] if k.startswith("tool:")) == ["tool:base/" + t for t in BASE_WRITTEN],
      base["report"].get("held"))
check("Landing: the last op lands the release's Setup on «all»", base["ops"][-1] == {
    "op": "link", "src": "00000000-0000-0000-0000-000000000001", "dst": brain.sid("setup:base/" + BASE_VERSION), "kind": 110}
      and base["report"]["landed"] == "setup:base/" + BASE_VERSION)
check("Landing: the Setup has a name and a numeric version, rising with the release",
      {k: v for k, v in json.loads(brain.read("setup:base/" + BASE_VERSION)["body"]).items() if k != "owns"} == {"kind": "Setup", "name": "Base", "version": BASE_NUMBER, "kinds": ["Installed", "ViewWords"], "tools": BASE_WRITTEN,
                                                              "holds": [brain.sid("collection:packages")]}
      and isinstance(json.loads(brain.read("setup:base/" + BASE_VERSION)["body"])["owns"], list))
check("Sample before Shell is refused", "Sample uses Shell %s, this brain has none" % SHELL_RANGE in (refusal(lambda: plan("sample", SOURCES("sample"),
                                                                                       brain, deps=SOURCES)) or ""))
install(brain, "shell")
sample = install(brain, "sample")
check("Sample: Story and its tool are created", {"type:Story", "tool:sample/propose_story"} <= set(sample["report"]["created"]))
check("a second install writes nothing", all(not plan(n, SOURCES(n), brain, deps=SOURCES)["ops"] for n in ("base", "shell", "sample")))

installed = body_of(brain, "installed:base")
installed_type = body_of(brain, "type:Installed")
check("Installed: Base itself is Installed, at its release", installed["kind"] == "Installed" and installed["release"] == "Base@" + BASE_VERSION)
check("Base declares no collection depth: it is a core setting (rule 4)", brain.read("declaration:base/%s/core.depth" % BASE_VERSION) is None)
check("Installed: the record the install writes fits Base's Installed Type", not fits(installed, installed_type), fits(installed, installed_type))
check("Installed: each package is filed in Packages",
      all((brain.sid("installed:" + n), brain.sid("collection:packages"), "in") in brain.links for n in ("base", "shell", "sample")))
check("Installed: Sample lists Stories, the Type it draws",
      body_of(brain, "installed:sample")["sidebar"] == [{"section": "Sample", "entries": [{"label": "Stories", "kind": "Story", "icon": "default"}]}])
# Waiting and Shared sit under the Spaces section since the sidebar sections came in (an entry's `under=`)
check("Installed: Base lists nothing; Shell lists the entries it declares: Waiting, Shared (hide_empty), Settings (last), all fixed",
      "sidebar" not in installed and body_of(brain, "installed:shell")["sidebar"] == [{"section": "Shell", "entries": [
          {"label": "Waiting", "reads": "waiting", "icon": "waiting", "fixed": True, "under": "spaces"},
          {"label": "Shared", "reads": "shared", "icon": "shared", "fixed": True, "under": "spaces", "hide_empty": True},
          {"label": "Settings", "reads": "settings", "icon": "settings", "fixed": True, "last": True}]}])
check("Packages: everyone may see it, so every panel finds the packages",
      ("00000000-0000-0000-0000-000000000001", brain.sid("collection:packages"), "see") in brain.links)
SHELL_VERSION = body_of(brain, "installed:shell")["version"]
check("release: it carries the files that are no record of their own, its held tools among them",
      set(body_of(brain, "release:Shell@" + SHELL_VERSION)["files"]) == {"package.py", "contracts/composition.v1/components.json",
                                                              "contracts/words.json", "contracts/icons.json", "contracts/colors.json", "ui/colors.css"}
      | {"ui/" + f for f in os.listdir(os.path.join(PACKAGES, "1_shell", "ui")) if f.endswith((".js", ".css", ".html"))}
      | {"ui/icons/" + f for f in os.listdir(os.path.join(PACKAGES, "1_shell", "ui", "icons"))}
      # a held tool's file rides here; the Shell's tools (move_pin, pin, set_theme, switch_group, unpin) act on the open
      # record, which the core now fills ($open), so none is held and each is a Tool node instead
      | {"tools/%s.json" % h["name"] for h in json.loads(compile_package(SOURCES, "shell")["release.json"])["held"]},
      body_of(brain, "release:Shell@" + SHELL_VERSION)["files"])

SERVED = json.loads(body_of(brain, "shell:paths")["content"])
import ast as _ast
AT = next((_ast.literal_eval(k.value) for n in _ast.parse(open(os.path.join(PACKAGES, "1_shell", "package.py")).read()).body
           if isinstance(n, _ast.Assign) and getattr(n.targets[0], "id", None) == "package" for k in n.value.keywords if k.arg == "serves"), "/panel/next")
BASE, HOSTKEY = AT.rstrip("/"), ("/index" if AT == "/" else AT)
check("serves: the Shell's install writes shell:paths, the host page at its declared address and /panel, every ui file under it",
      SERVED["/panel"] == SERVED[AT] == brain.sid("shell:file:" + HOSTKEY)
      and BASE + "/host.js" in SERVED and BASE + "/words.json" in SERVED and not any(p.startswith("/panel/next") for p in SERVED)
      and all(p in (AT, "/panel") or p.rsplit(".", 1)[-1] in ("js", "css", "svg", "json", "html") for p in SERVED))
check("serves: each served path is a ShellFile the install wrote, with the release's bytes and its address written in",
      all(body_of(brain, "shell:file:" + (HOSTKEY if p in (AT, "/panel") else p))["kind"] == "ShellFile" for p in SERVED)
      and body_of(brain, "shell:file:" + BASE + "/host.js")["content"]
      == open(os.path.join(PACKAGES, "1_shell", "ui", "host.js"), encoding="utf-8").read().replace("{/*shell-at*/}", BASE))
SHELL_SETUP = brain.sid("setup:shell/" + SHELL_VERSION)
DECL = body_of(brain, "declaration:shell/%s/web.shell" % SHELL_VERSION)
check("/panel: the Shell's Setup carries web.shell, the same map as shell:paths, and holds every ShellFile it names",
      DECL["kind"] == "GlobalDeclaration" and DECL["shape"] == "GlobalDeclaration/1" and DECL["key"] == "web.shell"
      and DECL["value"] == SERVED
      and (brain.sid("declaration:shell/%s/web.shell" % SHELL_VERSION), SHELL_SETUP, "in") in brain.links
      and set(SERVED.values()) <= set(body_of(brain, "setup:shell/" + SHELL_VERSION)["holds"]))


# ── What the compiler makes ────────────────────────────────────────────────────────────────────────────────────────────────

base_parts = compile_package(SOURCES, "base")
shell_parts = compile_package(SOURCES, "shell")
sample_parts = compile_package(SOURCES, "sample")
story = json.loads(sample_parts["types/Story.json"])

check("Type: the docstring is its about, and Named's fields come first", story["about"].startswith("A numbered record")
      and list(story["fields"])[:3] == ["name", "about", "sources"], list(story["fields"]))
check("Type: List(Said) compiles to Said's fields", story["fields"]["words"]["shape"] == [
    {"text": {"max": 1200, "required": True}, "on": {"max": 10, "required": True, "note": "the day it was said, YYYY-MM-DD"},
     "where": {"max": 120, "note": "the chat or meeting it was said in"}}], story["fields"]["words"])
check("Type: Access compiles to Base's audiences", story["access"] == {"see": "the group", "change": "the person"})
check("Type: strict is kept, abstract Named is no Type", story.get("strict") is True and "types/Named.json" not in base_parts)
check("View: the page and the read ride on the Type", "composition" in story and list(story["projections"]) == ["story_view"])
check("View: a page carries no Kit pin; the installed Shell draws it", "kit" not in story)
shell_declared = load("shell", SOURCES("shell")).components    # the Shell release's own Components, so a new one needs no edit here
check("Shell: its components are written out for the panel",
      json.loads(shell_parts["contracts/composition.v1/components.json"])["components"] == shell_declared
      and {"frame", "section", "kv", "board"} <= set(shell_declared),
      sorted(set(json.loads(shell_parts["contracts/composition.v1/components.json"])["components"]) ^ set(shell_declared)))
check("Base: the facts any record may carry", json.loads(base_parts["facts.json"]) == {"learned": {"shape": {
    "kind": {"values": ["learned"]}, "text": {"max": 2000, "required": True},
    "learned_from": {"max": 500, "required": True, "note": "the meeting, email thread or page it came from: its id or link"},
    "at": {"max": 40, "required": True, "note": "when it was said or written, ISO date or time"}}},
    "merged": {"shape": {
    "kind": {"values": ["merged"]}, "into": {"max": 40, "required": True, "note": "the id of the record it was merged into"}}},
    "substrate": {"shape": {
    "kind": {"values": ["substrate"]}, "stage": {"values": ["substrate", "elaborated", "marked for deletion"], "required": True},
    "why": {"many": True, "max": 300, "note": "why it is at this stage: what does not fit, what superseded it"}}, "written_by": "install"}})
manifest = json.loads(sample_parts["release.json"])
check("release.json: every part's hash", {p["path"] for p in manifest["parts"]} == set(sample_parts) - {"release.json"})


# ── Tools ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def tool(parts, name):
    return json.loads(parts["tools/%s.json" % name])


rebuild, open_tool = tool(base_parts, "rebuild"), tool(base_parts, "open")
# merge, not rebuild, is the held example now: rebuild is written since the core fills $open, so it has a seed and a Setup line
merge_tool = tool(base_parts, "merge")
check("Base: its tools are Tool nodes carried in the release, in no Setup while held", rebuild["kind"] == merge_tool["kind"] == "Tool"
      and "tools/merge.json.seed.json" not in base_parts and "tools/rebuild.json.seed.json" in base_parts and json.loads(base_parts["setup.json"])["tools"] == BASE_WRITTEN
      and {h["name"]: h["why"] for h in json.loads(base_parts["release.json"])["held"]} == {
          "find": ["the core offers its own find in its place"],
          "merge": ["the core takes no like_open yet"],
          "walk": ["the core offers its own walk in its place"],
          "whoami": ["the core offers its own whoami in its place"]})
find_tool, watch_tool, many_tool, key_tool = (tool(base_parts, n) for n in ("find", "watch", "read_many", "open_by_key"))
check("Base: find compiles to one find step, its inputs optional, lim fixed at 50 by the author (O1)",
      find_tool["calls"] == [{"op": "find", "kind": {"$in": "kind"}, "q": {"$in": "words"}, "where": {"$in": "where"},
                              "cursor": {"$in": "cursor"}, "lim": 50}] and find_tool["input_schema"]["required"] == [], find_tool)
check("Base: watch is one stream step, the only one, waiting 25 s (O2)",
      watch_tool["calls"] == [{"op": "stream", "nodes": {"$in": "record_ids"}, "cursor": {"$in": "cursor"}, "wait": 25}], watch_tool)
check("Base: read_many takes a list of ids; open_by_key reads a key, in a space when given, and opens what it reads",
      many_tool["calls"] == [{"op": "get_many", "ids": {"$in": "record_ids"}}] and many_tool["input_schema"]["properties"]["record_ids"]["type"] == "array"
      and key_tool["calls"] == [{"op": "get", "key": {"$in": "key"}, "space": {"$in": "space"}}] and key_tool.get("opens") is True, (many_tool, key_tool))
check("Base: read_revision's rev is an integer input", tool(base_parts, "read_revision")["input_schema"]["properties"]["rev"] == {
      "type": "integer", "description": "the revision to read", "minimum": 1}, tool(base_parts, "read_revision")["input_schema"])
check("Base: Rebuild is offered on any record that is substrate", rebuild["on"] == "Node"
      and rebuild["when"] == {"all": [{"path": "record.facts.substrate.stage", "op": "eq", "value": "substrate"}]}, rebuild)
check("Base: Rebuild creates, links the new record to the open one, and opens it",
      [c["op"] for c in rebuild["calls"]] == ["node", "link"] and rebuild["calls"][1]["dst"] == {"$open": "id"} and rebuild.get("opens"))
check("Base: Rebuild needs no change right on the substrate record", "needs_change" not in rebuild)
check("Base: Open reads the record and opens it, whatever is open",
      open_tool["calls"] == [{"op": "get", "id": {"$in": "record_id"}}] and open_tool.get("opens") and "on" not in open_tool, open_tool)
check("Base: Whoami and Search are offered whatever is open", all("on" not in tool(base_parts, t) for t in ("whoami", "search")))
check("Sample: ProposeStory names the Type it serves as on", tool(sample_parts, "propose_story")["on"] == "Story")

check("Tool: erase is refused", refused_calls([{"op": "erase", "id": {"$in": "x"}}], {"x"}) == ["step 0: erase"])
check("Tool: a see link is refused", refused_calls([{"op": "link", "src": "a", "dst": "b", "kind": "see"}], set()) == ["step 0: a see link"])
check("Tool: an $in naming no input is refused", refused_calls([{"op": "node", "body": {"$in": "nope"}}], set()) == ["$in 'nope' names no input"])
check("Tool: an unlink of a right is refused", refused_calls([{"op": "unlink", "src": "a", "dst": "b", "kind": "change"}], set()) == ["step 0: a change link"])
pin, unpin = tool(shell_parts, "pin"), tool(shell_parts, "unpin")
check("Tool: do.unlink ends a link of a LinkKind Base declares, by its code",
      unpin["calls"] == [{"op": "unlink", "src": {"$open": "id"}, "dst": {"$in": "page"}, "kind": 133}], unpin["calls"])
check("Tool: ending a link from the open record needs the right to change it, as adding one does",
      unpin.get("needs_change") is True and pin.get("needs_change") is True)
check("Tool: do.unlink of a class that is no LinkKind is refused", "not a LinkKind" in (refusal(lambda: compile_package(
    edited("shell", (b"from base import In", b"from base import In, ThePerson"), (b"do.unlink(In,", b"do.unlink(ThePerson,")),
    "shell")) or ""))


def tool_refusal(source):
    return refusal(lambda: read_tool(ast.parse(source).body[0], "t")) or ""


check("Tool: reading and writing in one tool is refused",
      "either reads or writes" in tool_refusal('class T(Tool):\n    """d"""\n    steps = [do.whoami(), do.create(as_="n", body={})]'))
check("Tool: do.edit on a record named by an input is allowed",
      tool_refusal('class T(Tool):\n    """d"""\n    x = Ref(Node, required=True)\n    steps = [do.edit(on=arg.x, set={})]') == "")
check("Tool: an input filled into a step must be required (the core refuses a call without it)",
      refused_calls([{"op": "node", "body": {"$in": "x"}}], {"x"}, []) != [])
check("Tool: when without on is refused",
      "names one" in tool_refusal('class T(Tool):\n    """d"""\n    when = [it.state == "a"]\n    steps = [do.whoami()]'))
check("Tool: a tool with no docstring is refused", "docstring" in tool_refusal('class T(Tool):\n    steps = [do.whoami()]'))


# ── What is refused ────────────────────────────────────────────────────────────────────────────────────────────────────────

POLICY_ACCESS = b"    access = Access(see=TheGroup, change=ThePerson)"
IMPORTS = b"from pkg import Field,"
REFUSED = [
    ("code at the top level", [(b"package = Package(", b"import os\nos.system('x')\npackage = Package(")], "imports, classes"),
    ("import *", [(b"from base import", b"from pkg import *\nfrom base import")], "never `import *`"),
    ("a word used but not imported", [(b"Field, Shape, List,", b"Field, List,")], "without importing"),
    ("a computed argument", [(b"max=1200", b"max=600*2")], "only literals"),
    ("a word pkg does not have", [(IMPORTS, b"from pkg import Lifecycle, Field,")], "pkg has no Lifecycle"),
    ("a wider max than its base", [(b"    name = Field(max=80, required=True", b"    name = Field(max=200, required=True")], "loosens"),
    ("Ref to a Shape", [(b"    refines = Field(max=8,", b"    sub = Ref(Said)\n    refines = Field(max=8,"),
                        (IMPORTS, b"from pkg import Ref, Field,")], "Ref takes a Type"),
    ("List of a Type", [(b"    done = List(Done,", b"    done = List(Story,")], "List takes a Shape"),
    ("a class nobody declares", [(b"    done = List(Done,", b"    done = List(Dune,")], "no class Dune"),
    ("change wider than see", [(POLICY_ACCESS, b"    access = Access(see=ThePerson, change=TheGroup)")], "wider audience change"),
    ("change by an audience that may only see", [(POLICY_ACCESS, b"    access = Access(see=Everyone, change=Everyone)"),
                                                 (b"from base import Named,", b"from base import Everyone, Named,")], "never change"),
    ("access naming no Audience", [(POLICY_ACCESS, b"    access = Access(see=Said, change=ThePerson)")], "no Audience"),
    ("a Meta key the language has not", [(b"        strict = True", b"        strict = True\n        page = 'x'")], "Meta holds"),
    ("a View in a package that does not use Shell", [(b', "Shell": "%s"' % SHELL_RANGE.encode(), b"")], "add Shell"),
    ("a View on Node", [(b"    on = Story\n    rules", b"    on = Node\n    rules"), (IMPORTS, b"from pkg import Node, Field,")],
     "no app draws substrate"),
    ("a vocabulary class outside Base", [(b"class Said(Shape):", b"class Likes(LinkKind):\n    code = 140\n\n\nclass Said(Shape):"),
                                         (IMPORTS, b"from pkg import LinkKind, Field,")], "declared in Base only"),
]
for name, changes, why in REFUSED:
    message = refusal(lambda: compile_package(edited("sample", *changes), "sample")) or ""
    check("refused: " + name, why in message, message or "compiled")

def hiding(count):
    """Sample with an Entry whose view.hide lists count values: the Shell reads that list as one all-list of count conditions"""
    among = ", ".join('"v%d"' % i for i in range(count)).encode()
    return edited("sample", (IMPORTS, b"from pkg import Entry, Field,"), (b"\n\npackage = Package(", b'\n\nclass StoriesEntry(Entry):\n'
                  b'    label = "Stories"\n    kind = Story\n    view = {"hide": {"field": "state", "among": [' + among + b']}}\n\n\npackage = Package('))


check("refused: a view.hide of 17 values, one more than the core takes (core/api/automations.py:198)",
      refusal(lambda: compile_package(hiding(17), "sample")) == "Sample.StoriesEntry: view.hide has 17 values; the core takes at most 16 conditions",
      refusal(lambda: compile_package(hiding(17), "sample")) or "compiled")
check("a view.hide of 16 values builds", refusal(lambda: compile_package(hiding(16), "sample")) is None,
      refusal(lambda: compile_package(hiding(16), "sample")))

read_from = lambda value: edited("sample", (b"        strict = True", b"        strict = True\n        read_from = " + value))
check("Meta read_from reaches the Type record",
      json.loads(compile_package(read_from(b'"vexa-accounts"'), "sample")["types/Story.json"]).get("read_from") == "vexa-accounts")
check("refused: a read_from that is no source name", "read_from is a source" in (refusal(lambda: compile_package(read_from(b'"Vexa Accounts"'), "sample")) or ""))

stray = lambda folder: dict(SOURCES(folder), **({"tools/evil.py": b"x"} if folder == "sample" else {}))
check("refused: a file the package does not name", "does not name" in (refusal(lambda: compile_package(stray, "sample")) or ""))
other = edited("sample", (b"max=1200", b"max=1100"))
stamp = plan("sample", other("sample"), brain, deps=other)
check("stamped at install: the same version line with other contents installs one patch on",
      stamp["report"]["version"] == "1.0.1" and stamp["ops"], stamp["report"]["version"])
older = edited("sample", (b'"Sample", "1.0.0"', b'"Sample", "0.9.0"'))
again_older = plan("sample", older("sample"), brain, deps=older)
check("stamped at install: a version line below the installed one, same contents, is the installed release; nothing written",
      again_older["report"]["version"] == "1.0.0" and not again_older["ops"], (again_older["report"]["version"], len(again_older["ops"])))
above = edited("sample", (b'"Sample", "1.0.0"', b'"Sample", "1.2.0"'), (b"max=1200", b"max=1100"))
check("stamped at install: a declared version above the installed one is kept",
      plan("sample", above("sample"), brain, deps=above)["report"]["version"] == "1.2.0")


# ── The data policy: misfits ────────────────────────────────────────────────────────────────────────────────────────

FITS = {"kind": "Story", "number": "P1", "name": "n", "state": "ruled", "words": [{"text": "t", "on": "2026-12-07"}], "rules": ["r"]}
OLD = {"kind": "Story", "name": "old", "rule": "r"}


def brain_with_stories(*bodies):
    fake = FakeBrain()
    install(fake, "base")
    install(fake, "shell")
    ids = [fake.add("story:%d" % i, body, changed_by="someone") for i, body in enumerate(bodies)]
    return fake, ids


fake, (good, bad, _) = brain_with_stories(FITS, OLD, dict(FITS, number="P2"))
message = refusal(lambda: install(fake, "sample")) or ""
check("1 of 3 records not fitting is past the gate, so the install is refused", "1 of 3" in message, message)

fake.facts[bad] = [{"body": {"kind": "substrate", "stage": "marked for deletion"}, "source": "t", "by": fake.caller}]
counted = install(fake, "sample")["report"]["compatibility"]["Story"]
check("a record marked for deletion no longer counts", counted["nodes"] == 2 and counted["misfit"] == 0, counted)

fake, (good, bad) = brain_with_stories(FITS, OLD)
fake.facts[bad] = [{"body": {"kind": "substrate", "stage": "marked for deletion"}, "source": "an agent", "by": "agent-x"}]
check("a substrate fact not written by the install counts for nothing",
      "1 of 2" in (refusal(lambda: install(fake, "sample")) or ""))

fake, (good, bad) = brain_with_stories(FITS, OLD)
result = install(fake, "sample", accept_misfits=("Story",))
facts = [op for op in result["ops"] if op["op"] == "fact" and op["node"] == bad]
check("on approval the misfit gets a substrate fact, with why",
      len(facts) == 1 and facts[0]["body"]["stage"] == "substrate" and facts[0]["body"]["why"], facts)
check("and its change grant is taken away", ("someone", bad, "change") not in fake.links)
check("the fitting record is left alone", ("someone", good, "change") in fake.links and good not in fake.facts)
check("the report names it", result["report"].get("made_substrate") == [{"node": bad, "kind": "Story"}])
again = plan("sample", SOURCES("sample"), fake, deps=SOURCES, accept_misfits=("Story",))
check("a second install marks nothing again", not again["report"].get("made_substrate") and not again["ops"], again["ops"][:2])

substrate_shape = json.loads(base_parts["facts.json"])["substrate"]["shape"]
written = [f["body"] for f in fake.facts[bad] if f.get("by") == fake.caller]
not_fitting = [w for body in written for w in _shaped("substrate", {k: v for k, v in body.items() if k != "kind"},
                                                      {k: v for k, v in substrate_shape.items() if k != "kind"})]
check("the substrate fact the install writes fits Base's Substrate", written and not not_fitting, not_fitting)


# ── The data policy: records no Type owns ───────────────────────────────────────────────────────────────────────────

unowned = FakeBrain()
orphans = [unowned.add("orphan:%d" % i, {"kind": "Orphan", "name": "o"}) for i in range(3)]
unowned.links.add(("someone", orphans[0], "change"))
unowned.add("person:1", {"kind": "Person", "name": "p"})
unowned.add("story:1", FITS)
result = install(unowned, "base")
check("Unowned: no brain-wide count runs; nothing is counted until a kind is accepted", "unowned" not in result["report"], result["report"].get("unowned"))
check("Unowned: the core's own kinds are never unowned", "Person" not in result["report"].get("unowned", {}))
check("Unowned: nothing is made substrate without approval", not any(unowned.facts.get(i) for i in orphans))
install(unowned, "shell")
result = install(unowned, "sample")
check("Unowned: a kind a newly installed Type declares is owned", "Story" not in result["report"].get("unowned", {}))
install(unowned, "base", accept_misfits=("Orphan",))
check("Unowned: on approval every record of the kind is made substrate, with why", all(
    unowned.facts.get(i) and unowned.facts[i][-1]["body"] == {"kind": "substrate", "stage": "substrate",
                                                               "why": ["no installed Type declares Orphan"]} for i in orphans))
check("Unowned: and its change grants are taken away", ("someone", orphans[0], "change") not in unowned.links)
again = plan("base", SOURCES("base"), unowned, deps=SOURCES, accept_misfits=("Orphan",))
check("Unowned: a record already substrate is not marked again", not any(op["op"] == "fact" for op in again["ops"]))


# ── The data policy: substrate moves along, one stage per install ─────────────────────────────────────────────────

SUPERSEDES, ABOUT = 113, 103          # Base's link kinds


def stages(brain, record_id):
    return [f["body"]["stage"] for f in brain.facts.get(record_id, []) if f["body"].get("kind") == "substrate"]


fake, (good, old) = brain_with_stories(FITS, OLD)
install(fake, "sample", accept_misfits=("Story",))
check("Advance: a misfit nobody rebuilt stays substrate", stages(fake, old) == ["substrate"]
      and not plan("sample", SOURCES("sample"), fake, deps=SOURCES)["ops"])
check("Advance: a record already substrate no longer counts toward the gate",
      plan("sample", SOURCES("sample"), fake, deps=SOURCES)["report"]["compatibility"]["Story"]["nodes"] == 1)

forged = fake.add("policy:forged", OLD)
fake.facts[forged] = [{"body": {"kind": "substrate", "stage": "substrate"}, "source": "t", "by": fake.caller}]
fake.links.add((forged, old, SUPERSEDES))
install(fake, "sample")
check("Advance: a successor that is itself substrate does not count", stages(fake, old) == ["substrate"])

rebuilt = fake.add("policy:rebuilt", dict(FITS, number="P3"))          # what Base's Rebuild tool writes: a new record ...
fake.links.add((rebuilt, old, SUPERSEDES))                              # ... that supersedes the old one
fake.links.add((good, old, ABOUT))                                      # and a record that still points at the old one
result = install(fake, "sample")
check("Advance: a live record supersedes it, so it is elaborated", stages(fake, old) == ["substrate", "elaborated"]
      and result["report"].get("elaborated") == [old], stages(fake, old))
check("Advance: and says by what", fake.facts[old][-1]["body"]["why"] == ["superseded by " + rebuilt])
check("Advance: one stage per install: not marked in the same install", "marked for deletion" not in stages(fake, old))

result = install(fake, "sample")
check("Advance: still linked to by another record, so not marked", stages(fake, old) == ["substrate", "elaborated"]
      and result["report"].get("still_read") == [{"node": old, "by": [good]}], result["report"].get("still_read"))

fake.links.discard((good, old, ABOUT))
result = install(fake, "sample")
check("Advance: nothing but its successors links to it, so it is marked for deletion",
      stages(fake, old) == ["substrate", "elaborated", "marked for deletion"] and result["report"].get("marked_for_deletion") == [old])
check("Advance: the record itself is never edited or erased", fake.records[old]["rev"] == 1 and old in fake.records)
check("Advance: once marked, nothing more is written", not plan("sample", SOURCES("sample"), fake, deps=SOURCES)["ops"])

written = [f["body"] for f in fake.facts[old]]
not_fitting = [w for body in written for w in _shaped("substrate", {k: v for k, v in body.items() if k != "kind"},
                                                      {k: v for k, v in substrate_shape.items() if k != "kind"})]
check("Advance: every stage's fact fits Base's Substrate", not not_fitting, not_fitting)

orphan_brain = FakeBrain()
orphan = orphan_brain.add("orphan:1", {"kind": "Orphan", "name": "o"})
install(orphan_brain, "base", accept_misfits=("Orphan",))
successor = orphan_brain.add("rebuilt:1", {"kind": "Installed", "package": "x", "release": "x@1", "version": "1", "digest": "d"})
orphan_brain.links.add((successor, orphan, SUPERSEDES))
install(orphan_brain, "base", accept_misfits=("Orphan",))
check("Advance: an approved unowned record moves along the same way", stages(orphan_brain, orphan) == ["substrate", "elaborated"])


# ── Navigation: each folder's number is its layer ────────────────────────────────────────────────────────────────────────

# Held for the folder move: these folders are named one layer off what they use. Each is printed as known, not
# failed (2_calendar joined when Calendar 1.1.0 on main came to use Calls); a folder not listed here fails, and so does a listed one that is fixed or moves again, so the list only shrinks.
LAYERS_ROW_75 = ["2_calendar: layer 4, so its folder is 4_calendar", "2_meetings: layer 4, so its folder is 4_meetings", "3_email: layer 4, so its folder is 4_email",
                 "4_plan: layer 3, so its folder is 3_plan"]
WRONG = layers(PACKAGES, SAMPLES)
for w in sorted(set(WRONG) & set(LAYERS_ROW_75)):
    print("known", w, "· held for the folder move")
check("Layers: every folder's number is its layer: one more than the highest it uses (but the row-75 folders)",
      sorted(WRONG) == sorted(LAYERS_ROW_75), {"new": sorted(set(WRONG) - set(LAYERS_ROW_75)), "fixed or moved: take it off": sorted(set(LAYERS_ROW_75) - set(WRONG))})
ON_DISK = sorted(d for root in (PACKAGES, SAMPLES) for d in os.listdir(root) if os.path.isfile(os.path.join(root, d, "package.py")))
check("Layers: every package folder on disk is read, Base 0 and Shell and Feed 1 among them",
      sorted(os.path.basename(f) for f in folders(PACKAGES, SAMPLES).values()) == ON_DISK
      and {"0_base", "1_feed", "1_shell", "2_sample"} <= set(ON_DISK), ON_DISK)


# ── Open: what is published names no person, and nothing outside it ─────────────────────────────────────────────────────────

# Two word checks went here, from when brain/ was the open half beside a folder that was not: no file of pkg or the
# packages said the person's role (f-o-u-n-d-e-r), and none said p-r-i-v-a-t-e, that folder's name. Neither boundary exists here:
# this repository is private whole, nothing publishes brain/pkg or brain/packages apart, and there is no such folder. The word is
# now a product word too (People's PrivateNote, a source's private tier, Calls' private brief), so it could not name the folder.
# They are dropped; the rule that still holds, an open package uses only open packages, is the check below.
OPEN_PACKAGES = folders(PACKAGES)
outside = {name: [u for u in load(name, SOURCES(name)).line.get("uses") or {} if u.lower() not in OPEN_PACKAGES]
           for name in OPEN_PACKAGES}
check("an open package uses only open packages", not any(outside.values()), outside)


from pkg import census
check("a record with no kind is never unowned", census.unowned_counts({None: 3, "Card": 2}, set()) == {"Card": 2})


# ──: what a read tool may not say, refused when the package is read ─────────────────────────────────────────────
from pkg.load import Refused
from pkg.tools import read_tool


def tool_refused(source):
    try:
        read_tool(ast.parse(source).body[0], "t")
    except Refused as refused:
        return str(refused)
    return None


for label, steps, says in [
    ("a stream with another step", "[do.stream(wait=5), do.whoami()]", "only step of its tool"),
    ("a get with id and key", "[do.get(id=arg.x, key=arg.x)]", "one of them"),
    ("a get_many with ids and keys", "[do.get_many(ids=arg.x, keys=arg.x)]", "one of them"),
    ("of without a key", "[do.get(id=arg.x, of=\"operator\")]", "go with a key"),
    ("find with lim 101", "[do.find(lim=101)]", "1 to 100"),
    ("stream waiting 26 s", "[do.stream(wait=26)]", "0 to 25"),
    ("find in a tool that writes", "[do.find(kind=arg.x), do.fact(on=arg.x, body={})]", "reads or writes"),
]:
    why = tool_refused('class T(Tool):\n    """t"""\n    x = Field(max=10, required=True)\n    steps = %s\n' % steps)
    check("refused when read (O1/O2): " + label, why is not None and says in why, why)


# ── Automations: filed in their release's Setup, moved on upgrade (S4: the worker runs what a live Setup holds) ───────────────

feed_brain = FakeBrain()
for n in ("base", "shell"):
    install(feed_brain, n)
FEED_VERSION = load("feed", SOURCES("feed")).line["version"]
feed_setup = feed_brain.sid("setup:feed/" + FEED_VERSION)
feed_automations = sorted(k for k in plan("feed", SOURCES("feed"), feed_brain, deps=SOURCES)["report"]["created"]
                          if k.startswith("automation:"))
feed = install(feed_brain, "feed")
node_order = [op["key"] for op in feed["ops"] if op["op"] == "node"]
check("Automations: a first install files each in its release's Setup, written after the Setup", len(feed_automations) == 2 and all(
    {"op": "link", "src": feed_brain.sid(k), "dst": feed_setup, "kind": "in"} in feed["ops"]
    and node_order.index("setup:feed/" + FEED_VERSION) < node_order.index(k) for k in feed_automations), feed_automations)
check("Automations: the Setup lands after they are filed in it",
      feed["ops"][-1] == {"op": "link", "src": EVERYONE_ID, "dst": feed_setup, "kind": 110})

for k in feed_automations:                     # as installed before this change: in no Setup
    feed_brain.links.discard((feed_brain.sid(k), feed_setup, "in"))
again = plan("feed", SOURCES("feed"), feed_brain, deps=SOURCES)
check("Automations: a reinstall files the ones already there, and writes nothing else",
      sorted(again["ops"], key=json.dumps) == sorted(({"op": "link", "src": feed_brain.sid(k), "dst": feed_setup, "kind": "in"}
                                                      for k in feed_automations), key=json.dumps), again["ops"])
feed_brain.apply(again["ops"])

NEXT_VERSION = FEED_VERSION.rsplit(".", 1)[0] + "." + str(int(FEED_VERSION.rsplit(".", 1)[1]) + 1)
def bumped(folder):
    """Feed one patch on: the same package, a newer release"""
    files = SOURCES(folder)
    if folder != "feed":
        return files
    source = files["package.py"]
    text = source.decode() if isinstance(source, bytes) else source
    old = '"Feed", "%s"' % FEED_VERSION
    assert old in text, old
    return dict(files, **{"package.py": text.replace(old, '"Feed", "%s"' % NEXT_VERSION, 1).encode()})



upgrade = install(feed_brain, "feed", bumped)
next_setup = feed_brain.sid("setup:feed/" + NEXT_VERSION)
check("Automations: an upgrade moves each to the new Setup: filed there, taken out of the old",
      all((feed_brain.sid(k), next_setup, "in") in feed_brain.links and (feed_brain.sid(k), feed_setup, "in") not in feed_brain.links
          for k in feed_automations) and sorted(upgrade["report"].get("moved_automations", [])) == feed_automations,
      upgrade["report"].get("moved_automations"))
check("Automations: after the upgrade, a second install writes nothing", not plan("feed", bumped("feed"), feed_brain, deps=bumped)["ops"])

sys.exit(1 if failures else 0)
