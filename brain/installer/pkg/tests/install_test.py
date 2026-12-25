"""python3 installer/pkg/tests/install_test.py · Base, Shell and Sample, from their folders to what a brain then holds, on the stand-in
brain (doubles/releases.py); then everything the compiler must refuse.
"""
import ast
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import FULL as PACKAGES, SAMPLES, used_range

from pkg.compiler import compile_package
from pkg.disk import folders, from_disk, layers
from pkg.load import Refused, load
from pkg.tools import read_tool, refused_calls
from in_memory import brain_with, changed, look, put

SOURCES = from_disk(PACKAGES, SAMPLES)
SHELL_RANGE = used_range("sample", "Shell", PACKAGES)   # the range Sample's package.py declares, never typed here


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


def body_of(brain, key):
    return brain.read(key)


# ── Installing Base, Shell and Sample ──────────────────────────────────────────────────────────────────────────────────

BASE_VERSION = load("base", SOURCES("base")).line["version"]
BASE_NUMBER = (lambda major, minor, patch: major * 10000 + minor * 100 + patch)(*map(int, BASE_VERSION.split(".")))
brain = brain_with()
base = changed(put(brain, SOURCES, "base"))
base_release = json.loads(compile_package(SOURCES, "base")["release.json"])
check("Base: its Type, Kind, Setup and collection are new, then its release and Installed record",
      {"type:Installed", "kind:Installed", "setup:base/" + BASE_VERSION, "collection:packages"} <= set(base)
      and list(base)[-2:] == ["release:Base@" + BASE_VERSION, "installed:base"], base)
# The core offers its own find, walk and whoami in place of a package's, and the installer writes no like_open tool, which merge is:
# those four ride in
# the release and are not offered.
BASE_WRITTEN = ["count", "learned_about", "open", "open_by_key", "read_many", "read_revision", "rebuild", "search", "watch"]
check("Base: the tools the core can run are written; the rest are held",
      [h["name"] for h in base_release["held"]] == ["find", "merge", "walk", "whoami"]
      and sorted(k for k in base if k.startswith("tool:")) == ["tool:base/" + t for t in BASE_WRITTEN], base_release["held"])
check("Setup: it has a name and a numeric version, rising with the release",
      {k: v for k, v in body_of(brain, "setup:base/" + BASE_VERSION).items() if k != "owns"} == {"kind": "Setup", "name": "Base", "version": BASE_NUMBER, "kinds": ["Installed", "ViewWords"], "tools": BASE_WRITTEN,
                                                              "holds": [brain.sid("collection:packages")]}
      and isinstance(body_of(brain, "setup:base/" + BASE_VERSION)["owns"], list), body_of(brain, "setup:base/" + BASE_VERSION))
check("Sample before Shell is refused", refusal(lambda: look(brain, SOURCES, "sample")) == "Sample uses Shell %s, this brain has none" % SHELL_RANGE)
put(brain, SOURCES, "shell")
sample = changed(put(brain, SOURCES, "sample"))
check("Sample: Story and its tool are new", {"type:Story", "tool:sample/propose_story"} <= set(sample))
check("a second install changes nothing", not changed(look(brain, SOURCES, "base", "shell", "sample")[1]))

installed = body_of(brain, "installed:base")
check("Installed: Base itself is Installed, at its release", installed["kind"] == "Installed" and installed["release"] == "Base@" + BASE_VERSION)
check("Base declares no collection depth: it is a core setting", brain.read("declaration:base/%s/core.depth" % BASE_VERSION) is None)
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
                                                              "contracts/words.json", "contracts/icons.json", "contracts/colors.json", "ui/colors.css",
                                                              "view.catalog.json"}
      | {"ui/" + f for f in os.listdir(os.path.join(PACKAGES, "1_shell", "ui")) if f.endswith((".js", ".css", ".html"))}
      | {"ui/icons/" + f for f in os.listdir(os.path.join(PACKAGES, "1_shell", "ui", "icons")) if f.endswith(".svg")}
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
    "learned_from": {"max": 500, "required": True, "note": "the meeting, thread or page it came from: its id or link"},
    "at": {"max": 40, "required": True, "note": "when it was said, as an ISO date or time"}}},
    "merged": {"shape": {
    "kind": {"values": ["merged"]}, "into": {"max": 40, "required": True, "note": "the id of the record it was merged into"}}},
    "substrate": {"shape": {
    "kind": {"values": ["substrate"]}, "stage": {"values": ["substrate", "elaborated", "marked for deletion"], "required": True},
    "why": {"many": True, "max": 300, "note": "what does not fit, or what superseded it"}}, "written_by": "install"}})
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
          "merge": ["the installer writes no like_open tool yet; the core takes one only once every replica runs schema step 51 or later"],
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


check("refused: a view.hide of 17 values, one more than the core takes (core/api/language/when.py)",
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


def version_of(sources):
    """(the version Sample would come into force as, whether anything would change)"""
    (change,), answer = look(brain, sources, "sample")
    return change.version, bool(answer.changes)


check("stamped at install: the same version line with other contents installs one patch on", version_of(other) == ("1.0.1", True), version_of(other))
older = edited("sample", (b'"Sample", "1.0.0"', b'"Sample", "0.9.0"'))
check("stamped at install: a version line below the installed one, same contents, is the installed release; nothing changes",
      version_of(older) == ("1.0.0", False), version_of(older))
above = edited("sample", (b'"Sample", "1.0.0"', b'"Sample", "1.2.0"'), (b"max=1200", b"max=1100"))
check("stamped at install: a declared version above the installed one is kept", version_of(above) == ("1.2.0", True), version_of(above))


# ── Navigation: each folder's number is its layer ────────────────────────────────────────────────────────────────────────

WRONG = layers(PACKAGES, SAMPLES)
check("Layers: every folder's number is its layer: one more than the highest it uses", not WRONG, WRONG)
ON_DISK = sorted(d for root in (PACKAGES, SAMPLES) for d in os.listdir(root) if os.path.isfile(os.path.join(root, d, "package.py")))
check("Layers: every package folder on disk is read, Base 0 and Shell and Feed 1 among them",
      sorted(os.path.basename(f) for f in folders(PACKAGES, SAMPLES).values()) == ON_DISK
      and {"0_base", "feed", "1_shell", "sample"} <= set(ON_DISK), ON_DISK)


# ── a package of the folder uses only packages of the folder ─────────────────────────────────────────────────────────

OPEN_PACKAGES = folders(PACKAGES)
outside = {name: [u for u in load(name, SOURCES(name)).line.get("uses") or {} if u.lower() not in OPEN_PACKAGES]
           for name in OPEN_PACKAGES}
check("a package of the folder uses only packages of the folder", not any(outside.values()), outside)


# ── What a read tool may not say, refused when the package is read ─────────────────────────────────────────────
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
    check("refused when read: " + label, why is not None and says in why, why)


sys.exit(1 if failures else 0)
