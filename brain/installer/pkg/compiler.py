"""pkg.compiler · one package -> its release: every part the install writes, and a manifest of their hashes.

The idea in one paragraph
-------------------------
load.py reads a package.py into named pieces: Types, Shapes, Base's vocabulary, node facts, tools, views and components. This
module turns them into the JSON the core already understands. A Type is folded along its bases into one Type body, so the core
never learns about inheritance. A View becomes the Type's projection and page. A tool becomes a Tool node in the package's own
Setup. Base also gets its collections and the facts any record may carry; the Shell gets its components. The release ends with
release.json: what is in it, and the sha256 of every part. Any refusal and nothing is produced.

    compile_package(files_of, name) -> {path: bytes}
    files_of(name) -> {path inside the package: bytes}, or None when there is no such package
"""
import fnmatch
import hashlib
import json
import re
from dataclasses import dataclass
HEAD_TIMES = ("at", "seq")   # a record's own times, read from its head, never its body (Shell host.js HEAD)

from .load import BASE, Refused, cap_conditions, cap_when, load


# ── Finding what a name means ──────────────────────────────────────────────────────────────────────────────────────────────

@dataclass
class Found:
    """What a name means inside a package: what it is, the package that declares it, its own name there, and how it reads."""
    what: str          # "type", "shape", "flow", "connection", "mapping", or a vocabulary word: "LinkKind", "Collection", "Audience", "Act"
    package: object    # the PackageSpec that declares it
    name: str
    spec: object


class PrecompileSources:
    """One local validation pass only. Cache immutable file bytes, never a plan
    or any installed data. Each target still gets its own fresh compiler."""
    def __init__(self, sources):
        self.sources = sources
        self.folders = tuple(sources.names())
        self.files = {}
        self.index = Packages(self)

    def names(self):
        return self.folders

    def __call__(self, folder):
        if folder not in self.files:
            self.files[folder] = self.sources(folder)
        files = self.files[folder]
        return dict(files) if files is not None else None


class Packages:
    """The packages one compile can see, by folder name, each loaded on first use."""

    def __init__(self, files_of):
        self.files_of = files_of
        self.loaded = {}

    def get(self, folder):
        if folder not in self.loaded:
            files = self.files_of(folder)
            if not files:
                raise Refused("no package %s" % folder)
            self.loaded[folder] = load(folder, files, templates=lambda used, name: self.get(used).templates.get(name),
                                       seeded=lambda used, name: self.get(used).seeded_bodies.get(name))
        return self.loaded[folder]

    def find(self, package, name):
        """A class this package declares, or one it imports from another package."""
        if name in package.classes:
            return Found("type", package, name, package.classes[name])
        if name in package.shapes:
            return Found("shape", package, name, package.shapes[name])
        if name in package.vocab:
            word, spec = package.vocab[name]
            return Found(word, package, name, spec)
        for what, declared in (("flow", package.flows), ("connection", package.connections), ("mapping", package.mappings)):
            if name in declared:
                return Found(what, package, name, declared[name])
        if name in package.imports:
            folder, original = package.imports[name]
            return self.find(self.get(folder), original)
        raise Refused("%s: no class %s, here or imported" % (package.dir, name))

    def base_vocabulary(self, word):
        """every class of one vocabulary word Base declares: {name: spec}"""
        return {name: spec for name, (w, spec) in self.get(BASE).vocab.items() if w == word}


# ── Types ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────

META = {"retired_fields", "abstract", "strict", "key", "key_prefix", "icon", "sourced", "written_by", "read_from", "title"}   # sourced: drawn stale once a record it is About changes after it   # icon: the one its sidebar entry and pins take, from the Shell's set
# abstract: a base for other Types, never a Type itself; strict: its records are checked; key: the field that names a record made
# from outside, unique within its owner's group; key_prefix: put before that value in the key (default: the Type's name and a colon)
# written_by = "install" (Base and the Shell only): only the install writes its records (seeded: ViewWords; compiled: the Shell's
# Contribution); a tool or an automation that makes one is refused
# written_by = ["<Tool>", ...]: only these tools of the Type's own package write its records; every other tool, and every automation
# and mapping of any package, that creates, edits, ends or unends one is refused (written_by_guard)
# title = ["<field>", ...]: what a record of it is called, the first of these fields it holds (a StripeCustomer: name, else email,
# else its Stripe id); compiled into the Type body as title_fields, which lists and boxes read before the record's kind


def type_chain(packages, cls):
    """cls and its bases, base first. A Type is built on Node, or on another Type."""
    chain, seen = [], set()
    while True:
        if id(cls) in seen:
            raise Refused("%s: its bases loop" % cls.name)
        seen.add(id(cls))
        chain.insert(0, cls)
        if cls.base == "Node":
            return chain
        found = packages.find(cls.pkg, cls.base)
        if found.what != "type":
            raise Refused("%s: built on %s, which is no Type" % (cls.name, cls.base))
        cls = found.spec


