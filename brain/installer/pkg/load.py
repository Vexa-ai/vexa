"""pkg.load · read a package's package.py as a syntax tree, never importing or running it.

A package.py holds, at the top level, only:
    - a docstring;
    - imports: `from pkg import <word>, ...` for the package language, and `from <package> import <class>` for another
      package's classes;
    - classes, each with one base: one of the language's words (READERS below), or a class of this or a used package;
    - `NAME = ["<value>", ...]`: a list of literals, named once in UPPER_CASE, that the package's automations name in a condition
      (`record.domain not in NAME`, `isin(record.x, NAME)`) instead of typing the same values in each;
    - `package = Package("<Name>", "<version>", uses={...}, files=[...], audience="everyone")`. audience says who gets the
      package: "everyone", every group in the brain. Left out, nobody's sidebar lists its entries.

What a class is depends only on its base. READERS maps each word to the function that reads a class on it. A class on any other
base is a Type: a record kind, built on Node or on another Type. Anything else is refused, and so is a word used but not imported.
"""
import ast
import copy
import re
import sys


class Refused(Exception):
    pass


# The most conditions one all/any list of a where or a when may hold: the core's own limit, MAX_CONDITIONS in core/api/automations.py,
# read from the pinned core (never a number of pkg's own). Every condition list the compiler emits is held to it at build time, so
# a package the core would refuse never ships (Documents 1.6.0 shipped a view.hide of 24 values, refused by the core until 1.6.1).
def core_automations():
    """core/api/automations.py of the pinned core (corepath), imported once"""
    from .corepath import core_path
    api = core_path("api")
    if api not in sys.path:
        sys.path.insert(0, api)
    import automations
    return automations


def core_max_conditions(core=None):
    """the core's MAX_CONDITIONS (core: an automations module, the pinned core's when None)"""
    core = core or core_automations()
    return getattr(core, "MAX_CONDITIONS", 16)   # 16: the cap of every core that names no constant


def cap_conditions(owner, what, count, unit="values"):
    """refused when a list the compiler turns into one condition list holds more than the core takes"""
    most = core_max_conditions()
    if count > most:
        raise Refused("%s: %s has %d %s; the core takes at most %d conditions" % (owner, what, count, unit, most))


def cap_when(owner, what, when):
    """every all/any list of a predicate.v1 when or where, at any depth, held to the core's MAX_CONDITIONS"""
    if isinstance(when, dict) and len(when) == 1 and next(iter(when)) in ("all", "any"):
        items = next(iter(when.values()))
        if isinstance(items, list):
            cap_conditions(owner, "%s.%s" % (what, next(iter(when))), len(items), "conditions")
            for item in items:
                cap_when(owner, what, item)


# ── The package language ───────────────────────────────────────────────────────────────────────────────────────────────────

# Base's vocabulary: words only Base declares, so they mean the same thing in every package, save a Collection, which any package
# may declare as its own (filed under its folder: collection:<folder>/<name>). Each holds `key = literal` lines.
VOCABULARY = {
    "LinkKind": {"allowed": {"code", "core"}, "required": set()},
    "Collection": {"allowed": {"key", "name", "closed", "space", "readers"}, "required": set()},   # readers (18 Dec 2026): see only, for other packages' automation identities (READER), on the package's own Collection: the install writes them as its see list, which the access plan shows   # name: what it is called (else the class name); key: the running brain's record it adopts in place; closed: {a group's id: [its members' ids]}, the only others who may hold it (install.check_closed); space: a Group (by class name) whose key space it is keyed in (compiler.collection_ref)
    "Audience": {"allowed": {"text", "rank", "changes", "holder"}, "required": {"text", "rank"}},
    "Act": {"allowed": {"needs"}, "required": {"needs"}},
}
BASE = "base"
AUDIENCES_PACKAGE = "audiences"   # the one declaration of audiences: Package(..., audiences={name: {gets, signup, run_by}})
RUN_BY = ("operator",)            # who adds members to an audience: today the operator's group
NEEDS = ["review", "owner"]

# Words a package may import that are used inside classes, not as a base.
INSIDE_A_CLASS = {"Node", "Field", "List", "Ref", "Relation", "Reverse", "Access", "Text", "Items", "Type", "each", "links", "facts", "it", "at", "view", "ui", "do", "arg", "Package",
                  "connection", "row", "mine", "own", "total", "older", "text_file",                                                  # a View's reads through a Connection, a drawer's row
                  "Stage", "Move",                                                          # a Flow's lines
                  "record", "prev", "fact", "answer", "failure", "copy", "seed", "own_identity", "exists", "missing", "past", "future",
                  "isin", "contains", "starts_with", "create_on", "change_on", "fact_on", "end_on", "unlink_on", "every",
                  "now",                                                                    # the clock value: now(), now(days=N), now(minutes=N)
                  "keyed", "keyed_by",                                                      # a Tool's create keyed by its inputs (pkg/tools.py)
                  "period",                                                                 # an Automation's create keyed by its schedule slot's start (pkg/automations.py)
                  "field",                                                                  # a Tool's do.edit: the edited record's own field (pkg/tools.py)
                  "Param"}                                                                  # a StepTemplate's parameters (pkg/templates.py)
LINK_CODES = (100, 999)
READER = re.compile(r"@identity:automations:[a-z][a-z0-9_]{0,39}"                    # a Collection's reader: another package's automations,
                    r"|@seed:automation-identity:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")   # by its folder name, or the adopted identity a package line names (Calendar's)
CORE_LINKS = ("in", "owned_by")  # the two core links a package may name: in passes a whole's sight to its parts, owned_by its end          # a package's link codes: below 100 are the core's own, and 110 is the landing link


