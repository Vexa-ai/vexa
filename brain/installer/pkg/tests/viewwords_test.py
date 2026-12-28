"""python3 installer/pkg/tests/viewwords_test.py · Seeded and ViewWords (Packages' musts 2 and 4): a package seeds a ViewWords into
its own Collection, `on` compiles to the key of a Type a package it uses declares, pkg stamps package and layer (the Shell's merge
order), and anything but words and the Waits only / not_on is refused at compile."""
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

OWNER = '''"""Owner · a test package: one Type, Thing, drawn by the Shell."""
from pkg import Node, Field, Collection, Package
class Thing(Node):
    """A thing."""
    name = Field(max=80)
class Things(Collection): pass
package = Package("Owner", "1.0.0", uses={"Base": "^1.1", "Shell": "''' + tree_range("shell", PACKAGES) + '''"})
'''
OTHER = '''"""Other · a test package nobody here uses: one Type, Gadget."""
from pkg import Node, Field, Package
class Gadget(Node):
    """A gadget."""
    name = Field(max=80)
package = Package("Other", "1.0.0", uses={"Base": "^1.1"})
'''
MID = '''"""Mid · a test package over Owner, with nothing of its own but a Collection."""
from pkg import Collection, Package
class MidThings(Collection): pass
package = Package("Mid", "1.0.0", uses={"Owner": "^1.0"})
'''
BODY = {"on": "Thing", "role": "name",
        "tree": {"on": "boss", "waits_title": "Waiting on the boss", "inbox": "hub", "inbox_facts": "queued|dequeued|bottleneck|board"},
        "page": {"frame": {"chip_on": "boss"},
                 "sections": {"Waiting on you": {"title": "Waiting on the boss", "line": "Ask in a batch.", "waits": {"only": "boss"}},
                              "Answered": {"waits": {"only": "boss"}}}},
        "layers": {"top": [{"shape": "band", "words": "Now|On|you|blocks|Next", "facts": {"top": "tally.first|first", "rest": "tally.rest"}},
                           {"shape": "checks", "words": "Goal|Check", "facts": {"items": "dod", "marks": "met_by", "seen": "seen"}, "by": "who"}],
                   "mid": [{"shape": "text", "words": "Idea", "facts": {"text": "idea"}},
                           {"shape": "list", "words": "Open", "facts": {"items": "obstacle", "closed": "closed"}},
                           {"shape": "checks", "words": "Shared", "facts": {"items": "dod", "marks": "met_by"}, "shares": "on"}],
                   "low": {"shape": "list", "words": "Links", "facts": {"items": "ref"}, "labels": "branch|pr|result"}}}
def words_pkg(body, uses='{"Base": "^1.1", "Owner": "^1.0"}', inside="OurWords"):
    return ('''"""Words · a test package: its own words for Owner's Thing, seeded where only its group sees them."""
from pkg import Collection, Seeded, Package
from base import ViewWords
class OurWords(Collection): pass
class ThingWords(Seeded):
    """Our words for a Thing."""
    kind = ViewWords
    inside = %s
    body = %r
package = Package("Words", "1.0.0", uses=%s)
''' % (inside, body, uses))

disk = from_disk(PACKAGES, SAMPLES)
def files(words_src):
    extra = {"owner": {"package.py": OWNER.encode()}, "other": {"package.py": OTHER.encode()}, "mid": {"package.py": MID.encode()}, "words": {"package.py": words_src.encode()}}
    return lambda d: extra.get(d) or disk(d)
def compiled(body, **kw):
    return compile_package(files(words_pkg(body, **kw)), "words")
def refused(body, **kw):
    try: compiled(body, **kw); return None
    except Refused as e: return str(e)

# ── it compiles: filed in its own Collection, granted to no one, on the Type's key, stamped with package and layer ─────
parts = compiled(BODY)
rec, sd = json.loads(parts["records/thing-words.json"]), json.loads(parts["records/thing-words.json.seed.json"])
check("seeded: a ViewWords record, granted to no one, filed in the package's own Collection",
      rec["kind"] == "ViewWords" and sd["see"] == [] and sd["in"] == ["@seed:collection:words/our-words"], (rec, sd))
