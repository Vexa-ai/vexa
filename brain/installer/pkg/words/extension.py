"""The extension points Columns, PagePart and HomeBox: what a package adds to another package's list or record page, or to the
Shell's home page,
compiled to records of ONE Type the Shell declares (Contribution), so the Shell reads one kind.

Layers: Core → App (the packages folder, the shared product) → Custom (an organization's own packages, custom/packages) →
Data; each layer names only layers below it. The App↔Custom seam is the extension points: Custom extends App,
and App never names Custom (seam rule S3). So the contributor addresses the target (it imports the target's Entry or Type and
uses its package); the target never names the contributor. Nothing here changes the core: a contribution is a record like
ViewWords, written by the install alone.

    class CompanyUsageColumns(Columns):           # joined columns on another package's list
        entry = CompaniesEntry                     # an Entry of a used package, imported
        joined = {"kind": "Account", "by": "domain", "match": "domain", "columns": [{"key": "plan", "label": "Plan", "field": "plan"}]}

    class CompanyUsageSection(PagePart):          # titled sections on another package's record page
        on = Company                               # a Type of a used package, imported, that has a View
        accounts = each(links(it, About, dir="in", kind=Account), name=str(at.body.name))
        kids = [ui.section(title="Accounts", kids=[ui.thread(items=view.accounts)])]

Each becomes one record at contribution:<folder>/<class, hyphenated>, of kind Contribution:

    {"kind": "Contribution", "slot": "columns" | "section", "on": "type:<Name>", "part": {...},
     "package": "<Name>", "layer": <n>, "release": "<Name>@<version>"}

    slot columns:  part = {"joined": <the joined dict, as an Entry's view.joined>}; on = the Entry's Type (its list_view's Type)
    slot section:  part = {"sections": [<composition.v1 section nodes>], "read"?: <a projection recipe, as a View's>}; a
                   view.<field> in the sections reads {"read": "pv", "of": "/0/<field>"}: this part's own read, which the Shell
                   answers under a name of its own (never the page's pv)

    class OpenDeals(HomeBox):                     # a box on the Shell's home page
        title = "Open deals"
        kind = Deal                                # a Type of this package or one it uses, imported
        where = {"all": [{"path": "record.stage", "op": "ne", "value": "won"}]}
        number = {"sum": "monthly_value", "label": "per month"}
        split = "stage"
        rows = {"lim": 3, "order": "-monthly_value", "right": ["stage"]}

    slot home:     on = "page:home"; part = {key, kind, title, where?, number?, split?, rows?, rank?, view?}, key the class name in
                   small letters; what each may hold is the view catalog's homebox part, the fields and orders are checked here
                   against kind, and where by the core's own check. The Shell reads the number and split with GET /v1/tally and
                   the rows with GET /v1/find, as the viewer, so a box shows nothing its viewer could not open.

The slot field is a Field(values=[...]) and part a free shape, so a later extension point (planned: slot "fields", a package's
fields on another package's Type, e.g. Meetings' on Calls' Meeting and Transcript) is one more value and one more part shape,
with no migration of the records already written.

Filed in the contributor's own Setup and seen by all, as its Kinds and automations are. Removal: an install whose release no longer
declares a contribution ends it; `pkg end` ends every contribution of the release it ends; and
the Shell draws one only while its package's Installed record is live and names the release it was written by.

Merged limits (the target's own and every contribution together): at most JOINED_MAX joined columns on one list, each column key
once; each section title once on one page. Checked here against the target's own and this package's other contributions, at install
against every other package's live ones (install/beside.py), and by the Shell again when it draws.
"""
import ast
import json
import re

from pkg.read import Refused, assigned_name, body_lines, is_docstring, literal
from .names import hyphenated, layer_of_package, setup_key, setup_version, uses_closure
from .contract import misfit
from .page import catalog_provider, read_finder, type_finder, views_by_type
from . import catalog
from .screen import home_where_problem
from .part import add, seed
from .type import type_body
from .view import _page_expr, projection