def read_vocabulary(classdef, word, package, where):
    if package.dir != BASE and word != "Collection":          # a package's own Collection is where its automations work
        raise Refused("%s: %s %s is declared in Base only" % (where, word, classdef.name))
    rule, spec = VOCABULARY[word], {}
    for line in body_lines(classdef):
        name = assigned_name(line)
        if name not in rule["allowed"]:
            raise Refused("%s: a %s holds only %s" % (where, word, ", ".join(sorted(rule["allowed"])) or "pass"))
        if word == "Collection" and name == "space":          # a class name, never a literal id: the Group is found at compile
            if not isinstance(line.value, ast.Name):
                raise Refused("%s: space = a Group's class name, declared here or imported" % where)
            spec[name] = line.value.id
            continue
        spec[name] = literal(line.value, where)
        if word == "Collection" and name == "name" and not (isinstance(spec[name], str) and spec[name].strip()):
            raise Refused("%s: a Collection's name is the text it is called by" % where)
        if word == "Collection" and name == "readers":       # see only, never change; package identities only, never a person, group or all
            r = spec[name]
            if not (isinstance(r, list) and 1 <= len(r) <= 8 and len(set(r)) == len(r)
                    and all(isinstance(x, str) and READER.fullmatch(x) for x in r)):
                raise Refused("%s: readers = [\"@identity:automations:<a package's folder name>\" or \"@seed:automation-identity:<uuid>\", ...], 1 to 8, each once: "
                              "other packages' automations, never a person, a group or all" % where)
    missing = rule["required"] - set(spec)
    if missing:
        raise Refused("%s: %s %s needs %s" % (where, word, classdef.name, ", ".join(sorted(missing))))
    if word == "Act" and spec["needs"] not in NEEDS:
        raise Refused("%s: needs is one of %s" % (where, ", ".join(NEEDS)))
    if word == "LinkKind":
        if ("code" in spec) == ("core" in spec):
            raise Refused("%s: a LinkKind holds a code of its own, or core = the core's links it compiles to" % where)
        if "core" in spec:
            if not (isinstance(spec["core"], list) and spec["core"] and set(spec["core"]) <= set(CORE_LINKS)):
                raise Refused("%s: core names %s" % (where, " and ".join(CORE_LINKS)))
            package.vocab[classdef.name] = (word, spec)
            return
        code = spec["code"]
        if not (isinstance(code, int) and LINK_CODES[0] <= code <= LINK_CODES[1]) or code == 110:
            raise Refused("%s: a link code is %d to %d, never 110: below 100 is the core's own, 110 is landing" % ((where,) + LINK_CODES))
    package.vocab[classdef.name] = (word, spec)


def read_shape(classdef, word, package, where):
    shape = read_fields_class(classdef, word, package, where)
    if shape.meta:
        raise Refused(where + ": a Shape holds Field, List and Ref lines only")
    package.shapes[classdef.name] = shape


def read_node_fact(classdef, word, package, where):
    if package.dir != BASE:
        raise Refused("%s: NodeFact %s is declared in Base only" % (where, classdef.name))
    fact = read_fields_class(classdef, word, package, where)
    if set(fact.meta) - {"written_by"} or fact.meta.get("written_by") not in (None, "install"):
        raise Refused(where + ": a NodeFact's Meta holds written_by = \"install\" only")
    package.node_facts[classdef.name] = fact


def read_tool_class(classdef, word, package, where):
    from .tools import read_tool            # imported here: tools.py imports Refused from this module
    package.tools[classdef.name] = read_tool(classdef, where)


def read_view_class(classdef, word, package, where):
    from .view import view as read_view
    package.views[classdef.name] = read_view(classdef, where)


def read_component_class(classdef, word, package, where):
    from .components import read_component
    name, spec = read_component(classdef, where)
    package.components[name] = spec


def read_flow_class(classdef, word, package, where):
    from .flows import read_flow
    package.flows[classdef.name] = read_flow(classdef, where)


def read_connection_class(classdef, word, package, where):
    from .connections import read_connection
    package.connections[classdef.name] = read_connection(classdef, where)


def read_automation_class(classdef, word, package, where):
    from .automations import read_automation, alternatives
    for name, spec in alternatives(read_automation(classdef, where)).items():   # any_of: one rule, one automation per set of switches
        if name in package.automations:
            raise Refused("%s: %s is declared twice (an any_of set names a class already there)" % (where, name))
        package.automations[name] = spec


JOINED_AS = ("text", "number", "when", "since")
JOINED_MAX = 6      # the most joined columns one list draws: its own and every package's contributed ones together (pkg/contributions.py)


def joined_ok(jn):
    """an Entry's view.joined, or a Columns' joined: {kind, by, match, columns}, 1 to JOINED_MAX columns, each {key, label, field,
    as?, words?, unless?, quiet?}"""
    return bool(isinstance(jn, dict) and set(jn) == {"kind", "by", "match", "columns"} and all(isinstance(jn[k], str) and jn[k] for k in ("kind", "by", "match"))
                and isinstance(jn["columns"], list) and 0 < len(jn["columns"]) <= JOINED_MAX
                and all(isinstance(c, dict) and set(c) <= {"key", "label", "field", "as", "words", "unless", "quiet"}
                        and all(isinstance(c.get(k), str) and c[k] for k in ("key", "label", "field")) and re.match(r"^[a-z][a-z0-9_]{0,63}$", c["key"])
                        and c.get("as", "text") in JOINED_AS and c.get("quiet", True) is True and isinstance(c.get("words", {}), dict)
                        and isinstance(c.get("unless", {}), dict) for c in jn["columns"]))


# An extension point: what a package adds to another package's list or page (Custom extends App; App never names Custom: S3,
# each layer names only layers below it), addressed from the contributor, so the target never names it. Columns adds joined columns to an Entry's list; PagePart adds titled sections to a Type's record page. Both compile to
# one record of the Shell's Contribution Type (pkg/contributions.py); here only their shape is read.
def read_columns_class(classdef, word, package, where):
    spec = {"word": "Columns", "_where": where}
    for line in body_lines(classdef):
        name = assigned_name(line)
        if name == "entry":
            if not isinstance(line.value, ast.Name):
                raise Refused("%s: Columns %s: entry = <an Entry class of a package this one uses, imported>" % (where, classdef.name))
            spec["entry"] = line.value.id
        elif name == "joined":
            spec["joined"] = literal(line.value, where)
        else:
            raise Refused("%s: a Columns holds entry and joined" % where)
    if set(spec) - {"word", "_where"} != {"entry", "joined"}:
        raise Refused("%s: Columns %s needs entry and joined" % (where, classdef.name))
    if not joined_ok(spec["joined"]):
        raise Refused("%s: Columns %s: joined = {kind, by, match, columns: [{key, label, field, as?: %s, words?, unless?, quiet?: True}]}, "
                      "1 to %d columns" % (where, classdef.name, " | ".join(JOINED_AS), JOINED_MAX))
    package.contributions[classdef.name] = spec


