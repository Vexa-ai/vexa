"""The components a page may name, written in Python in the Shell package.

A page (a View) is drawn by the Shell, so the Shell declares what a page may hold. Each component is a class:

    class Frame(Component):
        \"\"\"The page's outer frame: a title, and the components inside it.\"\"\"
        title = Text(required=True)
        eyebrow = Text()
        holds = True                       # it holds other components

    class Kv(Component):
        rows = Items("label", "value", required=True)

A prop is Text(...), optionally with values=[...]; Items(<field>, ...): a list of rows, each with those fields; or Type(...): a
Type the page names by its class, Type(flow=True) when it must be on a Flow (a Board reads that Flow's stages from the Type's
Kind/2). Any of them may be required=True. `holds = True` says the component holds other components. The component's name in a page is its class name with
the first letter lowered: Kv is `kv`. More (numbers, events, repeating per row) comes when a View needs it.

The file is read as a syntax tree and never run. Two things use what is read here: words/view.py checks every page against it,
and the compiler writes it out as the JSON the panel reads in the browser (contract composition.v1), a generated part of the
Shell's release that is never edited by hand.
"""
import ast
import re

from pkg.read import AUDIENCES_PACKAGE, Refused, assigned_name, body_lines, cap_when, core_automations, literal
from .names import plural


def read_component_class(classdef, word, package, where):
    name, spec = read_component(classdef, where)
    package.components[name] = spec


# A sidebar entry, declared by the package that lists it (the Shell writes none itself):
#     class People(Entry):
#         label = "People"
#         kind = Person          # a Type of this package: its records; or
#         reads = "waiting"      # a list the Shell draws: one of ENTRY_READS
#         fixed = True           # shown for everyone the package is available to; last = True: at the end; hide_empty = True
#         under = "crm"          # which of the app's top places it sits under (the Shell's ids); none: under Settings
ENTRY_READS = ("waiting", "shared", "settings", "members")   # members: the audiences a package declares, listed to whoever runs one


def read_entry_class(classdef, word, package, where):
    entry = {}
    for line in body_lines(classdef):
        name = assigned_name(line)
        if name == "kind" and isinstance(line.value, ast.Name):
            entry["kind"] = line.value.id
        elif name and re.fullmatch(r"[a-z][a-z0-9_]{0,39}", name):   # what an Entry may hold, and each one's shape, is the view
            entry[name] = literal(line.value, where)                  # catalog's nav part (words/page.py check_views), never a list here
        else:
            raise Refused("%s: an Entry holds `name = <a literal>` lines, the names the view catalog's nav part allows" % where)
    if not isinstance(entry.get("label"), str) or not entry["label"].strip():
        raise Refused("%s: Entry %s needs a label" % (where, classdef.name))
    # kept here, what the catalog cannot say or what pkg itself reads: a label, unique in the package; one of kind and reads, and
    # reads one of the readers pkg knows; order and columns only with kind; kind a Type of the package (check_entries); a view's
    # cross-field rules (below)
    if ("reads" in entry) == ("kind" in entry):
        raise Refused("%s: Entry %s holds one of kind and reads" % (where, classdef.name))
    if "reads" in entry and entry["reads"] not in ENTRY_READS:
        raise Refused("%s: Entry %s reads one of %s" % (where, classdef.name, ", ".join(ENTRY_READS)))
    for k in ("order", "columns"):                     # pkg reads them against the kind's fields (compiler), so only with kind
        if k in entry and "kind" not in entry:
            raise Refused("%s: Entry %s: %s names fields of its kind, so only with kind" % (where, classdef.name, k))
    # view: how the Shell draws the list. What it may hold and how each part is shaped is the view catalog's (Shell's
    # view.catalog.json, part collection), checked whole by words/page.py check_views against the installed catalog, never a list here:
    # a new Shell look needs no pkg change. Checked here only what the catalog cannot say (its own note): only with kind; a
    # live.within status is one of live.among; group "due" needs a due column (as); home's kinds and wheres (check_entries).
    vw = entry.get("view")
    if "view" in entry:
        if not ("kind" in entry and isinstance(vw, dict)):
            raise Refused("%s: Entry %s: view = {...}, as the view catalog's collection part says; only with kind" % (where, classdef.name))
        lv = vw.get("live")
        if isinstance(lv, dict) and isinstance(lv.get("within"), dict):
            among = lv.get("among") if isinstance(lv.get("among"), list) else []
            extra = sorted(str(k) for k in lv["within"] if k not in among)
            if extra:
                raise Refused("%s: Entry %s: view.live.within names %s, not among live.among" % (where, classdef.name, ", ".join(extra)))
        if vw.get("group") == "due" and not (isinstance(vw.get("as"), dict) and "due" in vw["as"].values()):
            raise Refused('%s: Entry %s: view.group "due" groups by a due column, so view.as names one: {field: "due"}' % (where, classdef.name))
    if any(e["label"] == entry["label"] for e in package.entries.values()):
        raise Refused("%s: Entry label %r declared twice" % (where, entry["label"]))
    entry["_where"] = where
    package.entries[classdef.name] = entry