JOINED_AS = ("text", "number", "when", "since")
JOINED_MAX = 6      # the most joined columns one list draws: its own and every package's contributed ones together (install/beside.py)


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
# one record of the Shell's Contribution Type (contributions_of); here only their shape is read.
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


HOME_ON = "page:home"       # what a home box is on: the Shell's home page, no Type's
HOME_PER_PACKAGE = 2        # the most home boxes one package adds
HOME_MAX = 6                # the most home boxes the home draws, every package's together (install/beside.py)
HOME_KEYS = ("title", "kind", "where", "number", "split", "rows", "rank", "view")


def read_home_box_class(classdef, word, package, where):
    spec = {"word": "HomeBox", "_where": where}
    for line in body_lines(classdef):
        name = assigned_name(line)
        if name == "kind":
            if not isinstance(line.value, ast.Name):
                raise Refused("%s: HomeBox %s: kind = <a Type class of this package or one it uses, imported>" % (where, classdef.name))
            spec["kind"] = line.value.id
        elif name in HOME_KEYS:
            spec[name] = literal(line.value, where)
        else:
            raise Refused("%s: a HomeBox holds %s" % (where, ", ".join(HOME_KEYS)))
    if "kind" not in spec or "title" not in spec:
        raise Refused("%s: HomeBox %s needs kind and title" % (where, classdef.name))
    if sum(1 for c in package.contributions.values() if c["word"] == "HomeBox") >= HOME_PER_PACKAGE:
        raise Refused("%s: HomeBox %s: a package adds at most %d boxes to the home" % (where, classdef.name, HOME_PER_PACKAGE))
    package.contributions[classdef.name] = spec


def home_key(package, name):
    """a box's key: its package's folder and its class name, in small letters, so no package's box takes another's key or one
    of the Shell's own boxes"""
    return re.sub(r"[^a-z0-9]+", "_", package.dir.lower()).strip("_") + "_" + name.lower()


def home_part(packages, package, name, spec, where):
    """a HomeBox -> (on, part): its shape checked by the view catalog's homebox part, its fields and order by its kind's Type, and its
    where by the core"""
    owner, fields = record_type(packages, package, spec["kind"], where, "kind")
    orders = type_body(packages, owner.classes[spec["kind"]], owner).get("list_orders") or []
    part = {"key": home_key(package, name), "kind": spec["kind"]}
    part.update({k: spec[k] for k in HOME_KEYS if k in spec and k != "kind"})
    provider = catalog_provider(packages, package)
    if provider is None:
        raise Refused("%s: a HomeBox is drawn by the Shell, and no package it uses provides view.catalog" % where)
    cat = catalog.read(provider.files.get(catalog.FILE))
    if "homebox" not in cat["parts"]:
        raise Refused("%s: %s's view catalog %s has no homebox part: install a Shell that draws home boxes first" % (
            where, provider.line["name"], cat["version"]))
    bad = misfit(cat, "homebox", part, "")
    if bad:
        raise Refused("%s: HomeBox %s at %s %s (view catalog %s)" % (where, name, bad[0] or "/", bad[1], cat["version"]))
    named = []
    number = part.get("number")
    if isinstance(number, dict):
        named.append(("number.sum", number["sum"]))
        spec_of = fields.get(number["sum"]) or {}
        if number["sum"] in fields and not (spec_of.get("number") or spec_of.get("integer")):
            raise Refused("%s: HomeBox %s: number sums %s, which is no number field of %s" % (where, name, number["sum"], spec["kind"]))
    if "split" in part:
        named.append(("split", part["split"]))
        spec_of = fields.get(part["split"]) or {}
        if part["split"] in fields and any(spec_of.get(k) for k in ("number", "integer", "many", "shape")):
            raise Refused("%s: HomeBox %s: split names %s, which is no text field of %s: a stage press finds by its text value" % (
                where, name, part["split"], spec["kind"]))
    rows = part.get("rows") or {}
    named += [("rows.right", f) for f in rows.get("right") or []]
    for what, f in named:
        if f not in fields:
            raise Refused("%s: HomeBox %s: %s names %s, which is no field of %s" % (where, name, what, f, spec["kind"]))
    if "order" in rows and rows["order"].lstrip("-") not in orders:
        raise Refused("%s: HomeBox %s: rows.order %s is none of %s's list orders (%s): the core orders a find only by those" % (
            where, name, rows["order"], spec["kind"], ", ".join(orders) or "none"))
    if "where" in part:
        why = home_where_problem(package, part["where"], "HomeBox %s" % name)
        if why:
            raise Refused("%s: %s" % (where, why))
    return HOME_ON, part, {"keys": [part["key"]], "own": [], "target": None}