def type_body(packages, cls, package):
    """One Type class -> the Type body the core reads: its bases folded in, base first, a child adding and tightening."""
    fields, access, meta, flow = {}, None, {}, None
    retired = set()
    for layer in type_chain(packages, cls):
        where = "%s.%s" % (layer.pkg.dir, layer.name)
        for attr, what, payload in layer.members:
            if what == "drop":
                if attr not in fields:
                    raise Refused("%s: drops %s, which no base has" % (where, attr))
                del fields[attr]
            elif what == "field":
                key, keywords = payload
                spec = field_spec(packages, layer.pkg, keywords, where)
                if key in fields:
                    loosened = loosens(fields[key], spec)
                    if loosened:
                        raise Refused("%s: field %s loosens its base (%s)" % (where, key, loosened))
                fields[key] = spec
            elif what == "access":
                if access is not None:
                    raise Refused("%s: a second Access; a child keeps its base's" % where)
                access = access_text(packages, layer.pkg, payload, where)
            elif what == "flow":
                if flow is not None:
                    raise Refused("%s: a second Flow; a record stays on the Flow its Type is put on" % where)
                flow = packages.find(layer.pkg, payload)
                if flow.what != "flow":
                    raise Refused("%s: flow = %s, which is no Flow" % (where, payload))
        names = layer.meta.get("retired_fields", [])
        if not isinstance(names, list) or not all(isinstance(n, str) and n.isidentifier()
                                                  and n not in ("kind", "shape") for n in names):
            raise Refused(where + ": retired_fields must name former body fields")
        retired.update(names)
        unknown = set(layer.meta) - META
        if unknown:
            raise Refused("%s: Meta holds %s only" % (where, " and ".join(sorted(META))))
        if "written_by" in layer.meta and layer.meta["written_by"] == "install" and layer.pkg.dir not in INSTALL_WRITES:
            raise Refused("%s: Meta written_by = \"install\" is Base's and the Shell's only" % where)
        if "written_by" in layer.meta and layer.meta["written_by"] != "install":
            writers_of(layer, where)                                    # refused unless each is a Tool of the Type's own package
        meta.update({k: v for k, v in layer.meta.items() if k != "abstract"})

    if flow is not None:
        from .flows import flow_fields
        for name, spec in flow_fields(flow.spec).items():
            if name in fields:
                raise Refused("%s.%s: field %s is also the Flow %s's" % (package.dir, cls.name, name, flow.name))
            fields[name] = spec
    relations = {}
    for layer in type_chain(packages, cls):
        for (owner, attr), (target, via, direction) in layer.pkg.relations.items():
            if owner != layer.name:
                continue
            where = f"{layer.pkg.dir}.{owner}.{attr}"
            end = packages.find(layer.pkg, target)
            if end.what != "type" or end.spec.meta.get("abstract") or attr in fields or attr in relations:
                raise Refused(f"{where}: expected a distinct relation to a concrete type")
            relations[attr] = {"kind": end.name, "dir": direction,
                               "code": link_code_of(packages, layer.pkg, via, where)}
    if "key" in meta:
        check_key(cls, meta, fields, package)

    # no version: a Type is the shape, the version is the release's and the Installed record's. Kept in it, every bump edited every
    # Type of the package (16 Dec: People 1.46.18 edited 16 Types, and its batch ran past the core's bound)
    body = {"kind": "Type", "name": cls.name, "package": package.line["name"]}
    if cls.doc:
        body["about"] = " ".join(cls.doc.split())
    body["fields"] = fields
    if retired.intersection(fields):
        raise Refused(cls.name + ": cannot redeclare retired body fields: " + ", ".join(sorted(retired.intersection(fields))))
    if retired:
        body["retired_fields"] = sorted(retired)
    if relations:
        body["relations"] = relations
    if flow is not None:
        body["flow"] = flow.name
        body["_flow"] = flow                       # taken off before the body is written: the Kind/2 and the move tools read it
    if "key" in meta:
        body["key"] = {"field": meta["key"], "prefix": meta.get("key_prefix", cls.name.lower() + ":"), "space": "group"}
    if access:
        body["access"] = access
    if meta.get("strict"):
        body["strict"] = True
    if meta.get("sourced"):
        body["sourced"] = True
    if meta.get("written_by") == "install":
        body["written_by"] = meta["written_by"]
    elif meta.get("written_by"):
        from .tools import snake as tool_name
        body["written_by"] = sorted(tool_name(t) for t in meta["written_by"])   # the only tools that write its records
    if "title" in meta:
        body["title_fields"] = title_fields(meta["title"], fields, "%s.%s" % (package.dir, cls.name))
    if "read_from" in meta:
        rf = meta["read_from"]
        if not isinstance(rf, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", rf):
            raise Refused("%s.%s: Meta read_from is a source's name: lowercase letters, digits and -" % (package.dir, cls.name))
        body["read_from"] = rf                    # the source its records are read from (a Connection's name): a box over them is as fresh as the last run of every Automation with a step that requests that connection (their run facts), all ok
    # an Entry's order, then each of its columns, is a list order the core allows on this Type (core/api/reads.py); the first is
    # the order the list opens in, and the columns are the table the Shell draws, each sortable by the brain
    mine = [e for e in package.entries.values() if e.get("kind") == cls.name]
    orders, columns, sort = [], [], None
    for e in mine:
        # a column of linked records (view.linked with names: Support's Who asks) is worked out from the row's links: drawn, never
        # stored or sorted, so it needs no field and is no list order
        linked = (e.get("view") or {}).get("linked") or {}
        drawn = {k for k, d in linked.items() if isinstance(d, dict) and "names" in d}
        unbacked = linked_drawn(linked) - set(fields)   # worked out from links with no field behind it: drawn, never an order
        first = e["order"].lstrip("-") if e.get("order") else None
        if first and sort is None:
            sort = e["order"]                     # the order the list opens in: "-<field>" is Z to A, newest first
        for name in ([first] if first else []) + list(e.get("columns") or []):
            if name in HEAD_TIMES and name != first:
                continue                          # a record's own time (at: Updated, seq: Opened), from its head: the Shell draws and sorts it
            if (name in drawn or name in unbacked) and name != first:
                continue
            if name not in fields:
                raise Refused("%s: an Entry lists %s by %s, which is no field of it" % (package.dir, cls.name, name))
            if name not in orders:
                orders.append(name)
        for name in e.get("columns") or []:
            if name not in columns:
                columns.append(name)
    # a list that draws this kind's records in its columns (an Entry's view.joined) is listed by those columns too
    for e in package.entries.values():
        jn = (e.get("view") or {}).get("joined")
        for c in jn["columns"] if jn and jn["kind"] == cls.name else []:
            if c.get("as") in ("number", "when", "since") and c["field"] in fields and c["field"] not in orders:
                orders.append(c["field"])
        # and by the field it is joined on (`by`: the rows' match looked up in it), so the core's order index serves that lookup
        # rather than reading every record of the kind; a join on the id needs none
        if jn and jn["kind"] == cls.name and jn["by"] != "id" and jn["by"] in fields and jn["by"] not in orders:
            orders.append(jn["by"])
    if orders:
        body["list_orders"] = orders
    if sort and sort.startswith("-"):
        body["list_sort"] = sort
    if columns:
        body["list_columns"] = columns
    views = [e["view"] for e in mine if e.get("view")]
    if views:
        v = views[0]
        named = list(v.get("name", [])) + list(v.get("filters", [])) + ([v["period"]] if v.get("period") else []) \
            + ([v["live"]["field"]] + list((v["live"].get("stop") or {}).get("args", [])) + ([v["live"]["from"]] if isinstance(v["live"].get("from"), str) else list(v["live"].get("from") or [])) if v.get("live") else []) + [x for x in (v.get("length") or {}).values()] + list((v.get("labels") or {}).keys()) \
            + ([v["upcoming"]["field"], v["upcoming"]["from"]] + ([v["upcoming"]["switch"]["field"]] if v["upcoming"].get("switch") else []) if v.get("upcoming") else []) \
            + ([v["hide"]["field"]] if v.get("hide") else []) + list(v.get("sub", [])) + list((v.get("people") or {}).get("args", [])) + list((v.get("retry") or {}).get("args", [])) + ([v["untitled"]["field"]] if isinstance(v.get("untitled"), dict) else []) + ([v["group"]] if v.get("group") else []) \
            + [k for k in (v.get("headers") or {}) if k != "length"] + list((v.get("tones") or {}).keys()) \
            + [f for k, fs in (v.get("reasons") or {}).items() for f in [k] + list(fs)] \
            + [x for k, x in (v.get("board") or {}).items() if k in ("name", "sub", "at", "src") and x] \
            + [x for k, x in (v.get("tree") or {}).items() if k in ("role", "sub") and x] \
            + ([v["avatar"]["field"]] if isinstance(v.get("avatar"), dict) else [])   # a row's photo or logo (its mark)
        named += [x for k, d in (v.get("linked") or {}).items() for x in [k] + ([d["count"]] if d.get("count") else [])]   # the row's columns it fills
        named += [c["exists"] for c in (v.get("cuts") or {}).values()]   # a cut's field is the record's own
        drawn = linked_drawn(v.get("linked"))
        long = sorted(n for n in drawn if len(n) > LINKED_NAME_MAX and any(n.startswith(k + "_") for k in (v.get("linked") or {})))
        if long:   # the Shell drops the whole linked entry when one <key>_<field> name is past 40, so the author learns here
            raise Refused("%s: an Entry's view of %s draws %s, longer than %d characters: shorten the linked key or the field" % (package.dir, cls.name, ", ".join(long), LINKED_NAME_MAX))
        for name in named:
            if name not in fields and name not in HEAD_TIMES and name not in drawn:
                raise Refused("%s: an Entry's view of %s names %s, which is no field of it" % (package.dir, cls.name, name))
        tr = v.get("tree")
        if isinstance(tr, dict) and isinstance(tr.get("link"), str):   # a LinkKind's name (Parent): the code the core stores on its links
            v = dict(v, tree=dict(tr, link=link_code_of(packages, package, tr["link"], "%s: an Entry's view.tree link" % package.dir)))
        if isinstance(v.get("linked"), dict) and any(isinstance(d.get("link"), str) for d in v["linked"].values()):   # a LinkKind's name: its code
            v = dict(v, linked={k: dict(d, link=linked_link_of(packages, package, d["link"], "%s: an Entry's view.linked link" % package.dir)) if isinstance(d.get("link"), str) else d
                                for k, d in v["linked"].items()})
        body["list_view"] = v                    # the Shell draws the list by it (host.js listPage)
    cmds = [e["command"] for e in mine if e.get("command")]
    if cmds:
        body["list_command"] = cmds[0]           # the Shell draws it above the list (host.js listPage)
    return body


def field_spec(packages, package, keywords, where, inside=()):
    """A field as the core reads it. Ref(T) becomes of: <T's name>; List(S) becomes shape: [<S's fields>]."""
    spec = dict(keywords)
    if "_ref" in spec:
        found = packages.find(package, spec.pop("_ref"))
        if found.what != "type":
            raise Refused("%s: Ref(%s) names a %s; Ref takes a Type" % (where, found.name, found.what))
        spec["of"] = found.name
    if "_list" in spec:
        found = packages.find(package, spec.pop("_list"))
        if found.what != "shape":
            raise Refused("%s: List(%s) names a %s; List takes a Shape" % (where, found.name, found.what))
        if found.name in inside:
            raise Refused("%s: Shape %s holds itself" % (where, found.name))
        spec["shape"] = [shape_fields(packages, found, inside + (found.name,))]
    return spec


def shape_fields(packages, found, inside=()):
    """a Shape's fields: {key: spec}"""
    where = "%s.%s" % (found.package.dir, found.name)
    fields = {}
    for attr, what, payload in found.spec.members:
        if what != "field":
            raise Refused("%s: %s: a Shape holds fields only" % (where, attr))
        key, keywords = payload
        fields[key] = field_spec(packages, found.package, keywords, where, inside)
    return fields


def loosens(base, child):
    """why a child's field loosens its base's, or None: a max may only shrink, values may only narrow"""
    if "max" in base and not (isinstance(child.get("max"), int) and child["max"] <= base["max"]):
        return "max %s -> %s" % (base["max"], child.get("max"))
    if "values" in base and not set(child.get("values") or [None]) <= set(base["values"]):
        return "values %s -> %s" % (base["values"], child.get("values"))
    return None


def access_text(packages, package, audiences, where):
    """Access(see=A, change=B) -> the core's access: each a sentence from one of Base's Audiences. Who may change is never
    wider than who may see, and an audience that may only see never changes."""
    access, rank = {}, {}
    for right in ("see", "change"):
        if "_" + right not in audiences:
            continue
        found = packages.find(package, audiences["_" + right][0])
        if found.what != "Audience":
            raise Refused("%s: Access %s=%s, which is no Audience Base declares" % (where, right, found.name))
        if right == "change" and found.spec.get("changes") is False:
            raise Refused("%s: Access change=%s; that audience may see, never change" % (where, found.name))
        access[right] = found.spec["text"]
        rank[right] = found.spec["rank"]
    if "see" in rank and "change" in rank and rank["change"] > rank["see"]:
        raise Refused("%s: Access lets a wider audience change than see" % where)
    return access


# ── Views ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def add_view(packages, package, body, view_name, view):
    """A Type's View: its read becomes the Type's one projection, and its page the Type's composition."""
    from .view import page, projection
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
    """find(what, class name) for a read (pkg/view.py projection): "link", "link_code", "type" or "type_name", seen from this package"""
    def find_read(what, class_name):
        if what == "type_name":
            # links(..., kind="Deal"): a Type by its name, needing no import and so no layer dependency; a class this package
            # does see by that name must still be a Type with records
            try: found = packages.find(package, class_name)
            except Refused as e:
                if "no class" not in str(e): raise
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
    def find_type(class_name):
        found = packages.find(package, class_name)
        if found.what != "type":
            raise Refused("%s: %s is a %s; the prop names a Type" % (where, class_name, found.what))
        if found.spec.meta.get("abstract"):
            raise Refused("%s: %s is abstract: it has no records to draw" % (where, class_name))
        return found.name, "flow" in type_body(packages, found.spec, found.package)
    return find_type


LINKED_NAME_MAX = 40   # a drawn <key>_<field> column name: the Shell catalog's limit for a column


def linked_drawn(linked):
    """the names a view.linked works out from the row's links, so none needs a field: each key whose value is an object (its
    linked records' names, the newest one, their count), the count's own name, the newest one's id (opens) and <key>_<field> for each of its fields. Drawn, never
    stored, so no list orders by them (Space declared five never-written fields only to draw them)"""
    out = set()
    for k, d in (linked or {}).items():
        if isinstance(d, dict):
            out.add(k)
            out |= {d[x] for x in ("count", "opens") if isinstance(d.get(x), str) and d.get(x)}
            out |= {k + "_" + x for x in (d.get("fields") or ()) if isinstance(x, str) and x}   # a linked record's own fields, drawn as <key>_<field> (the Shell's shape)
    return out


def link_code_of(packages, package, class_name, where):
    """a LinkKind's own code (Parent -> 151), as the core stores it on each link: the Shell matches links by it, never by a name"""
    found = packages.find(package, class_name)
    if found.what != "LinkKind" or "code" not in found.spec:
        raise Refused("%s: %s is no LinkKind with a code of its own" % (where, class_name))
    return found.spec["code"]


def linked_link_of(packages, package, class_name, where):
    """a linked column's link: a LinkKind's own code, or "in" for the core's Filed link (core = ["in"]: what is filed in a space),
    which the Shell reads by link_kind=in (Shell 2.3.5); no other core-only LinkKind, since the Shell reads none other"""
    found = packages.find(package, class_name)
    if found.what == "LinkKind" and "code" not in found.spec and list(found.spec.get("core") or []) == ["in"]:
        return "in"
    return link_code_of(packages, package, class_name, where)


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


# ── The package's parts ────────────────────────────────────────────────────────────────────────────────────────────────────

def seed(key, order, see=("all",), change=("@seed:operator:group",), inside=()):
    """how the install writes a part: at which key, in which order, with which grants, filed in which collections"""
    out = {"key": key, "order": order, "change": list(change), "see": list(see)}
    if inside:
        out["in"] = list(inside)
    return out


def add(parts, path, body, part_seed=None):
    parts[path] = dumps(body)
    if part_seed:
        parts[path + ".seed.json"] = dumps(part_seed)


def add_types(packages, package, parts):
    """every Type that is not abstract, with its View if it has one, and the Kind/2 the core checks its records against;
    returns their bodies, the Kinds' names, and the tools of the Flows the Types are on"""
    from .flows import flow_data, move_tools
    views = views_by_type(package)
    bodies, kinds, tools = [], [], []
    for order, cls in enumerate(package.classes.values(), start=20):
        if cls.meta.get("abstract"):
            if cls.name in views:
                raise Refused("%s.%s: an abstract Type has no View" % (package.dir, cls.name))
            continue
        body = type_body(packages, cls, package)
        flow = body.pop("_flow", None)
        data = flow_data(flow.spec, base_value(packages, package, "%s.%s" % (package.dir, flow.name))) if flow else None
        if cls.name in views:
            add_view(packages, package, body, *views[cls.name])
        add(parts, "types/%s.json" % cls.name, body, seed("type:" + cls.name, order))
        refuse = package.dir == BASE or body.get("strict") is True
        add(parts, "kinds/%s.json" % cls.name, kind_of(body, flow, data, refuse),
            seed("kind:" + cls.name, 37, inside=["@seed:" + setup_key(package)]))
        bodies.append(body)
        kinds.append(cls.name)
        if flow:
            for move_name, move in data["moves"].items():
                if "by" in move and move["by"] not in package.tools:
                    raise Refused("%s.%s: move %s is by %s, no Tool of this package" % (package.dir, flow.name, move_name, move["by"]))
            tools += move_tools(flow.spec, cls.name, data, says_next="next" in body.get("fields", {}))
    return bodies, kinds, tools


# ── Kinds: what the core checks on every write (kind.v1 Kind/2) ──────────────────────────────────────────────────────────────

def kind_field(spec):
    """a Type's field -> a Kind/2 field: {type, max, values, required}; what Kind/2 cannot say (a note, a Ref's Type, a
    Shape's fields) stays on the Type"""
    out = {}
    if spec.get("many") or isinstance(spec.get("shape"), list):
        out["type"] = "array"
    elif isinstance(spec.get("shape"), dict):
        out["type"] = "object"
    elif spec.get("integer") or spec.get("number"):
        out["type"] = "number"                 # b2_shape: a JSON number; its max is a string's length, so min/max stay on the Type
    elif "max" in spec or "of" in spec:
        out["type"] = "string"
        if "max" in spec:
            out["max"] = spec["max"]
    if "values" in spec and out.get("type") != "array":
        out["values"] = list(spec["values"])
    if spec.get("required"):
        out["required"] = True
    return out


def kind_of(body, flow, data, refuse):
    """a Type -> its kind.v1 Kind/2 declaration. refuse: a write with a field the Type does not declare, or a value it does not
    list, is refused (Base's own Types, and a strict Type); otherwise Kind/2's default, warn: the write goes on with a
    shape.warn record. Refuse lands only where every node of the kind already passes. A Type on a Flow gets the moves of its
    stage field; a Type made from outside gets its key. What kind.v1 does not check is kept under `base`, as data."""
    kind = {"kind": "Kind", "name": body["name"], "shape": "Kind/2"}
    if refuse:
        kind["mode"] = "refuse"
    kind["fields"] = {name: kind_field(spec) for name, spec in body["fields"].items()}
    base = {}
    reserved = set(body.get("retired_fields", ())).union(body.get("relations", ()))
    if reserved:
        base["reserved_fields"] = sorted(reserved)
    if flow:
        from .flows import moves_of
        kind["moves"] = moves_of(flow.spec)
        base["flow"] = data
    if "key" in body:
        kind["key"] = {"field": body["key"]["field"], "prefix": body["key"]["prefix"]}
        base["key_space"] = body["key"]["space"]
    if base:
        kind["base"] = base
    return kind


def title_fields(title, fields, where):
    """Meta title -> the fields a record is called by, in order: one to four of the Type's own text fields, each named once"""
    if not (isinstance(title, list) and 1 <= len(title) <= 4 and all(isinstance(f, str) for f in title) and len(set(title)) == len(title)):
        raise Refused(where + ": Meta title is a list of one to four of its fields, each once, such as [\"name\", \"email\"]")
    for f in title:
        if f not in fields:
            raise Refused("%s: Meta title names %s, which is no field of it" % (where, f))
        if not isinstance(fields[f], dict) or any(k in fields[f] for k in ("integer", "many", "shape", "ref", "items", "number")):
            raise Refused("%s: Meta title names %s, which is no text field" % (where, f))
    return list(title)


def check_key(cls, meta, fields, package):
    """a Type made from outside names its key: a declared, required, single text field"""
    where = "%s.%s" % (package.dir, cls.name)
    name, prefix = meta["key"], meta.get("key_prefix", cls.name.lower() + ":")
    spec = fields.get(name)
    if not isinstance(spec, dict) or not spec.get("required") or spec.get("many") or "shape" in spec or "max" not in spec:
        raise Refused("%s: key %s names a required text field of the Type (Field(max=..., required=True))" % (where, name))
    if not isinstance(prefix, str) or not 1 <= len(prefix) <= 100 or len(prefix) + spec["max"] > 200:
        raise Refused("%s: a key is at most 200 characters: its prefix and the field's max together" % where)


def base_value(packages, package, where):
    """resolve(word, name) for a Flow's who and act: a Base Audience that may change, or a Base Act"""
    def resolve(word, name):
        found = packages.find(package, name)
        if word == "who":
            if found.what != "Audience":
                raise Refused("%s: who=%s, which is no Audience Base declares" % (where, name))
            if found.spec.get("changes") is False:
                raise Refused("%s: who=%s; that audience may see, never move" % (where, name))
            return found.spec["text"]
        if found.what != "Act":
            raise Refused("%s: act=%s, which is no Act Base declares" % (where, name))
        return found.name
    return resolve


def add_base_parts(packages, package, parts):
    """Base only: its collections, and the facts any record may carry, each with who alone may write it"""
    for name, spec in packages.base_vocabulary("Collection").items():
        add(parts, "collections/%s.json" % hyphenated(name), {"kind": "Collection", "name": spec.get("name") or name, "shape": "Collection/1"},
            seed(collection_key(package, name), 3, change=()))
    node_facts = {}
    for name, cls in package.node_facts.items():
        kind = name.lower()
        found = Found("shape", package, name, cls)
        node_facts[kind] = {"shape": {"kind": {"values": [kind]}, **shape_fields(packages, found)}}
        if cls.meta.get("written_by"):
            node_facts[kind]["written_by"] = cls.meta["written_by"]
    if node_facts:
        parts["facts.json"] = dumps(node_facts)


def add_tools(packages, package, parts, kinds=(), more=()):
    """each tool as a Tool node, the Flows' move tools with them, all filed in the package's own Setup with the package's
    Kinds. A tool the core could not run as declared (tools.held) is carried in the release but written nowhere. The Setup is
    the release's own, at setup:<folder>/<version>, with a numeric version, so it can land once and a newer release lands
    after it (core/sql/21-b2-rules.sql: forward only, and a landing is never taken back). Returns the written tools' names,
    and the held ones with why."""
    from .tools import held, snake as tool_name, tool_node

    def find_type(name):
        found = packages.find(package, name)
        if found.what != "type":
            raise Refused("%s: %s is a %s; a tool works on a Type" % (package.dir, name, found.what))
        return found.name

    def find_link_code(name):
        """a LinkKind's code, or the core links it compiles to (a list); None when the name is no LinkKind"""
        found = packages.find(package, name)
        if found.what != "LinkKind":
            return None
        return found.spec["code"] if "code" in found.spec else list(found.spec["core"])

    names, seen, kept = [], set(), []
    bodies = [tool_node(tool, "%s.%s" % (package.dir, class_name), find_type, find_link_code,
                        seed_key="tool:%s/%s" % (package.dir, tool_name(class_name)))
              for class_name, tool in package.tools.items()] + list(more)
    guarded = guarded_kinds(packages, package)
    for (class_name, tool), body in zip(package.tools.items(), bodies):
        made = [c.get("body") for c in body["calls"] if c.get("op") == "node"]
        install_only_creates(packages, package, made, "%s.%s" % (package.dir, class_name))
        guard_tool(guarded, package, tool, body, "%s.%s" % (package.dir, class_name))
        creates_missing_required(packages, package, made, "%s.%s" % (package.dir, class_name))
    alone = [(body, held(body)) for body in bodies]           # each on its own first, then each against the others
    for body in bodies:
        if body["name"] in seen:
            raise Refused("%s: two tools named %s" % (package.dir, body["name"]))
        seen.add(body["name"])
        why = held(body, [(other, reasons) for other, reasons in alone if other is not body])
        if why:                                   # declared and carried, never offered: core gap G20
            add(parts, "tools/%s.json" % body["name"], body)
            kept.append({"name": body["name"], "gap": "G20", "why": why})
            continue
        names.append(body["name"])
        add(parts, "tools/%s.json" % body["name"], body,
            seed("tool:%s/%s" % (package.dir, body["name"]), 36, inside=["@seed:" + setup_key(package)]))
    if names or kinds:
        setup = {"kind": "Setup", "name": package.line["name"], "version": setup_version(package)}
        if package.line.get("rules"):             # what agents read as constraints in their instructions (core/api/mcp.py)
            setup["declares"] = {"rules": list(package.line["rules"])}
        if names:
            setup["tools"] = sorted(names)
        if kinds:
            setup["kinds"] = sorted(kinds)
        add(parts, "setup.json", setup, seed(setup_key(package), 35))
    return sorted(names), sorted(kept, key=lambda h: h["name"])


def setup_key(package):
    """the release's own Setup: a landing is never taken back, so each release lands a Setup of its own"""
    return "setup:%s/%s" % (package.dir, package.line["version"])


def setup_version(package):
    """the Setup's numeric version, rising with each release: major * 10^4 + minor * 10^2 + patch. The core lands a Setup only
    with a number from 1 to 1,000,000 (core/sql/33-bounded.sql), so each part stays below 100."""
    major, minor, patch = (int(p) for p in package.line["version"].split("."))
    if not (0 <= minor < 100 and 0 <= patch < 100 and 0 <= major < 100) or (major, minor, patch) == (0, 0, 0):
        raise Refused("%s: version %s: major, minor and patch are below 100 and not all 0, so it lands as one number from 1 to 1,000,000"
                      % (package.dir, package.line["version"]))
    return major * 10000 + minor * 100 + patch


def audiences_of(packages, package):
    """the mapping the Audiences package declares: [{name, key, gets, signup?, run_by}], each package it gets one that exists.
    An audience is a core Group at key group:audiences/<slug>: a person is in it by the core's own member link, never a second
    membership primitive"""
    out = []
    for name, spec in (package.line.get("audiences") or {}).items():
        for got in spec["gets"]:
            if not packages.files_of(got.lower()):
                raise Refused("%s: audience %r gets %r, which is no package" % (package.dir, name, got))
        one = {"name": name, "key": "group:audiences/" + re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-"),
               "gets": list(spec["gets"]), "run_by": spec.get("run_by", "operator")}
        if spec.get("signup"):
            one["signup"] = spec["signup"]
        out.append(one)
    return out


def collection_key(package, name):
    """Base's collections are everyone's, at collection:<name>; any other package's own are under its folder; a declared key
    adopts the running brain's record in place"""
    spec = (package.vocab.get(name) or (None, {}))[1]
    if spec.get("key"):
        return spec["key"]
    slug = hyphenated(name)
    return "collection:" + slug if package.dir == BASE else "collection:%s/%s" % (package.dir, slug)


def group_key(package, name):
    return package.groups[name].get("key") or "group:%s/%s" % (package.dir, hyphenated(name))


def automation_key_of(package, class_name):
    """an Automation's seed key: automation:<package folder>/<ClassName hyphenated>"""
    return "automation:%s/%s" % (package.dir, hyphenated(class_name))


def connection_key(name):
    """a Connection's seed key, by its declared name"""
    return "connection:" + name


SPACE_REF = re.compile(r"@space\{([A-Za-z0-9_:/.\-]+)\|([A-Za-z0-9_:/.\-]+)\}")   # @space{<group key>|<key>}: install.resolve


def space_group_key(packages, package, name):
    """the key of the Group a Collection's space = <name> names: one this package declares, or one it imports"""
    if name in package.groups:
        return group_key(package, name)
    if name in package.imports:
        folder, original = package.imports[name]
        return space_group_key(packages, packages.get(folder), original)
    raise Refused("%s: space = %s, which is no Group declared here or imported" % (package.dir, name))


def collection_space(packages, package, name):
    """the key of the Group whose key space a Collection is keyed in, or None for one at the caller's own key"""
    space = ((package.vocab.get(name) or (None, {}))[1]).get("space")
    return space_group_key(packages, package, space) if space else None


def collection_ref(packages, package, name):
    """how a part names a Collection: @seed:<key>, or @space{<group key>|<key>} for one keyed in a Group's key space"""
    key, space = collection_key(package, name), collection_space(packages, package, name)
    return "@space{%s|%s}" % (space, key) if space else "@seed:" + key


def public_of(parts):
    """the keys of the seeded records (records/) the release grants "all" to see (Seeded public = True), sorted"""
    return sorted(json.loads(c)["key"] for p, c in parts.items() if p.startswith("records/") and p.endswith(".seed.json")
                  and "all" in (json.loads(c).get("see") or []))


def members_of(parts):
    """[[the identity's key, a Group's key]] for every member link the release writes (identity.json's seed member_of), keys as
    the seeds say them"""
    if "identity.json.seed.json" not in parts:
        return []
    found = json.loads(parts["identity.json.seed.json"])
    return [[found["key"], g[len("@seed:"):]] for g in found.get("member_of") or []]


def group_members(package):
    """{class name: key} of the package's own Groups whose members = ["@automation"] (load.read_group_class): the package's own
    automation identity is a member of each. Never a core access group, at any key"""
    from .load import AUTOMATION_MEMBER, CORE_GROUP_KEYS
    out = {}
    if any(spec.get("members") == [AUTOMATION_MEMBER] for spec in package.groups.values()) \
            and str(package.line["name"]).lower() != package.dir:
        raise Refused('%s: Package("%s"): members = ["@automation"] needs the package named as its folder (%s): what it owns is '
                      "read by the folder" % (package.dir, package.line["name"], package.dir))
    for name, spec in package.groups.items():
        if spec.get("members") == [AUTOMATION_MEMBER]:
            key = group_key(package, name)
            if key == "operator:group" or key.startswith(CORE_GROUP_KEYS):
                raise Refused("%s: Group %s is at %s, a core access group: no package puts a member in it" % (package.dir, name, key))
            out[name] = key
    return out


def add_groups(package, parts):
    """the package's own Groups: each sees itself, the operator's group changes it; returns the @seed refs it holds"""
    held = []
    for name, spec in package.groups.items():
        key = group_key(package, name)
        body = {"kind": "Group", "name": spec.get("name") or name, "shape": "Group/1"}
        if spec.get("text"):
            body["text"] = spec["text"]
        add(parts, "groups/%s.json" % hyphenated(name), body,
            seed(key, 2, see=("@seed:" + key,)))
        held.append("@seed:" + key)
    return held


BROKER_READS = "@seed:operator:connections"        # the running brain's collection, made by hand: the broker runs a Connection only from it
BROKER = "@broker"                                 # the running broker's identity, as a holder the install knows
BROKER_RUNS = ("service", "none")                  # the auth kinds the broker runs from BROKER_READS: its own key, and no key (a public pin)


def add_behaviour(packages, package, parts, held_out=None):
    """the package's own Collections, its Connections (broker.v1), Mappings (mapping.v1) and Automations (automation.v1), each
    checked by its contract's own checker; the one identity its automations run as; and what each is expected to do, for health.
    Refused when an event kind a Connection keeps has no automation that maps it, or when a create of a keyed Type is not made
    at that Type's key."""
    from .automations import automation_body, hook_connection, mapping_body, unmapped, held as automation_held
    from .connections import connection_body

    def name(word):
        """what a class name stands for inside an automation or a mapping; a NAME the package lists, its values; a
        Connection's `events` (Conn.events), the event kinds it declares, so a condition reads them from their one declaration"""
        if word in package.lists:
            return list(package.lists[word])
        if "." in word:
            cls, attr = word.split(".", 1)
            try:
                found = packages.find(package, cls)
            except Refused:
                return None
            if found.what == "connection" and attr == "events" and found.spec.events:
                return list(found.spec.events)
            return None
        try:
            found = packages.find(package, word)
        except Refused:
            return None
        if found.what == "Collection":
            return collection_ref(packages, found.package, found.name)
        if found.what == "mapping":
            return "@seed:mapping:%s/%s" % (found.package.dir, hyphenated(found.name))
        if found.what == "connection":
            return found.spec.body.get("name")
        if found.what == "type":
            return found.name
        if found.what == "LinkKind" and "code" in found.spec:
            return found.spec["code"]
        return None

    # automation.v1 rule 2: every automation of the package runs as one identity, at the package's own anchor
    # (automation-identity:<the id of automations:<folder>>), that lists them all. Keyed by the package, never by one of its
    # automations, so adding, renaming or reordering them keeps the identity and the rights it was given.
    anchor = "automations:" + package.dir
    run_as = "@identity:" + anchor
    adopted = package.line.get("identity")          # an identity the running brain already has, adopted in place (people's
    if adopted:                                     # Grants are keyed by it: a new one would make every person connect again)
        run_as = "@seed:" + adopted
    keys, bodies, expects = [], [], []
    for class_name, spec in package.automations.items():
        automation_key = automation_key_of(package, class_name)
        body, interval = automation_body(spec, name, run_as, "%s.%s" % (package.line["name"], class_name))
        keyed_creates(packages, package, body, spec.where)
        made = [s.get("step", s).get("body") for s in body["steps"] + body.get("on_fail", [])
                if isinstance(s, dict) and s.get("step", s).get("action") == "create"]
        install_only_creates(packages, package, made, spec.where)
        creates_missing_required(packages, package, made, spec.where)
        keys.append(automation_key)
        bodies.append((automation_key, body, interval))
    member_of = group_members(package)
    if member_of and not keys:
        raise Refused("%s: Group %s: members = [\"@automation\"] names this package's automation identity, and it has none (no "
                      "automation it runs)" % (package.dir, ", ".join(sorted(member_of))))
    if keys:
        identity = {"kind": "Identity", "name": "%s automations" % package.line["name"], "automation": "@seed:" + anchor,
                    "shared": ["@seed:" + k for k in sorted(keys)]}
        identity_key = "automation-identity:@seed:" + anchor
        if adopted:                                 # its automation stays the one it was made for: the core finds it at that key
            identity["automation"], identity_key = adopted.split(":", 1)[1], adopted
        identity_seed = seed(identity_key, 26, see=(), change=())
        if member_of:                               # its own Groups that name it (members = ["@automation"]): the core's member
            identity_seed["member_of"] = ["@seed:" + member_of[n] for n in sorted(member_of)]   # link, written by the install
        add(parts, "identity.json", identity, identity_seed)

    # each audience a core Group, changed by who runs it (the operator's group): it adds and removes members (the core's member
    # link, kind 1). Seen by no one else: a grant on a group shows its member list (08-walls closure_see), and a member needs no
    # sight of the group to be in it (whoami lists it). Never filed in a collection (27-filing F4); it holds no grant, so being
    # in it shares nothing
    for audience in audiences_of(packages, package):
        add(parts, "groups/%s.json" % audience["key"].rsplit("/", 1)[-1],
            {"kind": "Group", "name": audience["name"]}, seed(audience["key"], 27, see=()))
    for collection, spec in ((n, s) for n, (word, s) in package.vocab.items() if word == "Collection" and package.dir != BASE):
        part_seed = seed(collection_key(package, collection), 27, see=tuple(spec.get("readers") or ()), change=(run_as,) if keys else ())   # readers: see only
        space = collection_space(packages, package, collection)
        if space:
            part_seed["space"] = space          # made in that Group's key space (install.put)
        if "closed" in spec:
            part_seed["closed"] = spec["closed"]
        add(parts, "collections/%s.json" % hyphenated(collection), {"kind": "Collection", "name": spec.get("name") or collection, "shape": "Collection/1"}, part_seed)

    connections = {}
    own_collections = {collection_ref(packages, package, n) for n, (word, _) in package.vocab.items() if word == "Collection"}
    for class_name, spec in package.connections.items():
        body = connection_body(spec, "%s.%s" % (package.dir, class_name))
        filed = sorted({b["scope"] for _, b, _ in bodies if isinstance(b["scope"], str) and hook_connection(b) == (True, body["name"])
                        and (b["scope"].startswith("@seed:collection:%s/" % package.dir) or b["scope"] in own_collections)})
        # filed in the own scopes it triggers: the package's own collections, or one it adopts at the running brain's key.
        # Seen by no one else: the events the broker takes land as facts on this record, and whoever sees a record reads its facts
        if body.get("auth") in BROKER_RUNS:      # and, run on the broker's own key or on none (a keyless, "public" pin), where the
            filed.append(BROKER_READS)           # broker reads the Connections it runs
        # a Connection with a hook: the broker writes each kept event as a fact on it, and the core adds a fact only for whoever may
        # change the record (08-walls fact_add), so the broker holds change there; with none, every event is refused and goes stuck
        # (14 Dec 2026: a webhook Connection whose grant was written by hand before this)
        change = ("@seed:operator:group", BROKER) if isinstance(body.get("hook"), dict) else ("@seed:operator:group",)
        add(parts, "connections/%s.json" % body["name"], body, seed(connection_key(body["name"]), 30, see=(), change=change, inside=filed))
        connections[body["name"]] = spec.events
        expects.append({"what": "connection", "name": body["name"], "every": spec.interval, "tier": spec.tier})

    # a request on the broker's own key: the broker reads the automation and the mapping that ask for it, and nothing else here.
    # A keyless ("public") request: the broker reads only the automation that asks for it, to check it is the caller its pin names
    # (19 Dec 2026: a keyless read was refused, undeclared_connection); see only, never change
    service = {c.body.get("name") for c in package.connections.values() if c.body.get("auth") == "service"}
    public = {c.body.get("name") for c in package.connections.values() if c.body.get("auth") == "none"}
    broker_sees = set()
    for automation_key, body, _ in bodies:
        for step in [s.get("step", s) for s in body["steps"] + body.get("on_fail", []) if isinstance(s, dict)]:
            if step.get("action") != "request" or not isinstance(step.get("connection"), str):   # a copied connection ({copy: record.connection}) is never the broker's own key nor a pin's caller
                continue
            if step["connection"] in service:
                broker_sees |= {automation_key, str(step.get("mapping") or "").replace("@seed:", "", 1)}
            elif step["connection"] in public:
                broker_sees.add(automation_key)

    mapped = {}
    for class_name, spec in package.mappings.items():
        slug = hyphenated(class_name)
        mapping_key = "mapping:%s/%s" % (package.dir, slug)
        mapped["@seed:" + mapping_key] = mapping_body(spec, name, class_name, run_as)
        add(parts, "mappings/%s.json" % slug, mapped["@seed:" + mapping_key],
            seed(mapping_key, 29, see=(BROKER,) if mapping_key in broker_sees else ()))
    guard_behaviour(guarded_kinds(packages, package), package, [(k, b) for k, b, _ in bodies], mapped)

    # each automation is filed in this release's Setup, as its declarations are: the worker runs what a live Setup holds (S4), and
    # a newer release's Setup files them again (install.move_automations). After the Setup (35) and its Kinds (37), so the
    # Setup is there when an automation is filed in it; a package with automations always has one (its identity is held)
    for automation_key, body, interval in bodies:
        why = automation_held(body)
        if why:                                   # declared and carried, never run: the core cannot scope it yet
            add(parts, "automations/%s.json" % automation_key.split("/")[-1], body)
            if held_out is not None:
                held_out.append({"name": automation_key, "gap": "at_host" if "at_host" in why[0] else "G3", "why": why})
            continue
        add(parts, "automations/%s.json" % automation_key.split("/")[-1], body,
            seed(automation_key, 38, see=(BROKER,) if automation_key in broker_sees else (), inside=["@seed:" + setup_key(package)]))
        expects.append({"what": "automation", "name": body["name"], "every": interval})

    missing = unmapped(connections, [b for _, b, _ in bodies])
    if missing:
        raise Refused("%s: kept event kinds no automation maps: %s" % (package.dir, "; ".join(
            "%s: %s" % (c, ", ".join(e)) for c, e in sorted(missing.items()))))
    return expects


def install_only_creates(packages, package, bodies, where):
    """a record of a Type only the install writes (Meta written_by = "install": ViewWords) is made by no tool or automation"""
    for made in bodies:
        kind = made.get("kind") if isinstance(made, dict) else None
        try:
            found = packages.find(package, kind) if isinstance(kind, str) else None
        except Refused:
            found = None
        if found and found.what == "type" and found.spec.meta.get("written_by") == "install":
            raise Refused("%s: only the install writes a %s (seeded, as Installed); a tool or an automation makes none" % (where, kind))


# ── written_by: the Types whose records only some of their own package's tools write ───────────────────────────────────────
# A person's own consent (Meetings' AgentReadsMyCalls) is written by that person's own Allow and Stop tools alone: no automation,
# which runs as a package's identity with the rights the person's collections give it, may make, edit, end or unend one. Generic:
# a Type says Meta written_by = ["<Tool>", ...], and every package's compile refuses any other writer of that kind it can see.
# What it sees, statically: a create (a tool's node op, an automation's create or keep_file_from, a mapping's node) of the kind; a
# write step of an automation whose target is the trigger's or the for_each's own record of the kind ("record", {"copy": "node"});
# the rows a request on such a record maps (a per_person mapping writes the record's id in each row's `on`), so a write to
# {"copy": "fact.fields.on"} in that package's automations on those rows; and a tool on the kind, or with a Ref to it, that writes
# that record. A write to an id copied from any other field is not followed: a record's id reaches another field only when an
# automation or a person writes it there.

GUARD_WRITES = ("set_field", "write_fact", "end", "unend", "grant", "tally", "link", "unlink")   # an automation's steps that change a record
GUARD_TARGET = ("on", "src")                                                                    # the field each names its record in
OPEN_RECORD = {"$open": "id"}


def writers_of(cls, where):
    """Meta written_by = ["<Tool>", ...] -> those names; refused unless it is a non-empty list of Tools the Type's own package
    declares (a name that is no Tool there would open the guard to nothing, or to a tool added later under that name)"""
    names = cls.meta["written_by"]
    if not (isinstance(names, list) and names and all(isinstance(n, str) for n in names)):
        raise Refused("%s: Meta written_by is \"install\" (Base only) or a list of the Tools of %s that alone write it"
                      % (where, cls.pkg.dir))
    missing = sorted(n for n in names if n not in cls.pkg.tools)
    if missing:
        raise Refused("%s: Meta written_by names %s, which %s declares no Tool of" % (where, ", ".join(missing), cls.pkg.dir))
    return names


def guarded_kinds(packages, package):
    """{kind: (the package folder that declares it, {its writer tools' names})} for every Type with Meta written_by = [...] in every
    package the compile can list (pkg.disk's files_of names them all), else in this package and those it uses"""
    from .tools import snake as tool_name
    if isinstance(packages.files_of, PrecompileSources):
        packages = packages.files_of.index
    if getattr(packages, "guarded", None) is not None:
        return packages.guarded
    listed = getattr(packages.files_of, "names", None)
    folders = sorted(listed()) if listed else sorted({package.dir} | set(uses_closure(packages, package)))
    out = {}
    for folder in folders:
        try:
            spec = packages.get(folder)
        except Refused:
            continue                                       # a package that does not load is refused by its own compile
        for cls in spec.classes.values():
            if isinstance(cls.meta.get("written_by"), list):
                out[cls.name] = (folder, {tool_name(t) for t in writers_of(cls, "%s.%s" % (folder, cls.name))})
    packages.guarded = out                                 # once a compile
    return out


def record_types(packages, package):
    """every Type with records in every package the compile can list (pkg.disk's files_of names them all): what a View's
    links(..., kind="<Type>") may name with no import. None when the compile cannot list them (an install, its packages read
    one by one from the brain): the author's compile, which lists them all, has checked the name"""
    if isinstance(packages.files_of, PrecompileSources):
        packages = packages.files_of.index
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


def guard_tool(guarded, package, tool, body, where):
    """a tool that writes a record of a guarded kind, unless it is one of that kind's own writers"""
    def allowed(kind):
        owner, tools = guarded[kind]
        return owner == package.dir and body["name"] in tools
    refs = {i.name: i.ref_type for i in tool.inputs if i.is_ref}
    on = body.get("on")
    for i, call in enumerate(body["calls"]):
        made = call.get("body") if call["op"] == "node" else None
        kind = made.get("kind") if isinstance(made, dict) else None
        if isinstance(kind, str) and kind in guarded and not allowed(kind):
            raise Refused("%s: step %d makes a %s, which only %s writes (Meta written_by)" % (where, i, kind, writers_text(guarded[kind])))
        target = call.get("id") if call["op"] in ("edit", "end", "unend") else call.get("node") if call["op"] == "fact" \
            else call.get("src") if call["op"] in ("link", "unlink") else None
        if target == OPEN_RECORD and on in guarded and not allowed(on):
            raise Refused("%s: step %d writes the open %s, which only %s writes (Meta written_by)" % (where, i, on, writers_text(guarded[on])))
        named = refs.get(target["$in"]) if isinstance(target, dict) and set(target) == {"$in"} else None
        if named in guarded and not allowed(named):
            raise Refused("%s: step %d writes the %s its input names, which only %s writes (Meta written_by)"
                          % (where, i, named, writers_text(guarded[named])))


def guard_behaviour(guarded, package, automations, mappings):
    """automations: [(key, body)]; mappings: {"@seed:mapping:<dir>/<slug>": body}. Refused when one makes, or writes to, a record
    of a guarded kind: no automation or mapping is ever one of its writers"""
    for ref, m in mappings.items():
        if m["node"].get("kind") in guarded:
            raise Refused("%s: mapping %s makes a %s, which only %s writes (Meta written_by)"
                          % (package.dir, ref, m["node"]["kind"], writers_text(guarded[m["node"]["kind"]])))
    carried = {}                                              # a row kind -> the guarded kind whose id its rows carry in `on`
    for key, body in automations:
        trigger = body.get("trigger") or {}
        own = [k for k in (trigger.get("kind"), (trigger.get("for_each") or {}).get("kind")) if k in guarded]
        for st in steps_of(body):
            if st.get("action") == "request" and own and st.get("on") in ("record", {"copy": "node"}):
                m = mappings.get(st.get("mapping"))
                if not m:
                    raise Refused("%s: %s requests on its %s with a mapping not its package's own, whose rows the guard cannot "
                                  "follow (Meta written_by)" % (package.dir, key, own[0]))
                carried[m["node"]["kind"]] = own[0]
    for key, body in automations:
        trigger = body.get("trigger") or {}
        own = [k for k in (trigger.get("kind"), (trigger.get("for_each") or {}).get("kind")) if k in guarded]
        targets = {json.dumps("record"), json.dumps({"copy": "node"})} if own else set()
        if trigger.get("on") == "fact" and trigger.get("fact_kind") == "mapped" and trigger.get("kind") in carried:
            own.append(carried[trigger["kind"]])
            targets.add(json.dumps({"copy": "fact.fields.on"}))
        for st in steps_of(body):
            made = st.get("body") if st.get("action") in ("create", "keep_file_from") else None
            kind = made.get("kind") if isinstance(made, dict) else None
            if kind in guarded:
                raise Refused("%s: %s makes a %s, which only %s writes (Meta written_by)" % (package.dir, key, kind, writers_text(guarded[kind])))
            if st.get("action") in GUARD_WRITES and any(json.dumps(st.get(f)) in targets for f in GUARD_TARGET if f in st):
                raise Refused("%s: %s writes (%s) a %s, which only %s writes (Meta written_by)"
                              % (package.dir, key, st["action"], own[0], writers_text(guarded[own[0]])))


def steps_of(body):
    return [s.get("step", s) for s in body.get("steps", []) + body.get("on_fail", []) if isinstance(s, dict)]


def writers_text(guard):
    owner, tools = guard
    return "%s's %s" % (owner, ", ".join(sorted(tools)))


def creates_missing_required(packages, package, bodies, where):
    """a create of a Type writes each field that Type requires (no Field has a default): a record made without one lands with
    the core's shape.warn {what: [required:<field>]} and, for a Flow's stage, sits in no stage tab (row 16 of the generic
    audit: Email's AddInbound filed every Inbound without its stage). A body the step takes whole from an input is the
    caller's, and not checked here."""
    for made in bodies:
        kind = made.get("kind") if isinstance(made, dict) else None
        found = made_type(packages, package, kind) if isinstance(kind, str) else None
        if not found:
            continue
        fields = type_body(packages, found.spec, found.package)["fields"]
        missing = sorted(k for k, f in fields.items() if f.get("required") and k not in made)
        if missing:
            raise Refused("%s: a create of %s leaves out %s, which the Type requires (no field has a default: write it, a Flow's "
                          "stage its start stage)" % (where, found.name, ", ".join(missing)))


def made_type(packages, package, kind):
    """the Type a create's kind names: one the package declares or imports, else one of a package it uses (a create names its
    kind as text, so Email makes an AgentJob without importing it); None when no such Type is there"""
    try:
        found = packages.find(package, kind)
    except Refused:
        found = None
        for folder, used in sorted(uses_closure(packages, package).items()):
            if kind in used.classes:
                found = Found("type", used, kind, used.classes[kind])
                break
    if not found or found.what != "type" or found.spec.meta.get("abstract"):
        return None
    return found


def keyed_creates(packages, package, body, where):
    """a create of a Type made from outside is made at that Type's key, or it never lands: keyed {key, space, prefix}, the prefix
    the Type's own (its colon added by the core), the space a group, never the trigger record, and the key the value it puts in
    the key field"""
    for step in [s.get("step", s) for s in body["steps"] + body.get("on_fail", [])]:
        if step.get("action") != "create":
            continue
        kind = (step.get("body") or {}).get("kind")
        try:
            found = packages.find(package, kind) if isinstance(kind, str) else None
        except Refused:
            found = None
        if not found or found.what != "type":
            continue
        type_ = type_body(packages, found.spec, found.package)
        type_.pop("_flow", None)
        if "key" not in type_:
            continue
        field, prefix = type_["key"]["field"], type_["key"]["prefix"]
        want = '{"key": <the %s it puts>, "space": <a group>, "prefix": "%s"}' % (field, prefix[:-1])
        key = step.get("key")
        if not prefix.endswith(":") or not re.match(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$", prefix[:-1]):
            raise Refused("%s: %s's key prefix %r is no name and a colon, so no automation can make one" % (where, kind, prefix))
        if not (isinstance(key, dict) and {"key", "space", "prefix"} <= set(key) and "via" not in key):
            raise Refused("%s: a create of %s is made at its key in a group's key space: key = %s" % (where, kind, want))
        if key["prefix"] + ":" != prefix or key["space"] == "record" or key["key"] != step["body"].get(field):
            raise Refused("%s: a create of %s is made at %s<%s> in a group's key space: key = %s" % (where, kind, prefix, field, want))


def add_files(package, parts):
    """the files the package names (code the Shell runs, for one), carried as they are; a file sent but not named is refused"""
    named = set()
    for pattern in package.line.get("files") or ():
        hits = sorted(path for path in package.files if fnmatch.fnmatch(path, pattern))
        if not hits:
            raise Refused("%s: files %r match nothing" % (package.dir, pattern))
        named.update(hits)
    modules = getattr(package, "modules", set())
    named.difference_update(modules)
    if any(path.startswith("src/") and path.endswith(".py") for path in named):
        raise Refused(f"{package.dir}: src/ is reserved for declarative Python modules")
    made = sorted(p for p in named if p.startswith(("types/", "kinds/")) or p in ("setup.json", "release.json")
                  or p.endswith(".seed.json"))
    if made:                                            # the compiler's own parts: a named file never stands in for one
        raise Refused("%s: files named where the compiler writes its own parts (types/, kinds/, setup.json, release.json, "
                      "*.seed.json): %s" % (package.dir, ", ".join(made)))
    stray = sorted(set(package.files) - named - {"package.py"} - getattr(package, "modules", set()))
    if stray:
        raise Refused("%s: files sent that the package does not name: %s" % (package.dir, ", ".join(stray)))
    for path in sorted(named):
        content = package.files[path]
        parts[path] = content.encode() if isinstance(content, str) else content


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


# ── The Shell's icons: ui/icons/<name>.svg, 20 px, stroke only; compiled to path data the panel draws with createElementNS ──

ICON_SVG = re.compile(r'^<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20" fill="none" stroke="currentColor" '
                      r'stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">((?:<path d="[^"<>]+"/>)+)</svg>\s*$')


def _rgba(hexv):
    h = hexv.lstrip("#")
    return [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)] + [int(h[6:8], 16) / 255 if len(h) == 8 else 1.0]


def _over(top, under):
    a = top[3]
    return [top[i] * a + under[i] * (1 - a) for i in range(3)] + [1.0]


def _lum(c):
    v = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c[:3]]
    return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]


