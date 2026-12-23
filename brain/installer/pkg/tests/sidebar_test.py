"""python3 installer/pkg/tests/sidebar_test.py · the sidebar a package declares (Entry), the words and icons the Shell declares
(Words, ui/icons): what load and the compiler refuse by name, and what they write into the release."""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import PACKAGES, SAMPLES
from pkg.disk import from_disk
from pkg.compiler import compile_package
from pkg.load import Refused, load

fails = []
def check(name, ok, why=""):
    print(("ok  " if ok else "FAIL"), name, "" if ok else why)
    if not ok: fails.append(name)

from pkg.compiler import plural
# the made-up plural keeps a run of capitals as one word (OAuth, URL, API), never "O auth connections"
for n, want in [("Story", "Stories"), ("AgentSession", "Agent sessions"), ("OAuthConnection", "OAuth connections"),
                ("APIKey", "APIKeys"), ("KeyConnection", "Key connections"), ("SaveURL", "Save URLs")]:
    check("plural: %s -> %s" % (n, want), plural(n) == want, plural(n))

TREE = from_disk(PACKAGES, SAMPLES)
SRC = {d: open(os.path.join(PACKAGES, f, "package.py")).read() for d, f in (("people", "2_people"), ("shell", "1_shell"))}

def refusal(pkg, old, new, extra=None):
    """compile pkg with one edit to its package.py (and extra files); the refusal's text, or None"""
    assert old in SRC[pkg], old
    def f(d):
        x = TREE(d)
        if d == pkg:
            x = dict(x, **{"package.py": SRC[pkg].replace(old, new, 1).encode()}, **(extra or {}))
        return x
    try: compile_package(f, pkg); return None
    except Refused as e: return str(e)

ENTRY = '    label = "Companies"\n    rank = 40\n    kind = Company\n'
check("Entry: both kind and reads is refused", "one of kind and reads" in (refusal("people", ENTRY, ENTRY + '    reads = "waiting"\n') or ""))
check("Entry: neither is refused", "one of kind and reads" in (refusal("people", ENTRY, '    label = "Companies"\n    rank = 40\n') or ""))
check("Entry: an unknown reads is refused", "reads one of" in (refusal("people", ENTRY, '    label = "Companies"\n    rank = 40\n    reads = "inbox"\n') or ""))
check("Entry: a kind that is not the package's own Type is refused",
      "not a Type of this package" in (refusal("people", ENTRY, '    label = "Companies"\n    rank = 40\n    kind = Story\n') or ""))
check("Entry: a duplicate label is refused", "declared twice" in (refusal("people", '    label = "Companies"', '    label = "People"') or ""))
check("Entry: an order that is no field of its kind is refused",
      "which is no field of it" in (refusal("people", '    order = "-last_met"', '    order = "nickname"') or ""))
# People's Entries as its package.py declares them (load reads them; the compile is what is under test), never typed here
ENTRIES = [{k: v for k, v in e.items() if k != "_where"} for e in load("people", TREE("people")).entries.values()]
PEOPLE = next(e for e in ENTRIES if e["kind"] == "Person")
person = json.loads(compile_package(TREE, "people")["types/Person.json"])
# a column of linked records it names (view.linked with names: People's Company, its WorksAt link) is drawn, never sorted
_drawn = {k for k, d in PEOPLE.get("view", {}).get("linked", {}).items() if "names" in d}
_first = PEOPLE["order"].lstrip("-")
check("People's list shows at least one column drawn from a link (the test below means something)", bool(_drawn - {_first}), _drawn)
check("compile: an Entry's order is its Type's first list order, then each of its columns but those drawn from links",
      person.get("list_orders") == [_first] + [c for c in PEOPLE["columns"] if c != _first and c not in _drawn], person.get("list_orders"))
vexa = json.loads(compile_package(TREE, "people").get("types/VexaAccount.json") or "null")
check("compile: a kind another list joins (view.joined) is listed by the field it is joined on, so the lookup is indexed",
      vexa is not None and "domain" in vexa.get("list_orders", []) and "person" in vexa.get("list_orders", []), vexa and vexa.get("list_orders"))
check("compile: an Entry's columns are its Type's list columns", person.get("list_columns") == PEOPLE["columns"], person.get("list_columns"))
check("Entry: a rank outside 1 to 99 is refused", "rank = 1 to 99" in (refusal("people", "    rank = 40", "    rank = 0") or ""))
check("Entry: a column that is no field of its kind is refused",
      "which is no field of it" in (refusal("people", '"meetings", "last_met"]', '"meetings", "nickname"]') or ""))