PAGE_PART_CALLS = ("connection", "mine", "own", "total")   # reads a View may make through a door of its own; a PagePart reads the record only


def read_page_part_class(classdef, word, package, where):
    spec = {"word": "PagePart", "_where": where, "read": {}}
    for line in classdef.body:
        if is_docstring(line):
            continue
        name = assigned_name(line)
        if name is None:
            raise Refused("%s: a PagePart holds on = <Type>, its read fields, and kids = [ui.section(...), ...]" % where)
        if name == "on":
            if not isinstance(line.value, ast.Name):
                raise Refused("%s: PagePart %s: on = <a Type class of a package this one uses, imported>" % (where, classdef.name))
            spec["on"] = line.value.id
        elif name == "kids":
            if not isinstance(line.value, ast.List) or not 0 < len(line.value.elts) <= 4:
                raise Refused("%s: PagePart %s: kids = [ui.section(title=\"...\", ...), ...], 1 to 4" % (where, classdef.name))
            spec["kids"] = line.value.elts
        elif name in ("page", "word", "_where", "read"):
            raise Refused("%s: PagePart %s: %s is no read field; its sections are kids = [...]" % (where, classdef.name, name))
        elif isinstance(line.value, ast.Call) and getattr(line.value.func, "id", None) in PAGE_PART_CALLS:
            raise Refused("%s: PagePart %s: %s reads through %s(...); a page part reads the record it is on only" % (where, classdef.name, name, line.value.func.id))
        else:
            spec["read"][name] = line.value
    if "on" not in spec or "kids" not in spec:
        raise Refused("%s: PagePart %s needs on and kids" % (where, classdef.name))
    package.contributions[classdef.name] = spec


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
            entry[name] = literal(line.value, where)                  # catalog's nav part (compiler.check_views), never a list here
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
    # view.catalog.json, part collection), checked whole by compiler.check_views against the installed catalog, never a list here:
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
        if key in words["labels"] or key in words:
            raise Refused("%s: Words %s: %s declared twice" % (where, classdef.name, key))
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


# The Shell's colour tokens, one declaration: `name = ("#light", "#dark")` (6 or 8 hex digits; an underscore in the name is a
# hyphen in CSS), and `contrast = [("fg", "bg", ratio), ...]`, the pairs the compiler checks in both themes.
HEX = re.compile(r"#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?$")


def read_colors_class(classdef, word, package, where):
    if package.colors is not None:
        raise Refused("%s: one Colors per package" % where)
    tokens, contrast = {}, None
    for line in body_lines(classdef):
        key = assigned_name(line)
        value = literal(line.value, where)
        if key == "contrast":
            if contrast is not None:
                raise Refused("%s: Colors %s: contrast declared twice" % (where, classdef.name))
            if not isinstance(value, list) or not all(isinstance(c, tuple) and len(c) == 3 and isinstance(c[0], str)
                                                      and isinstance(c[1], str) and isinstance(c[2], (int, float)) and c[2] >= 1
                                                      for c in value):
                raise Refused("%s: Colors %s: contrast is a list of (fg, bg, ratio)" % (where, classdef.name))
            contrast = [[c[0].replace("_", "-"), c[1].replace("_", "-"), c[2]] for c in value]
            continue
        name = key.replace("_", "-")
        if name in tokens:
            raise Refused("%s: Colors %s: %s declared twice" % (where, classdef.name, name))
        if not (isinstance(value, tuple) and len(value) == 2 and all(isinstance(v, str) and HEX.match(v) for v in value)):
            raise Refused("%s: Colors %s: %s is (\"#light\", \"#dark\"), each 6 or 8 hex digits" % (where, classdef.name, name))
        tokens[name] = {"light": value[0].lower(), "dark": value[1].lower()}
    if not tokens:
        raise Refused("%s: Colors %s declares no token" % (where, classdef.name))
    for fg, bg, _ in contrast or []:
        for t in (fg, bg):
            if t not in tokens:
                raise Refused("%s: Colors %s: contrast names %s, which is not declared" % (where, classdef.name, t))
    package.colors = {"tokens": tokens, "contrast": contrast or []}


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
# check_where (core/api/automations.py, what GET /v1/find takes) and held to the core's MAX_CONDITIONS; lim: 1 to HOME_LIM.
HOME_BLOCKS, HOME_LIM = 12, 50
# What a block may hold and how it draws (its types, keys, texts, shown fields, cover, clamp ...) is the view catalog's (Shell's
# view.catalog.json, part collection, checked whole by compiler.check_views against the installed catalog), never a list here:
# a new Shell look needs no pkg change. Checked here only what the catalog cannot know: each kind is a Type of the package, each
# where is one the core takes, lim within HOME_LIM.


def core_where_problem(w):
    """the core's own verdict on a find's where (None: the core takes it): core/api/automations.py check_where, as GET /v1/find"""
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
    first that does not; its shape is the view catalog's (compiler.check_views)"""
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


def read_mapping_class(classdef, word, package, where):
    from .automations import read_mapping
    package.mappings[classdef.name] = read_mapping(classdef, where)


DECLARATION_KEY = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)*(:[^\s]{1,200}|:[A-Z]{3,7} /[^\s]{0,199})?$")   # core.depth, account.new:meetings,
                                         # and the one spaced form the core reads, web.route:GET /api/x


# an Entry's view.tree keys; a seeded ViewWords record's tree holds the same words, never link, role, sub, wait or answer (which
# name a link, a field or a fact kind): pkg/compiler.py check_view_words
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


