"""python3 brain/packages/shell/tests/layers_test.py · one framework, built layer by layer: each layer declares nothing a
lower one has, and the Shell is the only one that draws.

    (a) every page names only components the Shell declares
    (b) no package above the Shell ships .css or .js, and shell.css is the one stylesheet
    (c) no on-screen word or missing mark is written in any ui file: every word comes from the compiled words.json (the Shell's
        Words declaration), and there is no labels.js
    (e) no colour is written in any shell/ui file (hex, rgb, hsl or a named colour): every one is a token from the generated
        ui/colors.css, and only the Shell declares Colors
    (d) no Type, LinkKind or Component name is declared in two packages, and no field is declared again exactly as the class
        it builds on already declares it
    (f) the Shell has no fact kind built in: compose.js and host.js name none of done, met, witness, concept,
        board, bottleneck, queued or dequeued as a fact kind, nor a field of one (non_blocking): the reader's ViewWords names
        them (layers' facts, view.tree's inbox_facts, board.non_blocking), and Layer draws only the generic shapes checks, list,
        band and text

What the ui files hold against (b), (c), (e) and (f) today stands in layers_left.json: {check: {what was found: how many times}}. A
find that is not on the list fails, so does one more of a find that is, and so does a line of the list that is no longer found:
take it off. The list only gets shorter, and MOST with it.
"""
import ast, collections, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
PKGS = os.path.dirname(os.path.dirname(HERE))                   # the packages beside this one
OPEN = os.path.join(os.path.dirname(PKGS), "installer")         # pkg, the installer
sys.path.insert(0, os.path.join(OPEN, "pkg", "tests"))
from where import PACKAGES, SAMPLES                     # noqa: E402
from pkg.disk import folders, from_disk         # noqa: E402
from pkg.compiler import compile_package                 # noqa: E402
from pkg.load import Refused                             # noqa: E402

failures = 0
def check(name, ok, why=""):
    global failures
    failures += not ok
    print(("ok  " if ok else "FAIL"), name, "" if ok else why)

MOST = 173                                                      # finds on the list, counted: lower it with the list, never raise it
LEFT = json.load(open(os.path.join(HERE, "layers_left.json"), encoding="utf-8"))
asked = set()
def none_new(name, found):
    """Passes when what was found is exactly what the list names for this check, which for most is nothing"""
    asked.add(name)
    now, left = collections.Counter(found), collections.Counter(LEFT.get(name, {}))
    check(name, now == left, {"new": dict(now - left), "gone, take them off the list": dict(left - now)})

def python_of(folder):
    """package.py and every Python file of the sections it is split into"""
    return [open(os.path.join(d, f), encoding="utf-8").read() for d, _, fs in sorted(os.walk(folder)) for f in sorted(fs)
            if f.endswith(".py") and not {"tests", "tools"} & set(os.path.relpath(d, folder).split(os.sep))]

FOLDERS = folders(PACKAGES, SAMPLES)
SOURCES = from_disk(PACKAGES, SAMPLES)
compiled, unbuilt = {}, {}
for name in FOLDERS:
    try:
        compiled[name] = compile_package(SOURCES, name)
    except Refused as e:
        unbuilt[name] = str(e)
for name, why in sorted(unbuilt.items()):
    print("note", name, "does not compile; its pages are not checked here:", why[:120])

# (a)
shell = json.loads(compiled["shell"]["contracts/composition.v1/components.json"])["components"]
def named(n, out):
    if isinstance(n, dict):
        if "c" in n: out.add(n["c"])
        for k in n.get("kids") or []: named(k, out)
    return out
for name, parts in sorted(compiled.items()):
    used = set()
    for path, data in parts.items():
        if path.startswith("types/") and path.endswith(".json") and not path.endswith(".seed.json"):
            comp = json.loads(data).get("composition")
            if comp: named(comp["page"], used)
    check("(a) %s: its pages name only the Shell's components" % name, used <= set(shell), sorted(used - set(shell)))

# (b)
for name, folder in sorted(FOLDERS.items()):
    if name in ("base", "shell"): continue
    shipped = [os.path.relpath(os.path.join(d, f), folder) for d, _, fs in os.walk(folder) for f in fs
               if f.endswith((".css", ".js")) and "/tests" not in d.replace(folder, "")]
    check("(b) %s: above the Shell, it ships no .css or .js" % name, not shipped, shipped)

# (b) shell.css is the one stylesheet, in every layer
sheets = sorted(os.path.relpath(os.path.join(d, f), PKGS) for folder in FOLDERS.values()
                for d, _, fs in os.walk(folder) for f in fs if f.endswith(".css"))