KIND = "Contribution"                                   # the Shell's Type: one kind, a slot field
SLOTS = {"Columns": "columns", "PagePart": "section", "HomeBox": "home"}   # planned: "fields"
FIELDS = {"slot", "on", "part", "package", "layer", "release"}
ORDER = 39                                              # written with the seeded records, after the Types and the Setup


def contribution_type(packages, where):
    """the Shell's Contribution Type, checked to hold what a contribution writes; refused when the Shell declares none"""
    shell = packages.get("shell")
    cls = shell.classes.get(KIND)
    if cls is None or cls.meta.get("abstract"):
        raise Refused("%s: the Shell declares no %s Type: an extension point (Columns, PagePart) needs a Shell that reads contributions" % (where, KIND))
    if cls.meta.get("written_by") != "install":
        raise Refused("%s: the Shell's %s is not Meta written_by = \"install\"" % (where, KIND))
    fields = type_body(packages, cls, shell)["fields"]
    missing = sorted(FIELDS - set(fields))
    if missing:
        raise Refused("%s: the Shell's %s has no field %s" % (where, KIND, ", ".join(missing)))
    return fields


def target_package(packages, package, name, where, what):
    """the package and class an imported name comes from, which must be a package this one uses (directly or through one)"""
    if name not in package.imports:
        raise Refused("%s: %s = %s, which is not imported: an extension point addresses a class of a package this one uses (each layer names only layers below it)" % (where, what, name))
    folder, original = package.imports[name]
    if folder not in uses_closure(packages, package):
        raise Refused("%s: %s = %s comes from %s, which this package does not use: each layer names only layers below it" % (where, what, name, folder))
    return packages.get(folder), original


def record_type(packages, package, name, where, what):
    """a Type with records named by a contribution, its own or one of a package it uses: (its PackageSpec, its fields)"""
    for spec in [package] + [p for _, p in sorted(uses_closure(packages, package).items())]:
        cls = spec.classes.get(name)
        if cls is not None and not cls.meta.get("abstract"):
            return spec, type_body(packages, cls, spec)["fields"]
    raise Refused("%s: %s %s is no Type with records of this package or one it uses" % (where, what, name))