check("Entry: a column named twice is refused", "each once" in (refusal("people", '"meetings", "last_met"]', '"meetings", "meetings"]') or ""))
check("Entry: a flag is True or left out", "= True, or leave it out" in (refusal("people", ENTRY, ENTRY + "    last = 1\n") or ""))
check("Entry: an icon not in the Shell's set is refused", "not one of the Shell's" in (refusal("people", '    icon = "org"', '    icon = "rocket"') or ""))

people = json.loads(compile_package(TREE, "people")["release.json"])["sidebar"]
for _s in people:   # the entries' views are People's own page words, checked by its pages, not here
    for _e in _s["entries"]: _e.pop("view", None)
# People declares two Entries (People and Companies, under the Shell's crm: Base 1.6.0 under), each as its package.py says; UserJob
# (People 1.37.0, a job's page) and VexaAccount (People 1.28.0, an account's page the went-quiet list opens) have a page and no
# Entry, so they follow it under the made-up plural with the Shell's default icon and no under (so under Settings)
check("People declares its two Entries, Person's as People and Company's as Companies, each with its own icon",
      [(e["kind"], e["label"]) for e in ENTRIES] == [("Person", "People"), ("Company", "Companies")]
      and all(e.get("icon") not in (None, "default") for e in ENTRIES), ENTRIES)
check("compile: People's declared entries replace the made-up plural (People, not Persons), with their icons",
      people == [{"section": "People", "entries": [{k: v for k, v in e.items() if k != "view"} for e in ENTRIES] + [
                                                  {"label": "User jobs", "kind": "UserJob", "icon": "default"},
                                                  {"label": "Vexa accounts", "kind": "VexaAccount", "icon": "default"}]}], people)
cards = json.loads(compile_package(TREE, "cards")["release.json"])["sidebar"]
check("compile: a Type with a page and no Entry gets the made-up plural, and its Type's icon (Meta icon)",
      [(e["label"], e["icon"]) for e in cards[0]["entries"]] == [("Tasks", "task"), ("Questions", "question")], cards)
sample = json.loads(compile_package(TREE, "sample")["release.json"])["sidebar"]
check("compile: a Type that names no icon gets the Shell's default",
      [(e["label"], e["icon"]) for e in sample[0]["entries"]] == [("Stories", "default")], sample)

shell = compile_package(TREE, "shell")
words = json.loads(shell["contracts/words.json"])
check("compile: the Shell's words are a generated part, labels plus the marks and date formats",
      words["missing"] == "—" and words["arrows"] == {"up": "↑", "down": "↓"} and words["labels"]["more"] == "More"
      and set(words["dates"]) == {"locale", "day", "dayThisYear", "time", "join"}, words)
check("compile: no entry label is a Shell word: they are declared on Entries", not {"waiting", "shared", "settings", "collapse"} & set(words["labels"]))
W = '    more = "More"'
check("Words: more than two words is refused", "more than two words" in (refusal("shell", W, '    more = "Show me more"') or ""))
check("Words: an empty text is refused", "is empty" in (refusal("shell", W, '    more = " "') or ""))
check("Words: a key declared twice is refused", "declared twice" in (refusal("shell", W, W + "\n" + W) or ""))
check("Words: a mark of the wrong shape is refused", "arrows holds up and down" in (refusal("shell", '"down": "\\u2193"', '"left": "<"') or ""))
check("Words: dates of the wrong shape are refused", "dates holds" in (refusal("shell", '        "join": ", ",\n', "") or ""))

icons = json.loads(shell["contracts/icons.json"])
check("icons: the Shell's set is compiled to path data, every one there",
      set(icons) == {"waiting", "shared", "settings", "task", "question", "doc", "person", "org", "default", "pin", "meeting", "plug", "deal", "more", "folder", "people"} and all(icons.values()), sorted(icons))
GOOD = open(os.path.join(PACKAGES, "1_shell", "ui", "icons", "pin.svg")).read()
check("icons: a filled icon is refused", "stroke-only" in (refusal("shell", "class ShellWords", "class ShellWords",
      {"ui/icons/pin.svg": GOOD.replace('<path d=', '<path fill="red" d=', 1).encode()}) or ""))
check("icons: a non-20 viewBox is refused", "stroke-only" in (refusal("shell", "class ShellWords", "class ShellWords",
      {"ui/icons/pin.svg": GOOD.replace("0 0 20 20", "0 0 24 24").encode()}) or ""))
check("icons: an icon with no path is refused", "stroke-only" in (refusal("shell", "class ShellWords", "class ShellWords",
      {"ui/icons/pin.svg": GOOD.split("<path")[0].encode() + b"</svg>\n"}) or ""))