def contrast_ratio(fg, bg, page):
    """WCAG ratio of hex fg on hex bg; a translucent bg sits on the page colour, a translucent fg on the bg"""
    b = _over(_rgba(bg), _rgba(page))
    f = _over(_rgba(fg), b)
    x, y = _lum(f), _lum(b)
    return (max(x, y) + 0.05) / (min(x, y) + 0.05)


def check_colors(colors, where):
    """every declared contrast pair holds in both themes; the page colour is the token `bg`"""
    tokens = colors["tokens"]
    if "bg" not in tokens:
        raise Refused("%s: Colors needs bg, the page colour" % where)
    for theme in ("light", "dark"):
        for fg, bg, need in colors["contrast"]:
            got = contrast_ratio(tokens[fg][theme], tokens[bg][theme], tokens["bg"][theme])
            if got + 1e-9 < need:
                raise Refused("%s: Colors: %s on %s in %s is %.2f:1, needs %s:1" % (where, fg, bg, theme, got, need))


def colors_css(colors):
    """the generated custom-properties block (ui/colors.css): light on :root, dark on :root.shell-dark"""
    t = colors["tokens"]
    light = "".join("  --%s: %s;\n" % (n, v["light"]) for n, v in t.items())
    dark = "".join("  --%s: %s;\n" % (n, v["dark"]) for n, v in t.items())
    return ("/* generated from the Shell's Colors declaration (package.py) by pkg/compiler.py: never edited by hand */\n"
            ":root {\n" + light + "  color-scheme: light;\n}\n:root.shell-dark {\n" + dark + "  color-scheme: dark;\n}\n")