# The words a package puts on screen itself (the Shell's): `key = "Text"`, one or two words each, plus the marks and formats
#     missing = "\u2014"; times = "\u00d7"; arrows = {"up": ..., "down": ...}; dates = {"locale", "day", "dayThisYear", "time", "join"}
WORD_MARKS = {"missing": str, "times": str, "arrows": dict, "dates": dict}
DATE_KEYS = {"locale": str, "day": dict, "dayThisYear": dict, "time": dict, "join": str}


def read_words_class(classdef, word, package, where):
    if package.words is not None:
        raise Refused("%s: one Words per package" % where)
    words = {"labels": {}}
    for line in body_lines(classdef):
        key = assigned_name(line)
        value = literal(line.value, where)
        if key in WORD_MARKS:
            if not isinstance(value, WORD_MARKS[key]) or not value:
                raise Refused("%s: Words %s: %s is a %s" % (where, classdef.name, key, WORD_MARKS[key].__name__))
            if key == "arrows" and (set(value) != {"up", "down"} or not all(isinstance(v, str) and v for v in value.values())):
                raise Refused("%s: Words %s: arrows holds up and down" % (where, classdef.name))
            if key == "dates" and (set(value) != set(DATE_KEYS) or not all(isinstance(value[k], t) for k, t in DATE_KEYS.items())):
                raise Refused("%s: Words %s: dates holds %s" % (where, classdef.name, ", ".join(DATE_KEYS)))
            words[key] = value
            continue
        if key == "sentences":   # optional: the few explanations a Shell page of its own says (the set-up page), each a sentence
            if not isinstance(value, dict) or not value or not all(isinstance(k, str) and isinstance(v, str) and v.strip() and len(v) <= 200 for k, v in value.items()):
                raise Refused("%s: Words %s: sentences is a dict of sentences, each at most 200 characters" % (where, classdef.name))
            words["sentences"] = value
            continue
        if not isinstance(value, str) or not value.strip():
            raise Refused("%s: Words %s: %s is empty" % (where, classdef.name, key))
        if len(value.split()) > 2:
            raise Refused("%s: Words %s: %s is %r, more than two words" % (where, classdef.name, key, value))
        words["labels"][key] = value
    missing = set(WORD_MARKS) - set(words)
    if missing:
        raise Refused("%s: Words %s needs %s" % (where, classdef.name, ", ".join(sorted(missing))))
    package.words = words


# An Entry's view.home: the page drawn as a home, its blocks top to bottom (Shell draws them; the core serves them with its own find
# and count doors, no door of their own). Every kind, where and text is the package's: the core names none.
#   head    {type, title, counts?: [{label, kind, where?}], ref?}   the title, a count per kind (GET /v1/tally, kind and where), a line under it
#   ask     {type, kind, label?, placeholder?}                      a search over one kind (GET /v1/find?kind=&q=)
#   cards   {type, kind, where?, title?, lim?}                      records of a kind as cards (GET /v1/find?kind=&where=)
#   recent  {type, kind, lim, title?}                               a kind's records, newest edit first (GET /v1/find?kind=&order=at)
#   rows    {type, kind, where?, title?, lim?}                      records of a kind as rows (GET /v1/find?kind=&where=)
# cards, recent and rows may also name what each record shows beyond its name (the mock's SpacesHome card: what it is for, who is
# in it, its last call): line, over, pill, foot, sub, each a field of the record or of its Type's view.linked, as "field" or
# {field, label}; links, up to 4 such fields whose values are linked records, drawn as links. Field names only: the Shell reads
# the values with the reader's own find and link reads, so a block shows nothing the reader could not read already.
# kind: a Type the package declares or imports under its own name; where: predicate.v1 over record.*, checked by the core's own
# check_where (core/api/language/check.py, what GET /v1/find takes) and held to the core's MAX_CONDITIONS; lim: 1 to HOME_LIM.
HOME_BLOCKS, HOME_LIM = 12, 50


# What a block may hold and how it draws (its types, keys, texts, shown fields, cover, clamp ...) is the view catalog's (Shell's
# view.catalog.json, part collection, checked whole by words/page.py check_views against the installed catalog), never a list here:
# a new Shell look needs no pkg change. Checked here only what the catalog cannot know: each kind is a Type of the package, each
# where is one the core takes, lim within HOME_LIM.


