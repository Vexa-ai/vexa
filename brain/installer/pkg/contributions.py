"""pkg.contributions · the extension points Columns and PagePart: what a package adds to another package's list or record page,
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

The slot field is a Field(values=[...]) and part a free shape, so a later extension point (planned: slot "fields", a package's
fields on another package's Type, e.g. Meetings' on Calls' Meeting and Transcript) is one more value and one more part shape,
with no migration of the records already written.

Filed in the contributor's own Setup and seen by all, as its Kinds and automations are. Removal: an install whose release no longer
declares a contribution ends it (contributions.retire); `pkg uninstall` ends every contribution of the release it ends; and
the Shell draws one only while its package's Installed record is live and names the release it was written by.

Merged limits (the target's own and every contribution together): at most JOINED_MAX joined columns on one list, each column key
once; each section title once on one page. Checked here against the target's own and this package's other contributions, at install
against every other package's live ones (contributions.check_installed), and by the Shell again when it draws.
"""
import ast
import json

from .load import JOINED_MAX, Refused

KIND = "Contribution"                                   # the Shell's Type: one kind, a slot field
SLOTS = {"Columns": "columns", "PagePart": "section"}   # planned: "fields"
FIELDS = {"slot", "on", "part", "package", "layer", "release"}
ORDER = 39                                              # written with the seeded records, after the Types and the Setup


def contribution_type(packages, where):
    """the Shell's Contribution Type, checked to hold what a contribution writes; refused when the Shell declares none"""
    from .compiler import type_body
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
    from .compiler import uses_closure
    if name not in package.imports:
        raise Refused("%s: %s = %s, which is not imported: an extension point addresses a class of a package this one uses (each layer names only layers below it)" % (where, what, name))
    folder, original = package.imports[name]
    if folder not in uses_closure(packages, package):
        raise Refused("%s: %s = %s comes from %s, which this package does not use: each layer names only layers below it" % (where, what, name, folder))
    return packages.get(folder), original


def record_type(packages, package, name, where, what):
    """a Type with records named by a contribution, its own or one of a package it uses: (its PackageSpec, its fields)"""
    from .compiler import type_body, uses_closure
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
    from .compiler import read_finder, type_finder, views_by_type
    from .view import _page_expr, projection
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
    from .compiler import add, hyphenated, layer_of_package, seed, setup_key, setup_version
    if not package.contributions:
        return []
    where0 = package.dir
    if "Shell" not in (package.line.get("uses") or {}):
        raise Refused("%s: an extension point (Columns, PagePart) is drawn by the Shell: add Shell to the package's uses" % where0)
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
        else:
            on, part, said = section_part(packages, package, name, spec, where)
        if said["target"] == package.line["name"]:
            raise Refused("%s: an extension point extends another package's list or page; this package's own are declared in its Entry or View" % where)
        m = merged.setdefault((slot, on), {"own": said["own"], "added": []})
        for k in said["keys"]:
            clash = [n for kk, n in m["added"] if kk == k]
            if k in m["own"] or clash:
                raise Refused("%s: %s %r is already on %s (%s): each is there once" % (
                    where, "column" if slot == "columns" else "section", k, on, "its own" if k in m["own"] else clash[0]))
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


# ── At install (pkg/install.py calls these): the merged limits against what is live, and the ends ─────────────────────────
# install.py keeps only the call sites (the pkg split's hold: no growth in install.py, hot.py or wire.py); what the install reads
# and ends of contributions is decided here, beside what compiles them.

def installed(B, exclude_package):
    """{(slot, on): [(column key or section title, package)]} of every live Contribution the install wrote (an installer's, not
    ended), of every package but this one"""
    from .install import as_dict, installers
    who = installers(B)
    out = {}
    for record in B.of_kind(KIND) or []:
        if not record or record.get("ended") or record.get("by") not in who:
            continue
        body = as_dict(record["body"])
        if body.get("package") == exclude_package or not isinstance(body.get("part"), dict):
            continue
        names = names_of(body)
        if names is None:
            continue
        out.setdefault((body["slot"], body.get("on")), []).extend((n, body.get("package")) for n in names if isinstance(n, str))
    return out


def names_of(body):
    """what a contribution puts on its list or page that must be there once: its column keys, or its section titles; None for a
    slot that has none"""
    part = body.get("part") or {}
    if body.get("slot") == "columns":
        return [c.get("key") for c in ((part.get("joined") or {}).get("columns") or []) if isinstance(c, dict)]
    if body.get("slot") == "section":
        return [(s.get("p") or {}).get("title") for s in part.get("sections") or [] if isinstance(s, dict)]
    return None


