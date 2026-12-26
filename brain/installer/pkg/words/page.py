"""A Type's page in the release: its read, the links it draws, and whether the drawing package can draw it."""
import re

from . import catalog
from pkg.corepath import core_kinds
from pkg.read import Refused
from .contract import Misfit, _data, misfit
from .link import link_code_of
from .names import snake, uses_closure
from .view import page, projection


def add_view(packages, package, body, view_name, view):
    """A Type's View: its read becomes the Type's one projection, and its page the Type's composition."""
    where = "%s.%s" % (package.dir, view_name)
    if "Shell" not in (package.line.get("uses") or {}):
        raise Refused("%s: a View is drawn by the Shell: add Shell to the package's uses" % where)
    name = snake(view_name)
    find_read = read_finder(packages, package, where)
    if view["read"]:
        body["projections"] = {name: projection(view, where, find_read)}
    find_type = type_finder(packages, package, where)
    drawn = page(view, where, name, packages.get("shell").components, find_type, find_read)
    if drawn:
        p = (drawn.get("page") or {}).get("p") or {}
        if isinstance(p.get("up_link"), str) and re.match(r"^[A-Z][A-Za-z0-9]{0,63}$", p["up_link"]):   # a Frame's up_link named by its LinkKind (Parent)
            p["up_link"] = str(link_code_of(packages, package, p["up_link"], "%s: up_link" % where))
        body["composition"] = drawn


def read_finder(packages, package, where):
    """find(what, class name) for a read (words/view.py projection): "link", "link_code", "type" or "type_name", seen from this package"""
    def find_read(what, class_name):
        if what == "type_name":
            # links(..., kind="Deal"): a Type by its name, needing no import and so no layer dependency; a class this package
            # does see by that name must still be a Type with records
            try: found = packages.find(package, class_name)
            except Refused as e:
                if "no class" not in str(e): raise
                if class_name in core_kinds(): return class_name   # the core's own kinds (Collection): no package ships a Type of them
                known = record_types(packages, package)
                if known is not None and class_name not in known:
                    raise Refused("%s: kind=%r names no Type in any package" % (where, class_name))
                return class_name
            if found.what != "type" or found.spec.meta.get("abstract"):
                raise Refused("%s: %s is no Type with records" % (where, class_name))
            return found.name
        found = packages.find(package, class_name)
        if what == "link":
            if found.what != "LinkKind":
                raise Refused("%s: %s is no LinkKind" % (where, class_name))
            return snake(class_name)
        if what == "link_code":                   # the code the core stores on the link, so a reader matches links by it
            return found.spec["code"] if "code" in found.spec else list(found.spec["core"])
        if found.what != "type" or found.spec.meta.get("abstract"):
            raise Refused("%s: %s is no Type with records" % (where, class_name))
        return found.name
    return find_read


def type_finder(packages, package, where):
    """find_type(class name) for a page's Type props: (the Type's name, whether it is on a Flow)"""
    from .type import type_body                            # a page reads Types, and a Type draws its page

    def find_type(class_name):
        found = packages.find(package, class_name)
        if found.what != "type":
            raise Refused("%s: %s is a %s; the prop names a Type" % (where, class_name, found.what))
        if found.spec.meta.get("abstract"):
            raise Refused("%s: %s is abstract: it has no records to draw" % (where, class_name))
        return found.name, "flow" in type_body(packages, found.spec, found.package)
    return find_type


def linked_drawn(linked):
    """the names a view.linked works out from the row's links, so none needs a field: each key whose value is an object (its
    linked records' names, the newest one, their count), the count's own name, the newest one's id (opens) and <key>_<field> for each of its fields. Drawn, never
    stored, so no list orders by them"""
    out = set()
    for k, d in (linked or {}).items():
        if isinstance(d, dict):
            out.add(k)
            out |= {d[x] for x in ("count", "opens") if isinstance(d.get(x), str) and d.get(x)}
            out |= {k + "_" + x for x in (d.get("fields") or ()) if isinstance(x, str) and x}   # a linked record's own fields, drawn as <key>_<field> (the Shell's shape)
    return out


def views_by_type(package):
    """{Type name: (View name, View)}: a View shows one Type of its own package, and a Type has at most one View."""
    out = {}
    for view_name, view in package.views.items():
        where = "%s.%s" % (package.dir, view_name)
        if view["on"] == "Node":
            raise Refused("%s: a View on Node would draw a record no Type owns; no app draws substrate" % where)
        if view["on"] not in package.classes:
            raise Refused("%s: on = %s, which is no Type this package declares" % (where, view["on"]))
        if view["on"] in out:
            raise Refused("%s: a second View of %s; a Type has one" % (where, view["on"]))
        out[view["on"]] = (view_name, view)
    return out


def record_types(packages, package):
    """every Type with records in every package the compile can list (pkg.disk's files_of names them all): what a View's
    links(..., kind="<Type>") may name with no import, beside the core's own kinds. None when the compile cannot list them (an install, its packages read
    one by one from the brain): the author's compile, which lists them all, has checked the name"""
    packages = getattr(packages.files_of, "index", None) or packages      # one reading for all the targets of a run
    if getattr(packages, "record_types", None) is not None:
        return packages.record_types
    listed = getattr(packages.files_of, "names", None)
    if not listed:
        return None
    out = set()
    for folder in sorted(listed()):
        try:
            spec = packages.get(folder)
        except Refused:
            continue                                       # a package that does not load is refused by its own compile
        out.update(c.name for c in spec.classes.values() if not c.meta.get("abstract"))
    packages.record_types = out                            # once a compile
    return out