def read_seeded_class(classdef, word, package, where):
    """`class OurWords(Seeded): kind = ViewWords; inside = OurCollection; body = {...}`: one record the package seeds, of a Type it
    declares or uses, filed in one of its own Collections and granted to no one else, so only who may see that Collection sees it
    (core/sql/05-access.sql: sight passes through filing). body is a literal dict of that Type's fields; pkg/compiler.py checks
    them. Its key is record:<folder>/<class name, hyphenated>. public = True (never with once): that one record is seen by
    everyone (see ["all"]), as a page web.host serves to anyone; the access plan says it per record."""
    spec = {}
    for line in body_lines(classdef):
        name = assigned_name(line)
        if name in ("kind", "inside"):
            if not isinstance(line.value, ast.Name):
                raise Refused("%s: Seeded %s: %s names a class" % (where, classdef.name, name))
            spec[name] = line.value.id
        elif name == "body":
            spec[name] = seeded_literal(line.value, package, where)
            if not isinstance(spec[name], dict) or not spec[name]:
                raise Refused("%s: Seeded %s: body is a dict of the Type's fields" % (where, classdef.name))
        elif name == "once":
            if literal(line.value, where) is not True:
                raise Refused("%s: Seeded %s: once = True or absent" % (where, classdef.name))
            spec[name] = True
        elif name == "owns":
            spec[name] = literal(line.value, where)
        elif name == "public":
            if literal(line.value, where) is not True:
                raise Refused("%s: Seeded %s: public = True or absent" % (where, classdef.name))
            spec[name] = True
        else:
            raise Refused("%s: a Seeded holds kind, inside, body, once, owns and public" % where)
    if spec.get("public") and spec.get("once"):     # public: the package keeps the record as it ships it, so every install
        raise Refused("%s: Seeded %s: public = True only without once: a record everyone sees is the package's, written by "
                      "every install, never one a person then steers" % (where, classdef.name))
    if "owns" in spec:
        owns = spec["owns"]
        if not spec.get("once") or not isinstance(owns, list) or not owns or not all(isinstance(f, str) and f in spec.get("body", {}) for f in owns):
            raise Refused('%s: Seeded %s: owns = ["<a field of its body>", ...], only with once = True: the fields the package '
                          'keeps writing after the first install' % (where, classdef.name))
    if set(spec) - {"once", "owns", "public"} != {"kind", "inside", "body"}:
        raise Refused("%s: Seeded %s needs kind, inside and body" % (where, classdef.name))
    package.seeded[classdef.name] = spec


def read_declaration_class(classdef, word, package, where):
    """`class Depth(Declaration): key = "core.depth"; value = 1`: one key the package declares to the core, which the core
    reads from the Setup landed on "all". A key is the package's alone: the core refuses a landing that declares a key
    another landed Setup holds."""
    spec = {}
    for line in body_lines(classdef):
        name = assigned_name(line)
        if name not in ("key", "value"):
            raise Refused("%s: a Declaration holds key and value" % where)
        spec[name] = literal(line.value, where)
    if set(spec) != {"key", "value"}:
        raise Refused("%s: Declaration %s needs key and value" % (where, classdef.name))
    if not isinstance(spec["key"], str) or not DECLARATION_KEY.match(spec["key"]):
        raise Refused("%s: a declaration key is dotted lowercase words, then optionally :<name> or :<METHOD> <path>" % where)
    if any(d["key"] == spec["key"] for d in package.declarations.values()):
        raise Refused("%s: %s is declared twice" % (where, spec["key"]))
    package.declarations[classdef.name] = spec


SEED_KEY_TEXT = re.compile(r"^[a-z][a-z0-9_-]*(:[A-Za-z0-9_./-]+)+$")


def read_group_class(classdef, word, package, where):
    """`class Writers(Group): key = "meetings:group"`: a group the package makes and holds, at key = the running brain's
    record it adopts in place (else group:<folder>/<name>); name = what it is called (else the class name); text = who its members
    are and what its key space holds, kept on the record. Persons are added by their own consent or by the operator, never by
    the package. members = ["@automation"] puts THIS package's own automation identity in
    its own Group, and nothing else: no id, no other token. The compiler refuses it when the package has no automation identity
    (compiler.group_members), the install when the Group is another package's (install.check_group_members); the membership is
    the package's own record, ended by the next install that drops the token and by uninstall."""
    spec = {}
    for line in body_lines(classdef):
        name = assigned_name(line)
        if name not in ("key", "name", "text", "members"):
            raise Refused("%s: a Group holds key, name, text and members" % where)
        spec[name] = literal(line.value, where)
        if name == "text" and not (isinstance(spec[name], str) and 0 < len(spec[name]) <= 1000):
            raise Refused("%s: a Group's text says who its members are, in at most 1000 characters" % where)
    if "key" in spec and not (isinstance(spec["key"], str) and SEED_KEY_TEXT.match(spec["key"])):
        raise Refused("%s: a Group's key is a seed key such as meetings:group" % where)
    if spec.get("key") in ("operator:group",):
        raise Refused("%s: operator:group is the core's, never a package's" % where)
    if "members" in spec:
        if spec["members"] != [AUTOMATION_MEMBER]:
            raise Refused('%s: a Group\'s members is ["%s"] alone, this package\'s own automation identity: a person joins by '
                          "their own consent or the operator's press, never by the package" % (where, AUTOMATION_MEMBER))
        if isinstance(spec.get("key"), str) and spec["key"].startswith(CORE_GROUP_KEYS):
            raise Refused("%s: %s is a core access group: no package puts a member in it" % (where, spec["key"]))
    package.groups[classdef.name] = spec


AUTOMATION_MEMBER = "@automation"           # a Group's members: this package's own automation identity, the one token
CORE_GROUP_KEYS = ("operator:", "core:", "worker:", "group:audiences/", "account-group:", "all:", "everyone:")   # the core's own groups and the
# audiences' (compiler.audiences_of): who is in them is the core's or the operator's, never a package's


READERS = {
    **{word: read_vocabulary for word in VOCABULARY},
    "Flow": read_flow_class,
    "Connection": read_connection_class,
    "Automation": read_automation_class,
    "Mapping": read_mapping_class,
    "Shape": read_shape,
    "NodeFact": read_node_fact,
    "Tool": read_tool_class,
    "View": read_view_class,
    "Component": read_component_class,
    "Entry": read_entry_class,
    "Columns": read_columns_class,
    "PagePart": read_page_part_class,
    "Words": read_words_class,
    "Colors": read_colors_class,
    "Declaration": read_declaration_class,
    "Group": read_group_class,
    "Seeded": read_seeded_class,
    "StepTemplate": None,           # read before every other class, by pkg/templates.py: see load()
}
WORDS = set(READERS) | INSIDE_A_CLASS | {"Key"}         # every word `from pkg import` may name


# ── What is read ───────────────────────────────────────────────────────────────────────────────────────────────────────────

class ClassSpec:
    """A Type, Shape or NodeFact as written: its fields in order, and its Meta."""
    def __init__(self, name, base, package):
        self.name, self.base, self.pkg = name, base, package
        self.members = []      # (attr, "field" | "access" | "drop", payload), in written order
        self.meta = {}
        self.doc = None