check("(b) shell.css is there", "shell/ui/shell.css" in sheets, sheets)
none_new("(b) shell.css is the only stylesheet", [s for s in sheets if s != "shell/ui/shell.css"])

# (c)
UI = os.path.join(PKGS, "shell", "ui")
check("(c) no labels.js: the Shell's words are declared in views/words.py and compiled", not os.path.exists(os.path.join(UI, "labels.js")))
# Capitalised literals that are data, never drawn: kind and package names the code matches on, a key name, the pins node's name
NOT_WORDS = {"Collection", "Installed", "Shell", "Type", "Escape", "Enter", "Pins", "Person", "Concern", "Box", "Statement", "Suggestion", "Automation"}   # kinds and keys the code compares, never shown
SINKS = [r"textContent\s*=\s*(['\"])((?:(?!\1).)+)\1",
         r"createTextNode\(\s*(['\"])((?:(?!\1).)+)\1",
         r"setAttribute\(\s*['\"](?:aria-label|placeholder|title|alt)['\"]\s*,\s*(['\"])((?:(?!\1).)+)\1"]
for f in sorted(x for x in os.listdir(UI) if x.endswith(".js")):
    src = open(os.path.join(UI, f), encoding="utf-8").read()
    code = re.sub(r"/\*.*?\*/|(?<![:\\])//[^\n]*", "", src, flags=re.S)          # comments may name a word or the mark
    none_new("(c) %s: no missing mark written in it" % f, ["\u2014"] * (code.count("\u2014") + code.count("\\u2014")))
    sunk = [m[1] for pat in SINKS for m in re.findall(pat, code)]
    none_new("(c) %s: no literal written to the screen" % f, sunk)
    lits = [m[1] for m in re.findall(r"(['\"])((?:(?!\1).)*)\1", code)]
    worded = [l for l in lits if re.fullmatch(r"[A-Z][a-z]+(?: [A-Za-z]+)?", l) and l not in NOT_WORDS]
    none_new("(c) %s: no label-like literal" % f, worded)

# (e)
NAMED = ("white|black|red|green|blue|orange|yellow|purple|pink|gray|grey|brown|cyan|magenta|navy|teal|silver|gold|maroon|olive|"
         "lime|aqua|fuchsia|indigo|violet|beige|tan|coral|salmon|crimson|ivory|khaki|lavender|plum|orchid|tomato|wheat")
COLOUR = re.compile(r"#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch)\(|(?<![\w-])(?:%s)(?![\w-])" % NAMED, re.I)
for f in sorted(os.listdir(UI)):
    if not f.endswith((".css", ".js", ".html")): continue
    src = re.sub(r"/\*.*?\*/|(?<![:\\])//[^\n]*", "", open(os.path.join(UI, f), encoding="utf-8").read(), flags=re.S)
    src = re.sub(r"white-space|nowrap", "", src)
    found = [m.group(0) for m in COLOUR.finditer(src)]
    none_new("(e) %s: no colour of its own, only tokens" % f, found)
check("(e) ui/colors.css is generated, never on disk", not os.path.exists(os.path.join(UI, "colors.css")))
page = open(os.path.join(UI, "host.html"), encoding="utf-8").read()
check("(e) host.html links the generated tokens before shell.css, which imports nothing (an import has no ?v=, so every load waited on it)",
      0 < page.find('rel="stylesheet" href="{/*shell-at*/}/colors.css"') < page.find("/shell.css") and "@import" not in open(os.path.join(UI, "shell.css"), encoding="utf-8").read())
declaring = sorted(n for n, fo in FOLDERS.items() if any(re.search(r"^class \w+\(Colors\)", text, re.M) for text in python_of(fo)))
check("(e) only the Shell declares Colors", declaring == ["shell"], declaring)

# (d)
declared, again = {}, []
BASES_OF_KIND = {"LinkKind": "link", "Component": "component"}
def classes(folder):
    return [node for text in python_of(folder) for node in ast.parse(text).body]
fields_of = {}
for name, folder in FOLDERS.items():
    for c in classes(folder):
        if isinstance(c, ast.ClassDef):
            fields_of[c.name] = {b.targets[0].id: ast.dump(b.value) for b in c.body
                                 if isinstance(b, ast.Assign) and isinstance(b.targets[0], ast.Name)}
for name, parts in compiled.items():
    if name == "starter": continue       # it stands in for People and Calls, and is never installed beside them
    for path in parts:
        if path.startswith("types/") and path.endswith(".json") and not path.endswith(".seed.json"):
            t = json.loads(parts[path])["name"]
            if ("type", t) in declared: again.append("Type %s: %s and %s" % (t, declared[("type", t)], name))
            declared[("type", t)] = name