def icons_of(shell):
    """{name: [path data]} from the Shell package's ui/icons/*.svg; a file that is not one 20 px, stroke-only icon is refused"""
    out = {}
    for path, content in shell.files.items():
        if not (path.startswith("ui/icons/") and path.endswith(".svg")):
            continue
        name, text = path[len("ui/icons/"):-4], content.decode() if isinstance(content, bytes) else content
        m = ICON_SVG.match(text)
        if not m or "fill=" in m.group(1):
            raise Refused("%s: icon %s is not a 20 px stroke-only icon (viewBox 0 0 20 20, fill none, paths only)" % (shell.dir, path))
        out[name] = re.findall(r'<path d="([^"]+)"/>', m.group(1))
    return out


# ── The release ────────────────────────────────────────────────────────────────────────────────────────────────────────────

# ── What the Shell serves, at the address its package.py declares: Package("Shell", ..., serves="/"). The core serves every path
#    web.shell names ({path: node id}) from the root, and /panel (where sign-in lands) as the host page; the Shell's install writes
#    one ShellFile per served path, so what is served is exactly the installed Shell ────────────────────────────────────────

SERVED = "/panel/next"          # the address before a Shell declared its own (Shell <= 1.2.49)
HOST_PAGE = "ui/host.html"
SERVED_TYPES = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".json": "application/json",
                ".svg": "image/svg+xml", ".html": "text/html; charset=utf-8"}