class PackageSpec:
    def __init__(self, name, files):
        self.dir, self.files = name, files
        self.line = None       # the Package(...) arguments
        self.source = b""
        self.imports = {}      # local name -> (package dir, class name)
        self.markers = set()   # the words imported from pkg
        self.classes = {}      # Types, in written order
        self.shapes = {}
        self.node_facts = {}
        self.vocab = {}        # Base's vocabulary: name -> (word, {key: literal})
        self.tools = {}
        self.views = {}
        self.components = {}
        self.flows = {}
        self.connections = {}
        self.automations = {}
        self.mappings = {}
        self.entries = {}      # sidebar entries, in written order
        self.contributions = {}  # Columns and PagePart: what it adds to another package's list or page (pkg/contributions.py)
        self.words = None      # the words it puts on screen itself (the Shell's)
        self.colors = None     # its colour tokens (the Shell's only)
        self.declarations = {}  # what it declares to the core: class name -> {"key": str, "value": literal}
        self.groups = {}        # its own Groups: class name -> {"key": str, "name": str}
        self.text_files = []    # (path, where): every text_file a Seeded body reads, each a file the release carries
        self.seeded = {}        # the records it seeds into its own Collections: class name -> {"kind", "inside", "body"}
        self.lists = {}         # its named lists of literals: NAME -> [value, ...], read by its automations' conditions
        self.templates = {}     # its StepTemplates: class name -> templates.TemplateSpec (pkg/templates.py)
        self.seeded_bodies = {} # its Seeded classes' bodies as written: class name -> {field: node}, for <Seeded>.<field> (pkg/seededread.py)
        self.resolve_seeded = None
        self.unexpanded = []    # Tools and Automations using another package's StepTemplate or Seeded, left unread by a load with no resolver


# ── Reading a package ──────────────────────────────────────────────────────────────────────────────────────────────────────

def load(name, files, templates=None, seeded=None):
    """name: the package's folder name; files: {path inside the package: bytes}, package.py among them. templates(package, class)
    gives another package's StepTemplate, and seeded(package, class) another package's Seeded body (the compile's Packages passes
    both); without them, a Tool or Automation that uses one is left unread (package.unexpanded): enough for what needs only the
    Package(...) line."""
    source = files.get("package.py")
    if source is None:
        raise Refused("%s: no package.py" % name)
    if isinstance(source, str):
        source = source.encode()
    try:
        tree = ast.parse(source, name + "/package.py")
    except SyntaxError as e:
        raise Refused("%s/package.py: %s (line %s)" % (name, e.msg, e.lineno))

    package = PackageSpec(name, files)
    package.source = source
    from .declarations import expand_modules, expand_relations
    package.modules = set()
    expand_modules(tree, package)
    package.resolve_template = templates
    package.resolve_seeded = seeded
    seen = set()
    keys = read_keys(tree, name)                     # NAME = Key(...): each NAME(value) is read as the key dict it stands for
    graph = any(isinstance(n, ast.ImportFrom) and n.module == "pkg" and
                any(a.name in ("Relation", "Reverse") for a in n.names) for n in tree.body)
    checked = copy.deepcopy(tree) if keys or graph else tree
    package.relations = {}
    if graph:
        expand_relations(tree, package)
    expand_keys(tree, keys, name)
    from .seededread import seeded_bodies
    package.seeded_bodies = seeded_bodies(tree)      # before any class: a step may read one declared below it
    read_templates(tree, package, name)              # after the Keys: a template's steps may name one
    for statement in tree.body:
        where = "%s line %d" % (name, getattr(statement, "lineno", 0))
        if is_docstring(statement):
            continue
        if isinstance(statement, ast.ImportFrom) and statement.level == 1:
            read_module(statement, package, files, seen, where)
        elif isinstance(statement, ast.ImportFrom):
            read_import(statement, package, where)
        elif is_package_line(statement):
            package.line = read_package_line(statement.value, where)
        elif is_key_line(statement):
            continue
        elif is_list_line(statement):
            name = assigned_name(statement)
            if name in package.lists:
                raise Refused("%s: %s declared twice" % (where, name))
            package.lists[name] = read_list(statement.value, where)
        elif isinstance(statement, ast.ClassDef):
            if statement.name in seen:
                raise Refused("%s: %s declared twice" % (where, statement.name))
            seen.add(statement.name)
            read_class(statement, package, where)
        else:
            raise Refused(where + ": a package.py holds imports, classes, NAME = [...] lists, NAME = Key(...) and `package = Package(...)` only")

    if package.line is None:
        raise Refused(name + ": no `package = Package(...)`")
    clash = set(keys) & (seen | set(package.lists))
    if clash:
        raise Refused("%s: %s names both a Key and a class or list" % (package.dir, ", ".join(sorted(clash))))
    for owner, attr in package.relations:
        if owner not in package.classes:
            raise Refused(f"{name}.{owner}.{attr}: only a record type declares relations")
    check_imports(checked, package)
    check_entries(package)
    return package


MODULE_CLASSES = ("Connection",)   # what a package's own module may hold: one place per outside service, its Connection


def read_module(statement, package, files, seen, where):
    """`from .<module> import X, Y`: a module of the package's own (<module>.py beside package.py) that holds only its docstring,
    `from pkg import ...` and Connection classes; each name imported is read as if declared in package.py."""
    module = statement.module or ""
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,40}", module):
        raise Refused(where + ": from .<module> import ...: a module name in lower case")
    source = files.get(module + ".py")
    if source is None:
        raise Refused("%s: no %s.py beside package.py" % (where, module))
    if isinstance(source, str):
        source = source.encode()
    try:
        tree = ast.parse(source, package.dir + "/" + module + ".py")
    except SyntaxError as e:
        raise Refused("%s/%s.py: %s (line %s)" % (package.dir, module, e.msg, e.lineno))
    package.__dict__.setdefault("modules", set()).add(module + ".py")   # sent with package.py, read as its own
    wanted, classes = {a.name for a in statement.names}, {}
    for st in tree.body:
        at_ = "%s/%s.py line %d" % (package.dir, module, getattr(st, "lineno", 0))
        if is_docstring(st):
            continue
        if isinstance(st, ast.ImportFrom) and st.module == "pkg" and st.level == 0:
            read_import(st, package, at_)
        elif isinstance(st, ast.ClassDef) and len(st.bases) == 1 and getattr(st.bases[0], "id", None) in MODULE_CLASSES:
            classes[st.name] = st
        else:
            raise Refused(at_ + ": a package's module holds its docstring, `from pkg import ...` and %s classes only"
                          % ", ".join(MODULE_CLASSES))
    for name in sorted(wanted):
        if name not in classes:
            raise Refused("%s: %s.py has no %s" % (where, module, name))
        if name in seen:
            raise Refused("%s: %s declared twice" % (where, name))
        seen.add(name)
        read_class(classes[name], package, "%s/%s.py line %d" % (package.dir, module, classes[name].lineno))