def core_where_problem(w):
    """the core's own verdict on a find's where (None: the core takes it): core/api/language/when.py check_where, as GET /v1/find"""
    return core_automations().check_where(w)


def home_kind_ok(package, kind):
    """a Type of this package, or one it imports under the Type's own name (the name the core finds it by)"""
    if not isinstance(kind, str):
        return False
    return kind in package.classes or (kind in package.imports and package.imports[kind][1] == kind)


def home_where_problem(package, w, at):
    if not isinstance(w, dict):
        return "%s: where is a predicate.v1 condition ({all|any: [{path: record.<field>, op, value}]})" % at
    why = core_where_problem(w)
    if why:
        return "%s: where: the core refuses it: %s" % (at, why)
    try:
        cap_when(package.line["name"] if package.line else package.dir, at + ".where", w)
    except Refused as e:
        return str(e)
    return None


def home_problem(home, package):
    """None when every block of a view.home names Types of this package and wheres the core takes, else what is wrong with the
    first that does not; its shape is the view catalog's (words/page.py check_views)"""
    if not isinstance(home, list) or not 0 < len(home) <= HOME_BLOCKS:
        return "is a list of 1 to %d blocks" % HOME_BLOCKS
    for i, b in enumerate(home):
        at = "block %d" % (i + 1)
        if not isinstance(b, dict):
            return "%s is an object {type, ...}" % at
        at = "%s (%s)" % (at, b.get("type"))
        if "kind" in b and not home_kind_ok(package, b["kind"]):
            return "%s: kind %r is not a Type this package declares or imports" % (at, b["kind"])
        if "lim" in b and not (isinstance(b["lim"], int) and not isinstance(b["lim"], bool) and 0 < b["lim"] <= HOME_LIM):
            return "%s: lim is a whole number from 1 to %d" % (at, HOME_LIM)
        if "where" in b:
            why = home_where_problem(package, b["where"], at)
            if why:
                return why
        cs = b.get("counts", [])
        for j, c in enumerate(cs if isinstance(cs, list) else []):
            cat = "%s count %d" % (at, j + 1)
            if not isinstance(c, dict):
                continue
            if "kind" in c and not home_kind_ok(package, c["kind"]):
                return "%s: kind %r is not a Type this package declares or imports" % (cat, c["kind"])
            if "where" in c:
                why = home_where_problem(package, c["where"], cat)
                if why:
                    return why
    return None


def check_entries(package):
    """an Entry's kind is a Type of the same package; a members list belongs to the package that declares audiences"""
    for name, entry in package.entries.items():
        if "kind" in entry and entry["kind"] not in package.classes:
            raise Refused("%s: Entry %s: kind %s is not a Type of this package" % (entry["_where"], name, entry["kind"]))
        home = (entry.get("view") or {}).get("home")
        if home is not None:
            why = home_problem(home, package)
            if why:
                raise Refused("%s: Entry %s: view.home %s" % (entry["_where"], name, why))
        if entry.get("reads") == "members" and (package.line or {}).get("name", "").lower() != AUDIENCES_PACKAGE:
            raise Refused("%s: Entry %s reads members, which only the Audiences package lists" % (entry["_where"], name))


                                         # and the one spaced form the core reads, web.route:GET /api/x


# an Entry's view.tree keys; a seeded ViewWords record's tree holds the same words, never link, role, sub, wait or answer (which
# name a link, a field or a fact kind): words/record.py check_view_words
TREE_KEYS = {"link", "role", "sub", "on", "pill", "wait", "answer", "lately", "waits_title", "waits_empty", "answered_title", "tree_title",
             "orphans", "empty", "words", "views", "band_title", "band", "states", "order", "count", "inbox", "inbox_title", "bottleneck_mark",
             "inbox_facts"}
TREE_NOT_WORDS = {"link", "role", "sub", "wait", "answer"}
FACT_KIND = re.compile(r"^[a-z][a-z_]{0,39}$")
BOARD_SLOT = re.compile(r"^[a-z][a-z_]{0,39}(\.[a-z][a-z_]{0,39})?$")   # the board's kind, and the field of it that holds what blocks nothing