def columns_part(packages, package, name, spec, where):
    """a Columns -> (on, part): the Entry's Type, and its joined columns checked against the kind they read and the rows they join"""
    target, entry_name = target_package(packages, package, spec["entry"], where, "entry")
    entry = target.entries.get(entry_name)
    if entry is None:
        raise Refused("%s: entry = %s, which is no Entry of %s" % (where, spec["entry"], target.line["name"]))
    if "kind" not in entry:
        raise Refused("%s: entry = %s lists no Type (reads = %r): only a list of records takes joined columns" % (where, spec["entry"], entry.get("reads")))
    joined = spec["joined"]
    _, read_fields = record_type(packages, package, joined["kind"], where, "joined kind")
    _, row_fields = record_type(packages, target, entry["kind"], where, "the Entry's kind")
    if joined["by"] not in read_fields:
        raise Refused("%s: joined by = %s, which is no field of %s" % (where, joined["by"], joined["kind"]))
    if joined["match"] != "id" and joined["match"] not in row_fields:
        raise Refused("%s: joined match = %s, which is neither id nor a field of %s" % (where, joined["match"], entry["kind"]))
    keys = []
    for column in joined["columns"]:
        if column["field"] not in read_fields:
            raise Refused("%s: column %s reads %s, which is no field of %s" % (where, column["key"], column["field"], joined["kind"]))
        bad = sorted(set(column.get("unless", {})) - set(read_fields))
        if bad:
            raise Refused("%s: column %s: unless names %s, no field of %s" % (where, column["key"], ", ".join(bad), joined["kind"]))
        if not all(isinstance(v, list) and all(isinstance(x, str) for x in v) for v in column.get("unless", {}).values()):
            raise Refused("%s: column %s: unless = {field: [values]}" % (where, column["key"]))
        if not all(isinstance(k, str) and isinstance(v, str) and v for k, v in column.get("words", {}).items()):
            raise Refused("%s: column %s: words = {value: word}" % (where, column["key"]))
        if column["key"] in row_fields:
            raise Refused("%s: column %s is a field of %s: a joined key names no field of the rows" % (where, column["key"], entry["kind"]))
        keys.append(column["key"])
    own = ((entry.get("view") or {}).get("joined") or {}).get("columns") or []
    return "type:" + entry["kind"], {"joined": joined}, {"keys": keys, "own": [c["key"] for c in own], "target": target.line["name"]}


def section_titles(page_node):
    """the literal titles of every ui.section(...) in a View's page, as written"""
    titles = []
    for node in ast.walk(page_node) if page_node is not None else ():
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "section" \
                and getattr(node.func.value, "id", None) == "ui":
            for k in node.keywords:
                if k.arg == "title" and isinstance(k.value, ast.Constant) and isinstance(k.value.value, str):
                    titles.append(k.value.value)
    return titles


def section_part(packages, package, name, spec, where):
    """a PagePart -> (on, part): the Type whose page it adds to, its read as a projection and its sections as composition nodes"""
    target, type_name = target_package(packages, package, spec["on"], where, "on")
    if type_name not in target.classes or target.classes[type_name].meta.get("abstract"):
        raise Refused("%s: on = %s, which is no Type with records of %s" % (where, spec["on"], target.line["name"]))
    views = views_by_type(target)
    if type_name not in views:
        raise Refused("%s: on = %s, which %s draws no page of (no View)" % (where, type_name, target.line["name"]))
    find_read = read_finder(packages, package, where)
    part = {}
    if spec["read"]:
        part["read"] = projection(spec, where, find_read)
    components = packages.get("shell").components
    known = dict(spec["read"])
    known["$conn"] = ()
    sections, titles = [], []
    for kid in spec["kids"]:
        if not (isinstance(kid, ast.Call) and isinstance(kid.func, ast.Attribute) and kid.func.attr == "section"
                and getattr(kid.func.value, "id", None) == "ui"):
            raise Refused("%s: kids holds ui.section(...) only: a page part adds whole sections" % where)
        title = next((k.value.value for k in kid.keywords if k.arg == "title" and isinstance(k.value, ast.Constant)
                      and isinstance(k.value.value, str) and k.value.value.strip()), None)
        if title is None:
            raise Refused("%s: every section a page part adds has a title, a literal text" % where)
        if title in titles:
            raise Refused("%s: section %r twice" % (where, title))
        titles.append(title)
        sections.append(_page_expr(kid, where, components, known, type_finder(packages, package, where)))
    part["sections"] = sections
    own = section_titles(views[type_name][1].get("page"))
    return "type:" + type_name, part, {"keys": titles, "own": own, "target": target.line["name"]}