check("must 2: on compiles to the Type's key", rec["on"] == "type:Thing", rec["on"])
check("must 3: pkg stamps the package and its layer (Owner 2 over Shell 1, so Words 3)", rec["package"] == "Words" and rec["layer"] == 3, rec)
deep = json.loads(compiled(BODY, uses='{"Base": "^1.1", "Mid": "^1.0"}')["records/thing-words.json"])
check("must 2: a Type through a dependency (Words uses Mid, Mid uses Owner) resolves, one layer higher", deep["on"] == "type:Thing" and deep["layer"] == 4, deep)

# ── must 2: on is a Type of a package it uses ──────────────────────────────────────────────────────────────────────────
check("must 2: on a Type of a package it does not use is refused", "no Type of a package Words uses" in (refused(dict(BODY, on="Gadget")) or ""))
check("must 2: on a Type nobody declares (a rename) is refused", "no Type of a package Words uses" in (refused(dict(BODY, on="Session")) or ""))
check("must 2: on a Type of its own is refused (not a Type it uses)", "no Type of a package" in (refused(dict(BODY, on="Thing"), uses='{"Base": "^1.1", "Shell": "%s"}' % tree_range("shell", PACKAGES)) or ""))
check("must 2: on an abstract base is refused", "no Type of a package" in (refused(dict(BODY, on="Node")) or ""))
check("package and layer are pkg's to write", "names no package or layer" in (refused(dict(BODY, layer=0)) or "") and "names no package or layer" in (refused(dict(BODY, package="Base")) or ""))

# ── must 4: tree through load.py's tree check; page only words and the Waits only / not_on ───────────────────────────
def with_page(**sections):
    return dict(BODY, page={"sections": sections})
def tree_ref(tree):
    return "tree holds" in (refused(dict(BODY, tree=tree)) or "")
check("must 4: tree link is refused", tree_ref({"link": 7}))
check("must 4: tree role (a field) is refused", tree_ref({"role": "state"}))
check("must 4: tree sub (a field) is refused", tree_ref({"sub": "state"}))
check("must 4: tree wait (a fact kind) is refused", tree_ref({"wait": "ask"}))
check("must 4: tree answer (a fact kind) is refused", tree_ref({"answer": "reply"}))
check("must 4: a key no Entry tree has is refused", tree_ref({"colour": "red"}))
check("must 4: tree lately must be a small number (load.py's check)", tree_ref({"lately": "5"}) and tree_ref({"lately": 99}))
check("must 4: tree views must be {tree, table} (load.py's check)", tree_ref({"views": {"tree": "T"}}))
check("must 4: inbox_facts must be four fact kinds", tree_ref({"inbox_facts": "queued|dequeued"}) and tree_ref({"inbox_facts": "a|b|c|D-x"}))
check("must 4: a page key other than frame and sections (add, a new section) is refused",
      "page holds frame and sections only" in (refused(dict(BODY, page={"add": [{"after": "Links", "title": "More"}]})) or ""))
check("must 4: a frame prop that is a field (lede, eyebrow, title) is refused",
      all("page.frame overrides only" in (refused(dict(BODY, page={"frame": {k: "x"}})) or "") for k in ("lede", "eyebrow", "title", "up_link", "solo")))
check("must 4: a section's hide (dropping a component by role) is refused", "overrides only its title" in (refused(with_page(Links={"hide": "top"})) or ""))
check("must 4: a section's kids or look (a component) is refused",
      all("overrides only its title" in (refused(with_page(Links={k: "x"})) or "") for k in ("kids", "look", "fold", "count")))
check("must 4: a waits prop beyond only, not_on, words, empty (items, answers, presses, order, answered, look) is refused",
      all("waits overrides only" in (refused(with_page(Links={"waits": {k: "x"}})) or "") for k in ("items", "answers", "presses", "order", "answered", "look", "band")))