def served_at(parts):
    """the address the Shell declares in its package.py (serves=...), else SERVED"""
    import ast
    src = parts.get("package.py") or parts.get("_shell_serves")
    if src is None:
        return SERVED
    if isinstance(src, bytes):
        src = src.decode()
    if src.startswith("/"):
        return src                                                  # set by add_served before package.py joins the parts
    tree = ast.parse(src)
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) == "package":
            for k in node.value.keywords:
                if k.arg == "serves":
                    return ast.literal_eval(k.value)
    return SERVED


def served_files(parts):
    """{served path: bytes}: ui/* (not .md) at <serves>/<rest>, every generated contracts/*.json at <serves>/<its name>, and
    the host page at <serves> and /panel"""
    at = served_at(parts)
    base = at.rstrip("/")
    files = {}
    for path, content in parts.items():
        if path.startswith("ui/") and not path.endswith(".md"):
            if path.endswith((".js", ".html")):
                content = at_written(content, base)
            files[base + "/" + path[len("ui/"):]] = content
        elif path.startswith("contracts/") and path.endswith(".json"):
            files[base + "/" + path.rsplit("/", 1)[-1]] = content
    files[at] = files["/panel"] = versioned(at_written(parts[HOST_PAGE], base), files, base)
    return files


def at_written(content, base):
    """{/*shell-at*/} in a Shell file is the address its package.py declares (serves=), without a trailing "/" ("" for the root)"""
    if isinstance(content, bytes):
        return content.replace(b"{/*shell-at*/}", base.encode())
    return content.replace("{/*shell-at*/}", base)