def read_import(statement, package, where):
    for alias in statement.names:
        if alias.name == "*":
            raise Refused(where + ": import each name you use; never `import *`")
        local = alias.asname or alias.name
        if statement.module == "pkg":
            if alias.name not in WORDS:
                raise Refused("%s: pkg has no %s" % (where, alias.name))
            package.markers.add(local)
        else:
            package.imports[local] = (statement.module.split(".")[-1], alias.name)


def is_package_line(statement):
    return isinstance(statement, ast.Assign) and assigned_name(statement) == "package"


LIST_NAME = re.compile(r"[A-Z][A-Z0-9_]*")


def is_list_line(statement):
    return bool(assigned_name(statement)) and LIST_NAME.fullmatch(assigned_name(statement)) is not None


KEY_MORE = ("via", "by")      # what a key dict may say after its prefix, in this order


def is_key_line(statement):
    return (is_list_line(statement) and isinstance(statement.value, ast.Call)
            and isinstance(statement.value.func, ast.Name) and statement.value.func.id == "Key")


def key_text(node, where, what):
    value = literal(node, where)
    if not (isinstance(value, str) and value):
        raise Refused("%s: a Key's %s is text" % (where, what))
    return value


def key_more(node, where, what):
    """a Key's via (text) or by (text, or own_identity(): the identity the package's automations run as) -> its syntax node"""
    if what == "by" and isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "own_identity" \
            and not node.args and not node.keywords:
        return node
    return ast.Constant(key_text(node, where, what))


def read_keys(tree, dir_):
    """every top-level NAME = Key("<group key>", "<prefix>", via=?, by=?): NAME -> {"space", "prefix", "via"?, "by"?}; via and by
    as syntax nodes (by may be own_identity())"""
    keys = {}
    for statement in tree.body:
        if not is_key_line(statement):
            continue
        where, call, name = "%s line %d" % (dir_, statement.lineno), statement.value, assigned_name(statement)
        if len(call.args) != 2 or any(k.arg not in KEY_MORE for k in call.keywords):
            raise Refused(where + ': NAME = Key("<group key>", "<prefix>", via="<...>", by="<...>"), via and by optional')
        if name in keys:
            raise Refused("%s: %s declared twice" % (where, name))
        keys[name] = {"space": key_text(call.args[0], where, "group key"), "prefix": key_text(call.args[1], where, "prefix"),
                      **{k.arg: key_more(k.value, where, k.arg) for k in call.keywords}}
    return keys


def expand_keys(tree, keys, dir_):
    """each NAME(<value>, via=?, by=?) of a declared Key becomes, in place, the dict written out by hand:
    {"key": <value>, "space": seed("<group key>"), "prefix": "<prefix>", "via": ..., "by": ...}"""
    if not keys:
        return

    class Expand(ast.NodeTransformer):
        def visit_Call(self, node):
            if not (isinstance(node.func, ast.Name) and node.func.id in keys):
                return self.generic_visit(node)
            where, spec = "%s line %d" % (dir_, node.lineno), keys[node.func.id]
            if len(node.args) != 1 or any(k.arg not in KEY_MORE for k in node.keywords):
                raise Refused("%s: a Key is called with the key's value: %s(<value>, via=?, by=?)" % (where, node.func.id))
            more = {k.arg: key_more(k.value, where, k.arg) for k in node.keywords}
            if set(more) & set(spec):
                raise Refused("%s: %s already says %s" % (where, node.func.id, ", ".join(sorted(set(more) & set(spec)))))
            more.update({k: spec[k] for k in KEY_MORE if k in spec})
            value = self.visit(node.args[0])
            space = ast.Call(func=ast.Name(id="seed", ctx=ast.Load()), args=[ast.Constant(spec["space"])], keywords=[])
            parts = [("key", value), ("space", space), ("prefix", ast.Constant(spec["prefix"]))]
            parts += [(k, copy.deepcopy(more[k])) for k in KEY_MORE if k in more]
            out = ast.Dict(keys=[ast.Constant(k) for k, _ in parts], values=[v for _, v in parts])
            for n in ast.walk(out):
                if n is not value and not hasattr(n, "lineno"):
                    ast.copy_location(n, node)
            return out

        def visit_Name(self, node):
            if node.id in keys and isinstance(node.ctx, ast.Load):
                raise Refused("%s line %d: a Key is called with the key's value: %s(<value>)" % (dir_, node.lineno, node.id))
            return node

    body = [st for st in tree.body if not is_key_line(st)]
    for st in body:
        Expand().visit(st)
    ast.fix_missing_locations(tree)


def read_list(node, where):
    """NAME = [literal, ...]: one to the core's MAX_CONDITIONS text or number values, each once (a condition list holds no more)"""
    values = literal(node, where) if isinstance(node, ast.List) else None
    if not (isinstance(values, list) and values and all(isinstance(v, (str, int, float)) and not isinstance(v, bool) for v in values)):
        raise Refused(where + ': a named list is NAME = ["<value>", ...]: text or numbers, at least one')
    if len(set(values)) != len(values):
        raise Refused(where + ": a named list holds each value once")
    cap_conditions(where, "the list", len(values))
    return values