check("must 4: a word that is not a short text is refused", "title and line are short texts" in (refused(with_page(Links={"title": "x" * 201})) or ""))
def lay_ref(layers, says):
    return says in (refused(dict(BODY, layers=layers)) or "")
check("must 1: layers name only the Shell's generic shapes (checks, list, band, text)",
      all(lay_ref({"top": {"shape": sh, "facts": {"items": "x"}}}, "its shape one of") for sh in ("bottleneck", "concept", "refs", "waits", "chart")))
check("must 1: a block names its fact kinds, one per slot its shape reads",
      lay_ref({"top": {"shape": "checks"}}, "facts is")
      and lay_ref({"top": {"shape": "checks", "facts": {"items": "Done!"}}}, "facts is")
      and lay_ref({"top": {"shape": "checks", "facts": {"text": "done"}}}, "facts is")
      and lay_ref({"top": {"shape": "text", "facts": {"items": "idea"}}}, "facts is"))
check("must 1: a slot may name kind.key and alternatives, nothing else", not lay_ref({"top": {"shape": "band", "facts": {"top": "a.b|c"}}}, "facts is")
      and lay_ref({"top": {"shape": "band", "facts": {"top": "a.b.c"}}}, "facts is") and lay_ref({"top": {"shape": "band", "facts": {"top": "a,b"}}}, "facts is"))
check("layers: an unknown key is refused", lay_ref({"top": {"shape": "checks", "facts": {"items": "x"}, "notes": "obstacle"}}, "a block holds"))
check("layers: shares is a checks block's, blocks and labels a list's",
      lay_ref({"top": {"shape": "list", "facts": {"items": "x"}, "shares": "on"}}, "shares is") and lay_ref({"top": {"shape": "checks", "facts": {"items": "x"}, "labels": "a|b"}}, "shares is"))
check("layers: follow is a queue's or owners', a field then .a field; pick is a queue's",
      not lay_ref({"top": {"shape": "queue", "facts": {"items": "q"}, "follow": "node.wait", "follows": "wait|answer", "from": "role", "pick": "first"}}, "x")
      and lay_ref({"top": {"shape": "list", "facts": {"items": "q"}, "follow": "node"}}, "follow is") and lay_ref({"top": {"shape": "queue", "facts": {"items": "q"}, "follow": "a.b.c"}}, "follow is")
      and lay_ref({"top": {"shape": "queue", "facts": {"items": "q"}, "follows": "wait"}}, "go with follow") and lay_ref({"top": {"shape": "queue", "facts": {"items": "q"}, "pick": "last"}}, "pick is"))
check("layers: by names a field", lay_ref({"top": {"shape": "checks", "facts": {"items": "x"}, "by": "By Area"}}, "by names the field"))
check("layers: at most six blocks a role", lay_ref({"top": [{"shape": "text", "facts": {"text": "x"}}] * 7}, "at most six"))

# ── must 3: one package seeds one ViewWords per Type, so (layer, package) is a total order for the Shell's merge ─────────
TWICE = words_pkg(BODY).replace("package = Package(", "class MoreWords(Seeded):\n    \"\"\"More.\"\"\"\n    kind = ViewWords\n    inside = OurWords\n    body = %r\npackage = Package(" % {"on": "Thing", "tree": {"tree_title": "x"}})
try: compile_package(files(TWICE), "words"); two = None
except Refused as e: two = str(e)
check("must 3: a second ViewWords on the same Type in one package is refused", "a second ViewWords on type:Thing" in (two or ""), two)
check("seeded: inside another package's class is refused", "no Collection of this package's own" in (refused(BODY, inside="ViewWords") or ""))

# ── W1b: the board's field is named by the ViewWords (inbox_facts board.<field>), never by the Shell ─────────────────────
ok_board = compiled(dict(BODY, tree=dict(BODY["tree"], inbox_facts="queued|dequeued|bottleneck|board.non_blocking")))
check("W1b: inbox_facts names the board's field (board.non_blocking), and it compiles as written",
      json.loads(ok_board["records/thing-words.json"])["tree"]["inbox_facts"] == "queued|dequeued|bottleneck|board.non_blocking")