def check_installed(B, manifest, parts):
    """the merged limits, against what other packages have contributed (add_contributions checked the target's own and this
    package's): on one list at most JOINED_MAX joined columns and each key once; on one page each section title once. Read only
    when the release contributes, or draws a list or page others may contribute to."""
    mine = contributions_of(parts)
    own = {}                                            # this release's own Types: their joined keys and section titles
    for path, content in parts.items():
        if path.startswith("types/") and not path.endswith(".seed.json"):
            body = json.loads(content)
            joined = ((body.get("list_view") or {}).get("joined") or {}).get("columns") or []
            own[("columns", "type:" + body["name"])] = [c.get("key") for c in joined if isinstance(c, dict)]
            own[("section", "type:" + body["name"])] = section_titles_of((body.get("composition") or {}).get("page"))
    if not mine and not any(own.values()):
        return
    others = installed(B, manifest["package"])
    if not others:
        return
    for (slot, on), names in sorted(own.items()):
        theirs = others.get((slot, on)) or []
        clash = sorted({n for n, _ in theirs if n in names})
        if clash:
            raise Refused("%s: %s on %s: %s also added at its extension point by %s: each is there once" % (manifest["package"], slot, on,
                          ", ".join(clash), ", ".join(sorted({p for n, p in theirs if n in clash}))))
        if slot == "columns" and names and len(names) + len(theirs) > JOINED_MAX:
            raise Refused("%s: %s would draw %d joined columns with what %s add: at most %d" % (
                manifest["package"], on, len(names) + len(theirs), ", ".join(sorted({p for _, p in theirs})), JOINED_MAX))
    added = {}
    for key, body in sorted(mine.items()):
        added.setdefault((body["slot"], body["on"]), []).extend(names_of(body) or [])
    for (slot, on), names in sorted(added.items()):
        theirs = others.get((slot, on)) or []
        clash = sorted({n for n, _ in theirs if n in names})
        if clash:
            raise Refused("%s: %s %s on %s already contributed by %s: each is there once" % (
                manifest["package"], "column" if slot == "columns" else "section", ", ".join(clash), on,
                ", ".join(sorted({p for n, p in theirs if n in clash}))))
        if slot == "columns":
            target_own = target_joined(B, on)
            total = len(target_own) + len(theirs) + len(names)
            if total > JOINED_MAX:
                raise Refused("%s: %s would draw %d joined columns (its own %d, others' %d, this release's %d): at most %d" % (
                    manifest["package"], on, total, len(target_own), len(theirs), len(names), JOINED_MAX))


def section_titles_of(node):
    """the titles of every section in a compiled page"""
    out = []
    if isinstance(node, dict):
        if node.get("c") == "section" and isinstance((node.get("p") or {}).get("title"), str):
            out.append(node["p"]["title"])
        for kid in node.get("kids") or []:
            out += section_titles_of(kid)
    return out


def target_joined(B, on):
    """the joined column keys a live Type's own list draws (its list_view, as the install wrote it)"""
    from .install import as_dict
    record = B.read(on)
    body = as_dict(record["body"]) if record else {}
    return [c.get("key") for c in ((body.get("list_view") or {}).get("joined") or {}).get("columns") or [] if isinstance(c, dict)]


def retire(B, name, manifest, rep, release):
    """an upgrade ends, and never deletes, each Contribution the installed release wrote (its release record's `contributions`)
    that this one no longer declares, with a "retired by" fact; an unend brings it back (install.put). Only a record the install
    wrote at one of that release's own keys, of that package, is touched."""
    from .install import as_dict
    current = B.read("installed:" + name)
    if not current:
        return []
    old = json.loads(current["body"]).get("release")
    if not old or old == release:
        return []
    record = B.read("release:" + old)
    declared = (as_dict(record["body"]).get("contributions") or []) if record else []
    keep = set(manifest.get("contributions") or [])
    return end(B, [k for k in declared if k not in keep], "release:" + release, "install:" + release, rep, package=manifest["package"])


def end(B, keys, by, source, rep, package=None):
    """a fact "retired by <by>" and an end for each live Contribution at those keys the install wrote (of that package, when
    named)"""
    from .install import RETIRED, as_dict, installers
    who = installers(B)
    ops = []
    for key in keys:
        if not isinstance(key, str) or not key.startswith("contribution:"):
            continue
        found = B.read(key)
        record = B.get(found["id"]) if found else None
        if not record or record.get("ended") or record.get("by") not in who:
            continue
        body = as_dict(record["body"])
        if body.get("kind") != KIND or (package is not None and body.get("package") != package):
            continue
        ops.append({"op": "fact", "node": record["id"], "source": source, "body": {"kind": RETIRED, "release": by, "says": "retired by " + by}})
        ops.append({"op": "end", "id": record["id"], "reason": RETIRED})
        rep.setdefault("retired_contributions", []).append({"key": key, "id": record["id"], "release": by})
    return ops