def versioned(page, files, base=SERVED):
    """the host page with each Shell file it links named by its bytes (?v=<16 hex of its sha256>): the core keeps a file
    asked for that way a year with no revalidation, and new bytes are a new address, so a new version shows at once"""
    import hashlib
    text = page.decode() if isinstance(page, bytes) else page
    v = {path: hashlib.sha256(c if isinstance(c, bytes) else c.encode()).hexdigest()[:16] for path, c in files.items()}
    text = re.sub(r'((?:src|href)=")(%s/[A-Za-z0-9_.-]+)(")' % re.escape(base),
                  lambda m: m.group(1) + m.group(2) + ("?v=" + v[m.group(2)] if m.group(2) in v else "") + m.group(3), text)
    names = {path.rsplit("/", 1)[-1]: h for path, h in v.items() if path.endswith(".json")}
    text = text.replace("{/*shell-v*/}", json.dumps(names, sort_keys=True))
    return text.encode() if isinstance(page, bytes) else text


def add_served(parts, at=None):
    """the ShellFiles and shell:paths (what the core reads today); returns the {path: id} map the Shell declares as web.shell,
    which a core reading landed declarations serves /panel from; its Setup holds every ShellFile it names"""
    if at:
        parts["_shell_serves"] = at
    files = served_files(parts)
    at = served_at(parts)
    parts.pop("_shell_serves", None)
    pre = "shell:next:" if at == SERVED else "shell:file:"        # a new address is new records; the old ones stay as they are
    host = at if at != "/" else "/index"                          # a seed key never ends in "/": named_in() reads @seed:<key> to its last word
    keys = {path: pre + (host if path in ("/panel", at) else path) for path in files}
    for path in sorted(files):
        if path == "/panel" and at != "/panel":
            continue                                              # the same node as the host page at <serves>
        content = files[path]
        add(parts, "served" + path + ".json", {"kind": "ShellFile", "name": "panel shell " + path,
            "content_type": SERVED_TYPES.get("." + path.rsplit(".", 1)[-1] if "." in path.rsplit("/", 1)[-1] else ".html",
                                             "application/octet-stream"),
            "content": content.decode() if isinstance(content, bytes) else content}, seed(keys[path], 40))
    paths = {path: "@seed:" + keys[path] for path in sorted(files)}
    add(parts, "served/paths.json", {"kind": "PathMap", "name": "panel shell paths", "content_type": "application/json",
                                     "content": json.dumps(paths, ensure_ascii=False)}, seed("shell:paths", 41))
    return paths


def named_in(value):
    """the records a declared value names: each @seed:<key> or @identity:<anchor> in it, at any depth (keys of objects too)"""
    found = []
    if isinstance(value, dict):
        for k, v in value.items():
            found += named_in(k) + named_in(v)
    elif isinstance(value, list):
        for v in value:
            found += named_in(v)
    elif isinstance(value, str):
        found += [m.group(0) for m in re.finditer(r"@(?:seed|identity):[A-Za-z0-9_:/.\-]*[A-Za-z0-9_]", value)]
    return found


# what a ViewWords may say (Packages' must 4): page overrides words and the Waits only / not_on, never a component, a field or a
# fact kind; layers name their own fact kinds (facts), so the Shell has none of its own (Packages' must 1)
VIEW_WORDS_PAGE = {"frame", "sections"}                       # frame props, and overrides of the page's sections by their title
VIEW_WORDS_FRAME = {"chip_on", "chip_words"}                   # who the state chip waits on, and its words
VIEW_WORDS_SECTION = {"title", "line", "waits"}                 # a section's title, a line of words under it, its waits' props
VIEW_WORDS_WAITS = {"only", "not_on", "words", "empty"}         # whose waits it lists, and its words
VIEW_WORDS_BLOCK = {"shape", "words", "facts", "blocks", "labels", "shares", "by",   # one block on top of a role's page (the Shell's Layer)
                    "follow", "follows", "from", "pick", "lead", "closed_too"}
# the Shell's generic shapes, and the slots each reads, every slot named a fact kind by the block (facts): the Shell knows none
VIEW_WORDS_SHAPES = {
    "checks": {"items", "marks", "seen", "state"},   # items {id, check, owner, source}; a mark {<items kind>: id, <by>: owner}; seen: the reader's press; state: the newest {stage|state|text} (or, shared, {on, <items kind>, state})
    "list": {"items", "closed"},            # items {id, what|text|label, url?, blocks?}; closed {id|wait|<items kind>: id, option?}
    "band": {"top", "rest"},                # top: one {what, on, since, blocks?}; rest: more of them, the oldest first
    "text": {"text"},                        # the newest one's text
    "queue": {"items", "closed"},           # items {<follow field>: a record's id, <its fact field>: a fact's id, rank, why}: that fact, read on its record
    "owners": {"items", "marks", "reviews"},   # items {id, check, owner: [ids]}: a row per owner, its items, its co items, its reviews {who, work, state}
}
INSTALL_WRITES = (BASE, "shell")   # the packages whose Types may say Meta written_by = "install"
VIEW_WORDS_FOLLOW = re.compile(r"^[a-z][a-z0-9_]{0,39}(\.[a-z][a-z0-9_]{0,39})?$")
# a slot's sources, split on |, read in order: a fact kind (all its facts, newest first) or kind.key (that key of the newest such fact)
VIEW_WORDS_SLOT = re.compile(r"^[a-z][a-z_]{0,39}(\.[a-z][a-z_]{0,39})?(\|[a-z][a-z_]{0,39}(\.[a-z][a-z_]{0,39})?){0,3}$")
VIEW_WORDS_FIELD = re.compile(r"^[a-z][a-z0-9_]{0,39}$")