def read_package_line(call, where):
    if not (isinstance(call, ast.Call) and getattr(call.func, "id", None) == "Package" and len(call.args) == 2):
        raise Refused(where + ': package = Package("<Name>", "<version>", ...)')
    line = {"name": literal(call.args[0], where), "version": literal(call.args[1], where)}
    for keyword in call.keywords:
        if keyword.arg not in ("uses", "files", "audience", "audiences", "rules", "serves", "identity", "provides", "catalog"):
            raise Refused("%s: Package takes uses, files, audience, audiences, rules, serves, identity, provides and catalog" % where)
        line[keyword.arg] = literal(keyword.value, where)
    # the UI kinds seam (arch-ui-kinds.md, 17 Dec 2026), read here first so a package or the Shell may declare them before
    # anything checks them (add, keep, remove): provides names a contract this package is the one source of, by role, never by
    # its name (view.catalog: the Shell's view catalog); catalog = N is the least catalog version the package's pages need
    if "provides" in line and not (isinstance(line["provides"], list) and line["provides"]
                                   and all(p in PROVIDES for p in line["provides"]) and len(set(line["provides"])) == len(line["provides"])):
        raise Refused('%s: provides = [%s], each once' % (where, ", ".join('"%s"' % p for p in PROVIDES)))
    if "catalog" in line and not (isinstance(line["catalog"], int) and not isinstance(line["catalog"], bool) and 1 <= line["catalog"] <= 10000):
        raise Refused("%s: catalog = N, the least view catalog version this package needs (a whole number from 1)" % where)
    if "serves" in line:
        if line["name"] != "Shell":
            raise Refused("%s: serves (the address the panel is served at) is the Shell's alone" % where)
        if not (isinstance(line["serves"], str) and re.fullmatch(r"/([a-z0-9-]+(/[a-z0-9-]+)*)?", line["serves"])):
            raise Refused('%s: serves is a path: "/" or "/<word>[/<word>...]"' % where)
    if "identity" in line and not (isinstance(line["identity"], str)
                                   and re.fullmatch(r"automation-identity:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", line["identity"])):
        # identity: the running brain's automation identity this package's automations run as, adopted in place (its key
        # automation-identity:<the id of the automation it was made for>), so the Grants people gave it stay valid
        raise Refused('%s: identity is the key of a running automation identity: "automation-identity:<uuid>"' % where)
    if line.get("audience", "everyone") not in AUDIENCES:
        raise Refused("%s: audience is one of %s" % (where, ", ".join(AUDIENCES)))
    if "audiences" in line:
        if line["name"].lower() != AUDIENCES_PACKAGE:
            raise Refused("%s: audiences are declared in the Audiences package only" % where)
        check_audiences(line["audiences"], where)
    if "rules" in line:
        check_rules(line["rules"], where)
    return line


PROVIDES = ("view.catalog",)   # the contracts a package may provide by role
RULES_MAX = 200    # the core's MCP instructions show a Setup's rules as one line of at most 200 characters (core/api/mcp.py _q)


def check_rules(rules, where):
    """rules = ["<what every agent that works with this package's records must do>", ...]: carried on the Setup as
    declares.rules, which every agent reads as constraints in its instructions; cut past RULES_MAX, so refused there"""
    if not (isinstance(rules, list) and rules and all(isinstance(r, str) and r.strip() for r in rules)):
        raise Refused('%s: rules = ["<one plain sentence>", ...]' % where)
    if len("; ".join(rules)) > RULES_MAX:
        raise Refused("%s: rules come to %d characters; agents see at most %d" % (where, len("; ".join(rules)), RULES_MAX))


def check_audiences(audiences, where):
    """{name: {"gets": [package, ...], "signup": "/<path>", "run_by": "operator"}}: gets is required; signup is the path a
    sign-in starts at to land in it; run_by is who adds members (today the operator's group, the default)"""
    if not isinstance(audiences, dict):
        raise Refused('%s: audiences = {"<name>": {"gets": [...], "signup": "/<path>", "run_by": "operator"}}' % where)
    paths = set()
    for name, spec in audiences.items():
        at = "%s: audience %r" % (where, name)
        if not (isinstance(name, str) and name.strip() and isinstance(spec, dict)):
            raise Refused(at + ": a name, then a mapping")
        if set(spec) - {"gets", "signup", "run_by"}:
            raise Refused(at + ": holds gets, signup and run_by only")
        if not (isinstance(spec.get("gets"), list) and spec["gets"] and all(isinstance(g, str) and g for g in spec["gets"])):
            raise Refused(at + ": gets lists the packages it gets")
        if "signup" in spec:
            path = spec["signup"]
            if not (isinstance(path, str) and re.fullmatch(r"/[a-z0-9][a-z0-9\-/]*", path)) or path in paths:
                raise Refused(at + ": signup is a path of its own, /lowercase-words")
            paths.add(path)
        if spec.get("run_by", "operator") not in RUN_BY:
            raise Refused(at + ": run_by is one of " + ", ".join(RUN_BY))


AUDIENCES = ("everyone",)      # who a package is for, as its package.py declares it


def read_templates(tree, package, name):
    """every StepTemplate of the package, read first so a Tool may use one declared below it (pkg/templates.py)"""
    from .templates import read_template, check_template
    for statement in tree.body:
        if isinstance(statement, ast.ImportFrom) and statement.level == 0:
            read_import(statement, package, "%s line %d" % (name, statement.lineno))
    for statement in tree.body:
        if isinstance(statement, ast.ClassDef) and len(statement.bases) == 1 and getattr(statement.bases[0], "id", None) == "StepTemplate":
            package.templates[statement.name] = read_template(statement, package, "%s line %d" % (name, statement.lineno))
    for template in package.templates.values():
        check_template(template, package)


def read_class(classdef, package, where):
    if len(classdef.bases) != 1 or not isinstance(classdef.bases[0], ast.Name) or classdef.keywords or classdef.decorator_list:
        raise Refused(where + ": a class has exactly one base, named plainly")
    base = classdef.bases[0].id
    if base == "StepTemplate":
        return                                          # read by read_templates
    if base in ("Tool", "Automation"):
        from .templates import uses_any, expand_class, needs_resolver, steps_of
        from .seededread import read_steps, Unresolved
        try:
            read_steps(steps_of(classdef) or [], package, where)    # <Seeded>.<field>: its text (pkg/seededread.py)
            if uses_any(classdef):
                if needs_resolver(classdef, package):
                    raise Unresolved(classdef.name)
                expand_class(classdef, package, package.resolve_template, where)
        except Unresolved:
            package.unexpanded.append(classdef.name)
            return
    reader = READERS.get(base)
    if reader:
        reader(classdef, base, package, where)
    else:
        package.classes[classdef.name] = read_fields_class(classdef, base, package, where)