def tree_ok(tr, words=False):
    """an Entry's view.tree (words=False: link required), or the tree of a ViewWords (words=True: no link, role, sub, wait or
    answer). inbox_facts: the four fact kinds the inbox reads, split on |: queued|dequeued|bottleneck|board.<field>, the board's
    with the field of it that holds what blocks nothing (board.non_blocking; the board alone: none listed), so the Shell names no
    field of a package's fact (none: no inbox facts)"""
    if not isinstance(tr, dict):
        return False
    if words:
        if set(tr) & TREE_NOT_WORDS:
            return False
    elif not ((isinstance(tr.get("link"), int) and not isinstance(tr.get("link"), bool) and 0 < tr["link"] < 10000)
              or (isinstance(tr.get("link"), str) and re.match(r"^[A-Z][A-Za-z0-9]{0,63}$", tr["link"]))):   # a code, or a LinkKind's name (Parent): the compiler writes its code
        return False
    return (set(tr) <= TREE_KEYS
            and all(isinstance(tr[k], str) and len(tr[k]) <= 200 for k in tr if k not in ("link", "lately", "views"))
            and (tr.get("lately") is None or (isinstance(tr["lately"], int) and not isinstance(tr["lately"], bool) and 0 < tr["lately"] <= 50))
            and (tr.get("views") is None or (isinstance(tr["views"], dict) and set(tr["views"]) == {"tree", "table"}
                                             and all(isinstance(v, str) and 0 < len(v) <= 20 for v in tr["views"].values())))
            and (tr.get("inbox_facts") is None or inbox_facts_ok(tr["inbox_facts"])))


def inbox_facts_ok(text):
    """queued|dequeued|bottleneck|board[.field]: four fact kinds, the last with the field it reads, optionally"""
    ks = text.split("|")
    return len(ks) == 4 and all(FACT_KIND.match(k) for k in ks[:3]) and bool(BOARD_SLOT.match(ks[3]))


def sidebar(package, types, icons=None):
    """what the Shell lists for the package: its declared Entries in written order, then one entry for each other Type it
    draws, named with the plural the compiler makes up. Each entry carries an icon: its own, else its Type's (Meta icon),
    else the Shell's default; every one must be in the Shell's set (icons)"""
    type_icon = {cls.name: cls.meta.get("icon") for cls in package.classes.values() if cls.meta.get("icon")}
    entries = [{k: v for k, v in e.items() if not k.startswith("_")} for e in package.entries.values()]
    declared = {e["kind"] for e in entries if "kind" in e}
    entries += [{"label": plural(body["name"]), "kind": body["name"]} for body in types
                if "composition" in body and body["name"] not in declared]
    for e in entries:
        e.setdefault("icon", type_icon.get(e.get("kind")) or "default")
        if icons is not None and e["icon"] not in icons:
            raise Refused("%s: sidebar entry %r: icon %r is not one of the Shell's (%s)" % (package.dir, e["label"], e["icon"], ", ".join(sorted(icons))))
    return [{"section": package.line["name"], "entries": entries}] if entries else []


PROP_TYPES = {"Text": "text", "Items": "items", "Type": "type"}


def read_component(classdef, where):
    """class X(Component): ... -> (name in a page, {"props", "kids"})"""
    props, holds = {}, False
    for line in classdef.body:
        if isinstance(line, ast.Expr) and isinstance(line.value, ast.Constant) and isinstance(line.value.value, str):
            continue
        if not (isinstance(line, ast.Assign) and len(line.targets) == 1 and isinstance(line.targets[0], ast.Name)):
            raise Refused(where + ": a Component holds a docstring, its props, and holds = True when it holds components")
        name, value = line.targets[0].id, line.value
        if name == "holds":
            holds = literal(value, where) is True
        else:
            props[name] = read_prop(name, value, where)
    return page_name(classdef.name), {"props": props, "kids": holds}


def read_prop(name, value, where):
    marker = getattr(getattr(value, "func", None), "id", None)
    if marker not in PROP_TYPES:
        raise Refused("%s: %s: a prop is Text(...), Items(<field>, ...) or Type(...)" % (where, name))

    prop = {"type": PROP_TYPES[marker]}
    keywords = {k.arg: literal(k.value, where) for k in value.keywords}
    if keywords.pop("required", False):
        prop["required"] = True
    if marker == "Items":
        prop["fields"] = [literal(a, where) for a in value.args]
        if not prop["fields"]:
            raise Refused("%s: %s: Items names the fields of a row" % (where, name))
        if keywords.pop("open", False) is True:   # a row may hold more fields: those another prop names (a table's columns)
            prop["open"] = True
        if keywords.pop("text", False) is True:   # it may be one line of text instead of rows (a Page's facts, as they were first written)
            prop["text"] = True
    elif value.args:
        raise Refused("%s: %s: %s takes keywords only" % (where, name, marker))
    if marker == "Type":
        if keywords.pop("flow", False) is True:
            prop["flow"] = True
    elif "values" in keywords:
        prop["enum"] = keywords.pop("values")
    if keywords:
        raise Refused("%s: %s: %s does not take %s" % (where, name, marker, ", ".join(sorted(keywords))))
    return prop


def page_name(class_name):
    return class_name[0].lower() + class_name[1:]


def components_contract(components):
    """the components as the panel reads them in the browser"""
    return {"v": "composition.v1", "components": components}