def check_view_words(body, where):
    """a seeded ViewWords record (Base's Type): words a group's own space draws a Type with. Every key is checked here, so a word
    the Shell would not read, or an override of a component, a field or a fact kind, is refused at compile, never ignored"""
    from .load import tree_ok
    def short(v, n=200):
        return isinstance(v, str) and len(v) <= n
    def refuse(what):
        raise Refused("%s: a ViewWords %s" % (where, what))
    if "package" in body or "layer" in body:
        refuse("names no package or layer: pkg writes them")
    if not short(body.get("role", ""), 64):
        refuse("role is the name of one field")
    tree, page, layers = body.get("tree", {}), body.get("page", {}), body.get("layers", {})
    if not tree_ok(tree, words=True):
        refuse("tree holds an Entry view.tree's words (pkg/load.py tree_ok), never link, role, sub, wait or answer")
    if not isinstance(page, dict) or not set(page) <= VIEW_WORDS_PAGE:
        refuse("page holds frame and sections only")
    frame, sections = page.get("frame", {}), page.get("sections", {})
    if not isinstance(frame, dict) or not set(frame) <= VIEW_WORDS_FRAME or not all(short(v) for v in frame.values()):
        refuse("page.frame overrides only %s, each a short text" % ", ".join(sorted(VIEW_WORDS_FRAME)))
    if not isinstance(sections, dict):
        refuse("page.sections is {title: override}")
    for title, sec in sections.items():
        if not short(title, 80) or not isinstance(sec, dict) or not set(sec) <= VIEW_WORDS_SECTION:
            refuse("section %r overrides only its title, a line under it and its waits" % title)
        if not all(short(sec[k]) for k in ("title", "line") if k in sec):
            refuse("section %r: title and line are short texts" % title)
        w = sec.get("waits", {})
        if not isinstance(w, dict) or not set(w) <= VIEW_WORDS_WAITS or not all(short(v) for v in w.values()):
            refuse("section %r: waits overrides only %s, each a short text" % (title, ", ".join(sorted(VIEW_WORDS_WAITS))))
    if not isinstance(layers, dict):
        refuse("layers is {role: [block, ...]}")
    for role, blocks in layers.items():
        blocks = [blocks] if isinstance(blocks, dict) else blocks
        if not short(role, 64) or not isinstance(blocks, list) or not 0 < len(blocks) <= 6:
            refuse("layer %r is a block or a list of at most six" % role)
        for lay in blocks:
            if not isinstance(lay, dict) or not set(lay) <= VIEW_WORDS_BLOCK or lay.get("shape") not in VIEW_WORDS_SHAPES:
                refuse("layer %r: a block holds %s, its shape one of %s" % (role, ", ".join(sorted(VIEW_WORDS_BLOCK)), ", ".join(sorted(VIEW_WORDS_SHAPES))))
            slots = VIEW_WORDS_SHAPES[lay["shape"]]
            facts = lay.get("facts")
            if not isinstance(facts, dict) or not facts or not set(facts) <= slots or not all(isinstance(k, str) and VIEW_WORDS_SLOT.match(k) for k in facts.values()):
                refuse("layer %r: a %s block's facts is {%s: a fact kind}" % (role, lay["shape"], "|".join(sorted(slots))))
            if not all(short(lay[k], 400) for k in ("words", "blocks", "labels") if k in lay) or lay.get("shares", "on") != "on":
                refuse("layer %r: words, blocks and labels are short texts, shares is on" % role)
            if "by" in lay and not (isinstance(lay["by"], str) and VIEW_WORDS_FIELD.match(lay["by"])):
                refuse("layer %r: by names the field of a mark that says whose it is" % role)
            if "shares" in lay and lay["shape"] != "checks" or "by" in lay and lay["shape"] not in ("checks", "owners") or ("blocks" in lay or "labels" in lay or "lead" in lay or "closed_too" in lay) and lay["shape"] != "list":
                refuse("layer %r: shares is a checks block's, by a checks or owners block's, blocks, labels, lead and closed_too a list's" % role)
            if "follow" in lay and not (lay["shape"] in ("queue", "owners") and isinstance(lay["follow"], str) and VIEW_WORDS_FOLLOW.match(lay["follow"])):
                refuse("layer %r: follow is a queue or owners block's: the field that holds a record's id, then .the field that names its fact" % role)
            if ("follows" in lay or "from" in lay) and "follow" not in lay or "follows" in lay and not (isinstance(lay["follows"], str) and VIEW_WORDS_SLOT.match(lay["follows"]) and "." not in lay["follows"]):
                refuse("layer %r: follows (the fact kinds read on the records followed) and from go with follow" % role)
            if "from" in lay and not (isinstance(lay["from"], str) and VIEW_WORDS_FIELD.match(lay["from"])) or "lead" in lay and not (isinstance(lay["lead"], str) and VIEW_WORDS_FIELD.match(lay["lead"])):
                refuse("layer %r: from and lead each name one field" % role)
            if "pick" in lay and not (lay["shape"] == "queue" and lay["pick"] in ("first", "rest", "answered")) or lay.get("closed_too", "on") != "on":
                refuse("layer %r: pick is a queue's: first, rest or answered; closed_too is on" % role)


def uses_closure(packages, package):
    """the packages this one uses, directly or through a dependency: {folder: PackageSpec}"""
    out, todo = {}, list(package.line.get("uses") or {})
    while todo:
        name = todo.pop().lower()
        if name in out:
            continue
        out[name] = packages.get(name)
        todo.extend(out[name].line.get("uses") or {})
    return out


def layer_of_package(packages, package):
    """its layer: Base's 0, else one above the highest it uses (pkg/disk.py layers, from the release's own uses)"""
    uses = package.line.get("uses") or {}
    return 0 if not uses else 1 + max(layer_of_package(packages, packages.get(u.lower())) for u in uses)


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


def add_seeded(packages, package, parts):
    """the records the package seeds (Seeded): each of a Type with records, its fields that Type's, filed in one of the
    package's own Collections and granted to no one, so only who may see that Collection sees it; but one with public = True,
    seen by "all" (that record only, never its Collection: a Collection's readers never name "all")"""
    drawn = {}
    for path, where in package.text_files:
        if path not in package.files:
            raise Refused("%s: text_file %s: the release carries no such file (list it in Package(files=...))" % (where, path))
    for name, spec in package.seeded.items():
        where = "%s.%s" % (package.dir, name)
        found = packages.find(package, spec["kind"])
        if found.what != "type" or found.spec.meta.get("abstract"):
            raise Refused("%s: kind = %s, which is no Type with records" % (where, spec["kind"]))
        body = dict(spec["body"])
        if found.name == "ViewWords":
            check_view_words(body, where)
            body["on"] = view_words_on(packages, package, body.get("on"), where)
            body["package"], body["layer"] = package.line["name"], layer_of_package(packages, package)
            if body["on"] in drawn:   # the Shell merges by layer, then package: one package's two for one Type would have no order
                raise Refused("%s: a second ViewWords on %s (%s has it): a package seeds one per Type" % (where, body["on"], drawn[body["on"]]))
            drawn[body["on"]] = name
        fields = type_body(packages, found.spec, found.package)["fields"]
        unknown = sorted(set(body) - set(fields))
        if unknown or "kind" in body:
            raise Refused("%s: %s has no field %s" % (where, found.name, ", ".join(unknown or ["kind"])))
        missing = sorted(k for k, f in fields.items() if f.get("required") and k not in body)
        if missing:
            raise Refused("%s: %s needs %s" % (where, found.name, ", ".join(missing)))
        word = (package.vocab.get(spec["inside"]) or (None,))[0]
        if word != "Collection" or package.dir == BASE:
            raise Refused("%s: inside = %s, which is no Collection of this package's own" % (where, spec["inside"]))
        if spec.get("public") and spec.get("once"):     # load refuses it too: a public record is the package's, every install
            raise Refused("%s: public = True only without once" % where)
        add(parts, "records/%s.json" % hyphenated(name), dict({"kind": found.name}, **body),
            dict(seed("record:%s/%s" % (package.dir, hyphenated(name)), 39, see=("all",) if spec.get("public") else (),
                      inside=[collection_ref(packages, package, spec["inside"])]),
                 **({"once": True} if spec.get("once") else {}), **({"owns": spec["owns"]} if spec.get("owns") else {})))


def add_declarations(package, parts, declared, holds):
    """what the package declares to the core and the records it holds. Each declaration is a GlobalDeclaration filed in
    this version's Setup, at a key of this version (so a newer Setup files its own); `holds` goes on the Setup's body: every
    id a declaration names must be in it, and no two landed Setups hold one id. A package with either gets a Setup even when
    it offers no tool or kind."""
    if not declared and not holds:
        return
    if "setup.json" in parts:
        setup = json.loads(parts["setup.json"])
    else:
        setup = {"kind": "Setup", "name": package.line["name"], "version": setup_version(package)}
    holds = list(holds) + named_in(declared)                 # every id a declaration names is held (core row 5: landing refuses one that is not)
    if holds:
        setup["holds"] = sorted(set(holds))
    add(parts, "setup.json", setup, seed(setup_key(package), 35))
    inside = ["@seed:" + setup_key(package)]
    for key in sorted(declared):
        add(parts, "declarations/%s.json" % key.replace("/", "_"), {"kind": "GlobalDeclaration", "shape": "GlobalDeclaration/1",
            "key": key, "value": declared[key]},
            seed("declaration:%s/%s/%s" % (package.dir, package.line["version"], key), 42, inside=inside))

CORE_LINK_WORDS = {"member", "see", "change", "same-as", "same_as", "in", "owned_by", "keeps"}


def add_link_names(package, parts):
    """Base only: the names of its coded LinkKinds (About -> about at 103), as one LinkKinds record filed in Base's Setup, so the core
    knows them (core_link_names(): LinkKind/LinkKinds records filed in a Setup landed on "all"). The door's binding reads "about"
    by name (core/api/binding.py LINK); with no name declared nobody's record counts. A core link word is never a name here."""
    if "setup.json" not in parts:
        return
    names = {}
    for name, (word, spec) in sorted(package.vocab.items()):
        if word != "LinkKind" or "code" not in spec:
            continue
        snake = re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()
        if snake not in CORE_LINK_WORDS:
            names[str(spec["code"])] = snake
    if names:
        add(parts, "linkkinds.json", {"kind": "LinkKinds", "names": names},
            seed("linkkinds:%s/%s" % (package.dir, package.line["version"]), 43, inside=["@seed:" + setup_key(package)]))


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
    """every Entry against the catalog's nav part and its view against the collection part (pkg/catalog.py), in this package's own compile, so a Shell that
    narrows its catalog refuses the packages that use it until they move. holder (an install, pkg/install.py catalog_holder): the
    provider read by role from the brain; none recorded yet (Installed records before provides was kept), or a compile with no
    brain: the one among the package and its uses. No provider: an Entry with a view is refused (only the catalog checks a view's
    shape: load.py keeps the cross-field rules alone). A refusal names the package, the Entry, a JSON pointer and a sentence"""
    provider = installed_provider(package, holder) if holder is not None else None
    if provider is None:
        provider = catalog_provider(packages, package)
    need = package.line.get("catalog")
    if provider is None:
        if need is not None:
            raise Refused("%s: catalog = %d, and no package it uses provides view.catalog" % (package.line["name"], need))
        from . import catalog
        for name, entry in package.entries.items():   # no catalog to read: only what an Entry is, its name, list and icon
            extra = sorted(k for k in entry if not k.startswith("_") and k not in BARE_ENTRY)
            if extra:
                raise Refused("%s: Entry %s holds %s, and no package it uses provides view.catalog, which says what an Entry may hold "
                              "beyond %s" % (package.line["name"], name, ", ".join(extra), ", ".join(BARE_ENTRY)))
            bad = catalog._data({k: v for k, v in entry.items() if not k.startswith("_")}, "")
            if bad:
                raise Refused("%s: Entry %s at %s %s" % (package.line["name"], name, bad[0] or "/", bad[1]))
        return
    from . import catalog
    where = "%s %s" % (provider.line["name"], provider.line["version"])
    try:
        cat = catalog.read(provider.files.get(catalog.FILE))
    except catalog.Misfit as e:
        raise Refused("%s: provides view.catalog, and its %s at %s %s" % (provider.line["name"], catalog.FILE, e.pointer, e.sentence))
    missing = [part for part in catalog.PARTS if not isinstance(cat["parts"].get(part), dict)]
    if missing and package.entries:              # misfit skips a part the catalog lacks: no Entry goes unchecked that way
        raise Refused("%s: %s provides view catalog %s with no %s part, which says what an Entry and its view may hold" % (
            package.line["name"], where, cat["version"], " or ".join(missing)))
    if need is not None and need > cat["version"]:
        raise Refused("%s: catalog = %d, and %s provides view catalog %d: install a %s whose catalog is %d or more first" % (
            package.line["name"], need, where, cat["version"], provider.line["name"], need))
    for name, entry in package.entries.items():
        bad = catalog.misfit(cat, "nav", {k: v for k, v in entry.items() if not k.startswith("_")}, "")
        if bad:
            raise Refused("%s: Entry %s at %s %s (view catalog %s, %s)" % (package.line["name"], name, bad[0] or "/", bad[1], cat["version"], where))
        if isinstance(entry.get("view"), dict):
            bad = catalog.misfit(cat, "collection", entry["view"], "/view")
            if bad:
                raise Refused("%s: Entry %s at %s %s (view catalog %s, %s)" % (package.line["name"], name, bad[0], bad[1], cat["version"], where))