def view_words_on(packages, package, on, where):
    """a ViewWords' `on`: the name of a Type a package this one uses declares (directly or through a dependency), compiled to that
    Type's key, so a renamed Type fails here, at compile, and never draws another's words"""
    if not isinstance(on, str) or not on:
        raise Refused("%s: on names a Type" % where)
    for folder, used in sorted(uses_closure(packages, package).items()):
        cls = used.classes.get(on)
        if cls is not None and not cls.meta.get("abstract"):
            return "type:" + on
    raise Refused("%s: on = %s, which is no Type of a package %s uses" % (where, on, package.line.get("name")))


def catalog_provider(packages, package):
    """the one package providing view.catalog (by role: provides = ["view.catalog"], never by name) for this package: itself
    when it is the provider (its own catalog), else the one among those it uses, read as this copy holds them, so it is the
    version its uses resolve to. None when none does; two refuse"""
    near = [package] + [packages.get(u.lower()) for u in sorted(package.line.get("uses") or {})]
    have = [p for p in near if "view.catalog" in (p.line.get("provides") or ())]
    if len(have) > 1:
        raise Refused("%s: view.catalog is provided by %s; one package provides it" % (package.line["name"], " and ".join(p.line["name"] for p in have)))
    return have[0] if have else None


def installed_provider(package, holder):
    """the provider of view.catalog when the brain says who holds the role (an install: holder() is the installed package whose
    Installed record says provides view.catalog, loaded from its installed release, or None when none does). A package that
    provides view.catalog is its own provider only when it holds the role or no package does yet (the first provider, or a new
    version of it); any other refuses, so no package escapes the installed catalog by shipping one of its own"""
    held = holder()
    if "view.catalog" in (package.line.get("provides") or ()):
        if held is not None and held.line["name"] != package.line["name"]:
            raise Refused("%s: provides view.catalog, and %s %s is the installed provider; one package provides it"
                          % (package.line["name"], held.line["name"], held.line["version"]))
        return package
    return held


BARE_ENTRY = ("label", "kind", "reads", "icon")   # what an Entry may hold where no view.catalog provider is in reach


def check_views(packages, package, holder=None):
    """every Entry against the catalog's nav part and its view against the collection part (words/catalog.py), in this package's own compile, so a Shell that
    narrows its catalog refuses the packages that use it until they move. holder (an install, install/beside.py): the
    provider read by role from the brain; none recorded yet (Installed records before provides was kept), or a compile with no
    brain: the one among the package and its uses. No provider: an Entry with a view is refused (only the catalog checks a view's
    shape: words/screen.py keeps the cross-field rules alone). A refusal names the package, the Entry, a JSON pointer and a sentence"""
    provider = installed_provider(package, holder) if holder is not None else None
    if provider is None:
        provider = catalog_provider(packages, package)
    need = package.line.get("catalog")
    if provider is None:
        if need is not None:
            raise Refused("%s: catalog = %d, and no package it uses provides view.catalog" % (package.line["name"], need))
        for name, entry in package.entries.items():   # no catalog to read: only what an Entry is, its name, list and icon
            extra = sorted(k for k in entry if not k.startswith("_") and k not in BARE_ENTRY)
            if extra:
                raise Refused("%s: Entry %s holds %s, and no package it uses provides view.catalog, which says what an Entry may hold "
                              "beyond %s" % (package.line["name"], name, ", ".join(extra), ", ".join(BARE_ENTRY)))
            bad = _data({k: v for k, v in entry.items() if not k.startswith("_")}, "")
            if bad:
                raise Refused("%s: Entry %s at %s %s" % (package.line["name"], name, bad[0] or "/", bad[1]))
        return
    where = "%s %s" % (provider.line["name"], provider.line["version"])
    try:
        cat = catalog.read(provider.files.get(catalog.FILE))
    except Misfit as e:
        raise Refused("%s: provides view.catalog, and its %s at %s %s" % (provider.line["name"], catalog.FILE, e.pointer, e.sentence))
    missing = [part for part in catalog.PARTS if not isinstance(cat["parts"].get(part), dict)]
    if missing and package.entries:              # misfit skips a part the catalog lacks: no Entry goes unchecked that way
        raise Refused("%s: %s provides view catalog %s with no %s part, which says what an Entry and its view may hold" % (
            package.line["name"], where, cat["version"], " or ".join(missing)))
    if need is not None and need > cat["version"]:
        raise Refused("%s: catalog = %d, and %s provides view catalog %d: install a %s whose catalog is %d or more first" % (
            package.line["name"], need, where, cat["version"], provider.line["name"], need))
    for name, entry in package.entries.items():
        bad = misfit(cat, "nav", {k: v for k, v in entry.items() if not k.startswith("_")}, "")
        if bad:
            raise Refused("%s: Entry %s at %s %s (view catalog %s, %s)" % (package.line["name"], name, bad[0] or "/", bad[1], cat["version"], where))
        if isinstance(entry.get("view"), dict):
            bad = misfit(cat, "collection", entry["view"], "/view")
            if bad:
                raise Refused("%s: Entry %s at %s %s (view catalog %s, %s)" % (package.line["name"], name, bad[0], bad[1], cat["version"], where))