def add_contributions(packages, package, parts):
    """every Columns and PagePart of the package, each one Contribution record filed in its Setup. Returns the keys written."""
    if not package.contributions:
        return []
    where0 = package.dir
    if "Shell" not in (package.line.get("uses") or {}):
        raise Refused("%s: an extension point (Columns, PagePart, HomeBox) is drawn by the Shell: add Shell to the package's uses" % where0)
    fields = contribution_type(packages, where0)
    allowed = (fields.get("slot") or {}).get("values") or []
    layer = layer_of_package(packages, package)
    release = "%s@%s" % (package.line["name"], package.line["version"])
    merged = {}                                         # (slot, on) -> {"own": [...], "added": [(key, class name)]}
    keys = []
    for name, spec in package.contributions.items():
        where = "%s.%s" % (package.dir, name)
        slot = SLOTS[spec["word"]]
        if slot not in allowed:
            raise Refused("%s: the Shell's %s takes no slot %r (its slots: %s)" % (where, KIND, slot, ", ".join(allowed)))
        if slot == "columns":
            on, part, said = columns_part(packages, package, name, spec, where)
        elif slot == "home":
            on, part, said = home_part(packages, package, name, spec, where)
        else:
            on, part, said = section_part(packages, package, name, spec, where)
        if said["target"] == package.line["name"]:
            raise Refused("%s: an extension point extends another package's list or page; this package's own are declared in its Entry or View" % where)
        m = merged.setdefault((slot, on), {"own": said["own"], "added": []})
        for k in said["keys"]:
            clash = [n for kk, n in m["added"] if kk == k]
            if k in m["own"] or clash:
                raise Refused("%s: %s %r is already on %s (%s): each is there once" % (
                    where, {"columns": "column", "home": "home box"}.get(slot, "section"), k, on, "its own" if k in m["own"] else clash[0]))
            m["added"].append((k, name))
        if slot == "columns" and len(m["own"]) + len(m["added"]) > JOINED_MAX:
            raise Refused("%s: %s would draw %d joined columns, its own %d and %d added: at most %d" % (
                where, on, len(m["own"]) + len(m["added"]), len(m["own"]), len(m["added"]), JOINED_MAX))
        body = {"kind": KIND, "slot": slot, "on": on, "part": part, "package": package.line["name"], "layer": layer, "release": release}
        unknown = sorted(set(body) - {"kind"} - set(fields))
        if unknown:
            raise Refused("%s: the Shell's %s has no field %s" % (where, KIND, ", ".join(unknown)))
        key = "contribution:%s/%s" % (package.dir, hyphenated(name))
        add(parts, "contributions/%s.json" % hyphenated(name), body, seed(key, ORDER, inside=["@seed:" + setup_key(package)]))
        keys.append(key)
    if "setup.json" not in parts:                        # filed in the Setup: a package with nothing else still gets one
        setup = {"kind": "Setup", "name": package.line["name"], "version": setup_version(package)}
        add(parts, "setup.json", setup, seed(setup_key(package), 35))
    return sorted(keys)


def contributions_of(parts):
    """{key: body} of the Contribution records a compiled release writes"""
    out = {}
    for path, content in parts.items():
        if path.startswith("contributions/") and not path.endswith(".seed.json"):
            out[json.loads(parts[path + ".seed.json"])["key"]] = json.loads(content)
    return out


def names_of(body):
    """what a contribution puts on its list or page that must be there once: its column keys, or its section titles; None for a
    slot that has none"""
    part = body.get("part") or {}
    if body.get("slot") == "columns":
        return [c.get("key") for c in ((part.get("joined") or {}).get("columns") or []) if isinstance(c, dict)]
    if body.get("slot") == "section":
        return [(s.get("p") or {}).get("title") for s in part.get("sections") or [] if isinstance(s, dict)]
    if body.get("slot") == "home":
        return [part.get("key")]
    return None


def section_titles_of(node):
    """the titles of every section in a compiled page"""
    out = []
    if isinstance(node, dict):
        if node.get("c") == "section" and isinstance((node.get("p") or {}).get("title"), str):
            out.append(node["p"]["title"])
        for kid in node.get("kids") or []:
            out += section_titles_of(kid)
    return out