# the parts compile_package writes itself from a declaration (Colors, Icons, Words, components): never sent, so a release's
# files are compiled again (access_plan.stated) only without them
GENERATED = frozenset({"ui/colors.css", "contracts/colors.json", "contracts/icons.json", "contracts/words.json",
                       "contracts/composition.v1/components.json"})


def compile_package(files_of, name, holder=None):
    """holder: an install's reader of the installed view.catalog provider (check_views); None for a compile with no brain"""
    packages = Packages(files_of)
    package = packages.get(name)
    for used in package.line.get("uses") or {}:
        packages.get(used.lower())                     # every package it uses is there, and loads

    check_views(packages, package, holder)
    check_condition_lists(package)
    parts = {}
    if package.dir == BASE:
        add_base_parts(packages, package, parts)
    types, kinds, flow_tools = add_types(packages, package, parts)
    tools, held = add_tools(packages, package, parts, kinds, flow_tools)
    held_automations = []
    expects = add_behaviour(packages, package, parts, held_automations)
    if package.components:
        from .components import contract
        parts["contracts/composition.v1/components.json"] = dumps(contract(package.components))   # generated, never edited
    if package.words is not None:
        parts["contracts/words.json"] = dumps(package.words)        # generated from the Words declaration, never edited
    shell = package if package.line["name"] == "Shell" else (packages.get("shell") if "Shell" in (package.line.get("uses") or {}) else None)
    icons = icons_of(shell) if shell is not None else None
    if "ui/colors.css" in package.files:
        raise Refused("%s: ui/colors.css is generated from Colors; it is never sent" % package.line["name"])
    if package.colors is not None:
        if package.line["name"] != "Shell":
            raise Refused("%s: only the Shell declares colours; other packages use its tokens" % package.line["name"])
        check_colors(package.colors, package.line["name"])
        parts["contracts/colors.json"] = dumps(package.colors)       # generated from the Colors declaration, never edited
        parts["ui/colors.css"] = colors_css(package.colors).encode()   # generated, served beside shell.css, never edited
    if package is shell and icons:
        parts["contracts/icons.json"] = dumps(icons)                 # generated from ui/icons/*.svg, never edited
    add_seeded(packages, package, parts)
    from .contributions import add_contributions
    contributions = add_contributions(packages, package, parts)   # Columns, PagePart: Contribution records filed in the Setup
    add_files(package, parts)
    declared = {d["key"]: d["value"] for d in package.declarations.values()}
    holds = add_groups(package, parts)
    # a Collection keyed in the key space of one of the package's own Groups is held through that Group, which the Setup holds:
    # listed by itself, a lander who may change the Group but not the Collection (billing:accounts, change only to billing:group)
    # is refused the whole landing (core b2_land_decls: "holds …, which the lander may not change"; Billing 1.9.0, 14 Dec 2026)
    own_groups = {group_key(package, n) for n in package.groups}
    holds += [collection_ref(packages, package, name) for name, (word, spec) in package.vocab.items()
              if word == "Collection" and collection_space(packages, package, name) not in own_groups]
    holds += ["@seed:connection:" + json.loads(p)["name"] for path, p in parts.items()
              if path.startswith("connections/") and not path.endswith(".seed.json")]
    if any(path.startswith("automations/") for path in parts):
        holds.append("@seed:" + package.line["identity"] if package.line.get("identity") else "@identity:automations:" + package.dir)
    if package is shell:
        declared["web.shell"] = add_served(parts, package.line.get("serves"))
        holds += sorted(set(declared["web.shell"].values()))
    add_declarations(package, parts, declared, holds)
    if package.dir == BASE:
        add_link_names(package, parts)
    add_owns(package, parts)
    parts["package.py"] = package.source
    for module in sorted(getattr(package, "modules", ())):     # its own modules (load.py: sent with package.py): in the release, so
        # Keep declarative modules outside generated folders such as tools/ and automations/.
        path = "src/" + module if "/" in module and not module.startswith("src/") else module
        if path in parts and parts[path] != package.files[module]:
            raise Refused(f"{name}: ambiguous package source {path}")
        parts[path] = package.files[module]

    manifest = {
        "package": package.line["name"],
        "version": package.line["version"],
        "uses": package.line.get("uses") or {},
        "types": [body["name"] for body in types],
        "tools": tools,
        "held": held,
        "held_automations": held_automations,
        "setup": setup_key(package) if "setup.json" in parts else None,
        "node_facts": sorted(json.loads(parts["facts.json"])) if "facts.json" in parts else [],
        "sidebar": sidebar(package, types, icons),
        "audience": package.line.get("audience"),
        **({"provides": package.line["provides"]} if package.line.get("provides") else {}),   # the role, kept on its Installed record
        "audiences": audiences_of(packages, package),
        "kinds": kinds,
        "connections": sorted(json.loads(p)["name"] for path, p in parts.items() if path.startswith("connections/")
                              and not path.endswith(".seed.json")),
        "automations": sorted(path for path in parts if path.startswith("automations/") and not path.endswith(".seed.json")),
        "expects": expects,
        "flows": sorted(package.flows),
        **({"contributions": contributions} if contributions else {}),   # their keys: a later install ends what it drops
        **({"members": members_of(parts)} if members_of(parts) else {}),   # [identity key, own Group key]: a later install and
        # uninstall end what it drops (install.dropped_members)
        **({"public": public_of(parts)} if public_of(parts) else {}),   # the seeded records "all" sees: a later install and
        # uninstall end that see on what it drops (install.dropped_public)
        "parts": [{"path": path, "sha256": sha256(content), "bytes": len(content)} for path, content in sorted(parts.items())],
    }
    manifest["names"] = names_of(manifest)
    manifest["digest"] = sha256(json.dumps(manifest["parts"], separators=(",", ":")).encode())
    parts["release.json"] = dumps(manifest)
    return parts


def add_owns(package, parts):
    """the Setup lists every key the package writes in the operator's own key space (owns, core/sql/84-apply.sql): the records the
    core's apply holds as this package's, beside what the Setup files. owns confers nothing: no sight, change, grant or filing. A
    record in a Group's key space is not listed (owns is keys under the lander only); the release record is not either, since every
    release is kept"""
    if "setup.json" not in parts:
        return
    setup = json.loads(parts["setup.json"])
    seeds = [json.loads(c) for p, c in parts.items() if p.endswith(".seed.json") and p != "setup.json.seed.json"]
    owns = sorted({s["key"] for s in seeds if not s.get("space")})
    reserved = [k for k in owns if k.split(":")[0] in ("installed", "release", "setup") or
                (k.startswith("declaration:") and not k.startswith("declaration:%s/" % package.dir))]
    if reserved:                                          # keys only the installer writes, or another package's declarations
        raise Refused("%s: a seed key apply would own is reserved: %s" % (package.dir, ", ".join(reserved[:5])))
    setup["owns"] = owns
    add(parts, "setup.json", setup, json.loads(parts["setup.json.seed.json"]))


def check_condition_lists(package):
    """every condition list the package's Entries and Tools put before the core, held to the core's MAX_CONDITIONS at build time (pkg.load);
    an Automation's when, its for_each's and its steps' are held in automation_body. An Entry's view.hide and view.upcoming among
    each become one all-list of a ne per value (Shell host.js ofType); its filters, one condition per field a person narrows by."""
    for class_name, entry in package.entries.items():
        owner, view = "%s.%s" % (package.line["name"], class_name), entry.get("view") or {}
        for part in ("hide", "upcoming"):
            if isinstance(view.get(part), dict) and isinstance(view[part].get("among"), list):
                cap_conditions(owner, "view.%s" % part, len(view[part]["among"]))
        if isinstance(view.get("filters"), list):
            cap_conditions(owner, "view.filters", len(view["filters"]))
    for class_name, tool in package.tools.items():
        owner = "%s.%s" % (package.line["name"], class_name)
        cap_when(owner, "when", tool.when)
        for step in tool.steps:
            if isinstance(getattr(step, "args", None), dict):
                cap_when(owner, "%s where" % getattr(step, "action", "step"), step.args.get("where"))


def names_of(manifest):
    """the names a release declares that are unique across installed packages (matrix: Types, Flows, tools, sidebar labels,
    Connections), and its Kinds, which land one setup a kind (kind.v1)"""
    return {"Type": sorted(manifest["types"]), "Kind": sorted(manifest["kinds"]), "Flow": manifest["flows"],
            "Connection": manifest["connections"], "tool": sorted(manifest["tools"] + [h["name"] for h in manifest["held"]]),
            "label": sorted(e["label"] for section in manifest["sidebar"] for e in section["entries"])}


# ── Small helpers ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def dumps(value):
    return (json.dumps(value, ensure_ascii=False, indent=1) + "\n").encode()


def sha256(content):
    return hashlib.sha256(content).hexdigest()


def snake(name):
    """StoryView -> story_view"""
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def hyphenated(name):
    """AgentSessions -> agent-sessions"""
    return re.sub(r"(?<!^)(?=[A-Z])", "-", name).lower()


def plural(name):
    """Story -> Stories; AgentSession -> Agent sessions; OAuthConnection -> OAuth connections. A word starts at a capital
    after a small letter or digit, so a run of capitals stays one word (OAuth, URL, API) and keeps its case"""
    words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name).split()
    words = [words[0]] + [word if sum(c.isupper() for c in word) > 1 else word.lower() for word in words[1:]]
    last = words[-1]
    if last.endswith("y") and last[-2:-1] not in "aeiou":
        words[-1] = last[:-1] + "ies"
    else:
        words[-1] = last + ("es" if last.endswith("s") else "s")
    return " ".join(words)