# ── Fields: a Type's, a Shape's or a NodeFact's ────────────────────────────────────────────────────────────────────────────

FIELD_WORDS = {"Field", "List", "Ref"}


def read_fields_class(classdef, base, package, where):
    spec = ClassSpec(classdef.name, base, package)
    for line in classdef.body:
        line_where = "%s.%s line %d" % (package.dir, classdef.name, line.lineno)
        if is_docstring(line):
            spec.doc = line.value.value
        elif isinstance(line, ast.ClassDef) and line.name == "Meta":
            spec.meta = read_meta(line, line_where)
        elif isinstance(line, ast.Assign) and assigned_name(line):
            spec.members.append(read_member(assigned_name(line), line.value, line_where))
        elif isinstance(line, ast.Pass):
            continue
        else:
            raise Refused(line_where + ": a class holds a docstring, fields, access and a Meta")
    return spec


def read_member(attr, value, where):
    if isinstance(value, ast.Constant) and value.value is None:
        return (attr, "drop", None)                                       # drop an inherited field
    if attr == "flow" and isinstance(value, ast.Name):
        return (attr, "flow", value.id)                                   # the Flow the Type's records move through
    word = getattr(getattr(value, "func", None), "id", None)
    if word == "Access":
        return (attr, "access", read_access(value, where))
    if word == "Field":
        _, args, keywords = call_parts(value, where)
        return (attr, "field", (args[0] if args else attr, keywords))
    if word in ("List", "Ref"):
        if len(value.args) != 1 or not isinstance(value.args[0], ast.Name):
            raise Refused("%s: %s(<a class>, ...)" % (where, word))
        keywords = {k.arg: literal(k.value, where) for k in value.keywords}
        return (attr, "field", (attr, dict(keywords, **{"_" + word.lower(): value.args[0].id})))
    raise Refused("%s: %s: a field is Field(...), List(<Shape>) or Ref(<Type>); access is Access(...)" % (where, attr))


def read_access(call, where):
    audiences = {}
    for keyword in call.keywords:
        if keyword.arg not in ("see", "change") or not isinstance(keyword.value, ast.Name):
            raise Refused(where + ": Access(see=<an Audience>, change=<an Audience>)")
        audiences["_" + keyword.arg] = [keyword.value.id]
    return audiences


def read_meta(classdef, where):
    meta = {}
    for line in body_lines(classdef):
        meta[assigned_name(line)] = literal(line.value, where)
    return meta


# ── Small helpers ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def check_imports(tree, package):
    used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id in WORDS}
    own = {n.name for n in tree.body if isinstance(n, ast.ClassDef)}     # a Type may be named as a word is (Connection): its own class
    clash = own & set(package.lists)
    if clash:
        raise Refused("%s: %s names both a class and a list" % (package.dir, ", ".join(sorted(clash))))
    missing = used - package.markers - own
    if missing:
        raise Refused("%s: uses %s without importing it from pkg" % (package.dir, ", ".join(sorted(missing))))


def body_lines(classdef):
    """a class's `name = value` lines; its docstring and pass are skipped, anything else is refused"""
    lines = []
    for line in classdef.body:
        if is_docstring(line) or isinstance(line, ast.Pass):
            continue
        if not assigned_name(line):
            raise Refused("%s line %d: only `name = literal` lines here" % (classdef.name, line.lineno))
        lines.append(line)
    return lines


def is_docstring(statement):
    return isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant) and isinstance(statement.value.value, str)


def assigned_name(statement):
    if isinstance(statement, ast.Assign) and len(statement.targets) == 1 and isinstance(statement.targets[0], ast.Name):
        return statement.targets[0].id
    return None


def seeded_literal(node, package, where):
    """a Seeded body: literals, and text_file("<path>") for a text kept in its own file in the package (a practice's base, say),
    so long text is data beside the code, shipped in the release (the path must match Package(files=...)) and read at build"""
    if isinstance(node, ast.Dict):
        return {literal(k, where): seeded_literal(v, package, where) for k, v in zip(node.keys, node.values)}
    if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "text_file":
        if len(node.args) != 1 or node.keywords or not isinstance(node.args[0], ast.Constant) or not isinstance(node.args[0].value, str):
            raise Refused('%s: text_file("<path inside the package>")' % where)
        path = node.args[0].value
        if path.startswith("/") or ".." in path.split("/"):
            raise Refused("%s: text_file names a path inside the package" % where)
        package.text_files.append((path, where))   # checked again on the whole package at compile: never shipped as ""
        if all(name.endswith(".py") for name in package.files):
            return ""                          # disk.files' first pass reads only the .py sources, to learn Package(files=...)
        if path not in package.files:
            raise Refused("%s: text_file %s: no such file in the package (list it in Package(files=...))" % (where, path))
        text = package.files[path]
        return (text.decode() if isinstance(text, bytes) else text).strip()
    return literal(node, where)


def now_value(node, where, units=("days", "minutes")):
    """now() -> {"now": "time"}: the time the step runs, by the server's own clock, never the caller's. now(days=N) ->
    {"now": "time", "plus_days": N}, now(minutes=N) -> {"now": "time", "plus_minutes": N}: that far ahead, N a whole number, at
    least 1, one unit only (the core's Limits record holds the top). units: the ones the place takes (a Tool's: minutes only)"""
    given = {k.arg: k.value for k in node.keywords}
    if node.args or None in given or set(given) - set(units) or len(given) > 1:
        raise Refused("%s: now(), or now(%s=<a whole number>): one of them, keywords only" % (where, "=N) or now(".join(units)))
    out = {"now": "time"}
    for unit, value in given.items():
        n = value.value if isinstance(value, ast.Constant) else None
        if not (type(n) is int and n >= 1):
            raise Refused("%s: now(%s=N): N is a whole number, at least 1" % (where, unit))
        out["plus_" + unit] = n
    return out


def literal(node, where):
    try:
        return ast.literal_eval(node)
    except Exception:
        raise Refused("%s: only literals are allowed (line %d)" % (where, getattr(node, "lineno", 0)))


def call_parts(node, where):
    """Field(<name>?, key=literal, ...) -> ("Field", [args], {keywords})"""
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)):
        raise Refused("%s: expected a call (line %d)" % (where, getattr(node, "lineno", 0)))
    return node.func.id, [literal(a, where) for a in node.args], {k.arg: literal(k.value, where) for k in node.keywords}