for name, folder in FOLDERS.items():
    for c in classes(folder):
        if not isinstance(c, ast.ClassDef): continue
        bases = [getattr(b, "id", None) for b in c.bases]
        for b in bases:
            if b in BASES_OF_KIND:
                key = (BASES_OF_KIND[b], c.name)
                if key in declared: again.append("%s %s: %s and %s" % (key[0], c.name, declared[key], name))
                declared[key] = name
            for field, value in (fields_of.get(c.name) or {}).items():
                if field not in ("access", "on", "page") and (fields_of.get(b) or {}).get(field) == value:
                    again.append("%s.%s: declared again exactly as %s has it" % (c.name, field, b))
check("(d) no Type, link or component name is declared twice, and no field is copied from below", not again, again)

# (f)
FACT_KINDS = ["done", "met", "witness", "concept", "board", "bottleneck", "queued", "dequeued"]
FACT_FIELDS = ["non_blocking"]   # the board fact's field: named by view.tree.inbox_facts (board.non_blocking), never by the Shell
ANY = "|".join(FACT_KINDS)
def code_of(f):
    return re.sub(r"/\*.*?\*/|(?<![:\\])//[^\n]*", "", open(os.path.join(UI, f), encoding="utf-8").read(), flags=re.S)
def between(code, start, end):
    a = code.find(start); b = code.find(end, a + 1)
    return code[a:b] if a >= 0 and b > a else None
for f in ("compose.js", "host.js"):
    code = code_of(f)
    hits = []
    # a fact kind no other Shell word shares, written as a literal anywhere
    hits += re.findall(r"""["'](met|witness|concept|bottleneck|queued|dequeued)["']""", code)
    # any of them where the code reads or writes a fact by its kind
    hits += re.findall(r"""kind\s*[!=]==?\s*["'](%s)["']""" % ANY, code)
    hits += re.findall(r"""kind\s*:\s*["'](%s)["']""" % ANY, code)
    hits += re.findall(r"""fact_kinds=[^"']*\b(%s)\b""" % ANY, code)
    hits += re.findall(r"""\bof\(\s*["'](%s)["']""" % ANY, code)
    # a list of kinds the code holds
    for m in re.finditer(r"(?i)\w*kinds?\w*\s*=\s*\[([^\]]*)\]", code):
        hits += re.findall(r"""["'](%s)["']""" % ANY, m.group(1))
    none_new("(f) %s: no fact kind built in" % f, hits)
    check("(f) %s: no list of a layer's kinds" % f, "LAYER_KINDS" not in code)
    fields = re.findall(r"\b(%s)\b" % "|".join(FACT_FIELDS), code)   # a package fact's field, read by name: the ViewWords names it
    check("(f) %s: no field of a package's fact built in (%s)" % (f, ", ".join(FACT_FIELDS)), not fields, sorted(set(fields)))
layer = between(code_of("compose.js"), 'n.c === "layer"', 'n.c === "kv"')
check("(f) compose.js: the Layer's drawing names no fact kind at all", layer is not None and not re.findall(r"\b(%s)\b" % ANY, layer),
      layer and sorted(set(re.findall(r"\b(%s)\b" % ANY, layer))))
check("(f) compose.js: the Layer draws only the shapes checks, list, band, text, queue and owners",
      layer is not None and set(re.findall(r'lshape === "(\w+)"', layer)) == {"checks", "list", "band", "text", "queue", "owners"}, layer and re.findall(r'lshape === "(\w+)"', layer))
vw = between(code_of("host.js"), "var VW_TREE", "function treeIds")
check("(f) host.js: reading the ViewWords and their facts names no fact kind at all", vw is not None and not re.findall(r"\b(%s)\b" % ANY, vw),
      vw and sorted(set(re.findall(r"\b(%s)\b" % ANY, vw))))
lprops = set((fields_of.get("Layer") or {}))
check("(f) Shell's Layer component has no prop named for a fact kind", lprops and not lprops & set(FACT_KINDS), sorted(lprops & set(FACT_KINDS)))

check("every line of the list is of a check that ran", set(LEFT) <= asked and all(LEFT.values()), sorted(set(LEFT) - asked))
check("the list never grows", sum(sum(finds.values()) for finds in LEFT.values()) == MOST, sum(sum(finds.values()) for finds in LEFT.values()))
print("layers %s" % ("FAILED %d" % failures if failures else "all passed"))
sys.exit(1 if failures else 0)