check("W1b: only the board's slot takes a field, a field name only",
      tree_ref({"inbox_facts": "queued.x|dequeued|bottleneck|board"}) and tree_ref({"inbox_facts": "queued|dequeued|bottleneck|board.non-blocking"})
      and tree_ref({"inbox_facts": "queued|dequeued|bottleneck|board.a.b"}))

# ── W1b: only the install writes a ViewWords, as Installed: a tool or an automation that makes one is refused ────────────
def maker(lines):
    return words_pkg(BODY).replace("from pkg import Collection, Seeded, Package", "from pkg import Collection, Seeded, Package, Tool, Automation, Field, do, arg, fact_on, copy, fact") \
        .replace("package = Package(", lines + "\npackage = Package(")
def refused_src(src):
    try: compile_package(files(src), "words"); return None
    except Refused as e: return str(e)
TOOL = """class MakeWords(Tool):
    \"\"\"Make words by hand.\"\"\"
    name = Field(max=80, required=True)
    steps = [do.create(as_="w", body={"kind": "ViewWords", "on": "type:Thing", "package": "Words", "layer": 9, "tree": {"tree_title": arg.name}})]
"""
AUTO = """class WordsOnAnswer(Automation):
    \"\"\"an answer makes words\"\"\"
    scope = OurWords
    trigger = fact_on(kind="Thing", fact_kind="answer")
    interval = 3600
    steps = [do.create(in_=OurWords, key=copy(fact.body.wait), body={"kind": "ViewWords", "on": "type:Thing", "tree": {"tree_title": copy(fact.body.words)}})]
"""
why_tool, why_auto = refused_src(maker(TOOL)), refused_src(maker(AUTO))
check("W1b: a tool that makes a ViewWords is refused: only the install writes one", "only the install writes a ViewWords" in (why_tool or ""), why_tool)
check("W1b: an automation that makes a ViewWords is refused: only the install writes one", "only the install writes a ViewWords" in (why_auto or ""), why_auto)
check("W1b: the same tool making a Thing still compiles", refused_src(maker(TOOL.replace('"kind": "ViewWords", "on": "type:Thing", "package": "Words", "layer": 9, "tree": {"tree_title": arg.name}', '"kind": "Thing", "name": arg.name'))) is None)
base_vw = json.loads(compile_package(disk, "base")["types/ViewWords.json"])
check("W1b: Base's ViewWords Type says only the install writes it, and its on note is type:Session",
      base_vw.get("written_by") == "install" and "type:Session" in base_vw["fields"]["on"].get("note", "") and "type:Agent" not in base_vw["fields"]["on"].get("note", ""), base_vw)
base_kind = json.loads(compile_package(disk, "base")["kinds/ViewWords.json"])
check("integer Field: the ViewWords Kind/2 says layer is a number, with no max (the core's max is a string's length)",
      base_kind["fields"]["layer"] == {"type": "number"}, base_kind["fields"]["layer"])
SELF = words_pkg(BODY).replace("class OurWords(Collection): pass", "class OurWords(Collection): pass\nclass Mine(Node):\n    \"\"\"Mine.\"\"\"\n    class Meta:\n        written_by = \"install\"\n") \
    .replace("from pkg import Collection, Seeded, Package", "from pkg import Collection, Seeded, Package, Node")
why_self = refused_src(SELF)
check("W1b: Meta written_by = \"install\" is Base's and the Shell's only", "Base's and the Shell's only" in (why_self or ""), why_self)

# ── an Entry's view.tree still goes through the same check ─────────────────────────────────────────────────────────────
from pkg.words.screen import tree_ok
check("tree_ok: an Entry's tree needs its link; a ViewWords' must not have one",
      tree_ok({"link": 151, "role": "r"}) and not tree_ok({"role": "r"}) and not tree_ok({"link": 151}, words=True) and tree_ok({"on": "x"}, words=True))

print("viewwords %s" % ("FAILED %d" % len(fails) if fails else "all passed"))
sys.exit(1 if fails else 0)