for name in ("people", "cards", "documents", "shell"):
    rel = json.loads(compile_package(TREE, name)["release.json"])
    check("icons: every icon %s declares is in the set" % name.capitalize(), all(e["icon"] in icons for s in rel["sidebar"] for e in s["entries"]))


# ── Colours: the Shell's one declaration, compiled and checked ───────────────────────────────────────────────────────────
from pkg.compiler import contrast_ratio                                      # noqa: E402
colors = json.loads(shell["contracts/colors.json"])
css = shell["ui/colors.css"].decode()
T = colors["tokens"]
check("colors: contracts/colors.json and ui/colors.css are generated", "--bg: #fafafa;" in css and ":root.shell-dark {" in css
      and "--bg: #141414;" in css and css.startswith("/* generated"))
check("colors: every token is in the CSS, light and dark", all(css.count("--%s: " % n) == 2 for n in T))
LEGACY = ["shell-" + n for n in ("bg", "card", "hover", "line", "edge", "fg", "soft", "mute", "dim", "band", "link", "accent", "btn",
                                    "btn-fg", "btn-strong", "btn-strong-fg", "nav-bg", "nav-fg", "nav-sel", "nav-hover")]
shell_css = open(os.path.join(PACKAGES, "1_shell", "ui", "shell.css"), encoding="utf-8").read()
check("colors: one name per role: no old --shell-* colour name is left in shell.css",
      not [n for n in LEGACY if "--%s:" % n in shell_css or "--%s)" % n in shell_css], [n for n in LEGACY if "--%s)" % n in shell_css])
NEED = [("text-1", b, 4.5) for b in ("bg", "card", "control")] + [("text-2", b, 4.5) for b in ("bg", "card")] \
     + [("text-3", b, 4.5) for b in ("bg", "card", "sidebar")] + [("sidebar-text", "sidebar", 4.5), ("sidebar-text", "sidebar-selected", 4.5)] \
     + [("accent", b, 3) for b in ("bg", "card", "sidebar")] + [("series-%d" % i, "card", 3) for i in range(1, 7)]
declared = {(f, b): r for f, b, r in colors["contrast"]}
check("colors: text 4.5:1 and controls and the focus ring 3:1 are declared", all(declared.get((f, b), 0) >= r for f, b, r in NEED),
      [x for x in NEED if declared.get(x[:2], 0) < x[2]])
for theme in ("light", "dark"):
    worst = min((contrast_ratio(T[f][theme], T[b][theme], T["bg"][theme]) / r, f, b) for f, b, r in colors["contrast"])
    check("colors: every declared pair holds in %s (closest: %s on %s)" % (theme, worst[1], worst[2]), worst[0] >= 1, worst)
COL = "class ShellColors(Colors):\n"
check("colors: a pair below its ratio is refused at compile",
      "needs 4.5:1" in (refusal("shell", '    text_3 = ("#5f5f66", "#a3a3a3")', '    text_3 = ("#b0aea8", "#a3a3a3")') or ""))
check("colors: a value that is not 6 or 8 hex digits is refused",
      "each 6 or 8 hex digits" in (refusal("shell", '    bg = ("#fafafa", "#141414")', '    bg = ("#fff", "#141414")') or ""))
check("colors: a contrast pair naming no token is refused",
      "not declared" in (refusal("shell", '        ("text_1", "bg", 4.5),', '        ("text_9", "bg", 4.5),') or ""))
check("colors: a token declared twice is refused",
      "declared twice" in (refusal("shell", COL, COL + '    bg = ("#fafafa", "#141414")\n') or ""))
def people_with_colors():
    src = SRC["people"].replace("\nfrom pkg import", "\nfrom pkg import Colors\nfrom pkg import", 1).replace(
        "\nclass Person(", '\nclass PeopleColors(Colors):\n    bg = ("#ffffff", "#000000")\n\n\nclass Person(', 1)
    try: compile_package(lambda d: dict(TREE(d), **{"package.py": src.encode()}) if d == "people" else TREE(d), "people"); return None
    except Refused as e: return str(e)
check("colors: only the Shell declares Colors; another package is refused", "only the Shell declares colours" in (people_with_colors() or ""), people_with_colors())
check("colors: ui/colors.css sent by hand is refused", "is generated from Colors" in (refusal("shell", COL, COL, {"ui/colors.css": b":root{}"}) or ""))

print("sidebar " + ("FAILED %d" % len(fails) if fails else "all passed"))
sys.exit(1 if fails else 0)
