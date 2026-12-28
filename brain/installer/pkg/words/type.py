"""A Type: its fields, who may see and change its records, its title, its key."""
import re

from pkg.read import BASE, Refused
from .answer import answer_words
from .fields import field_spec, kind_field, loosens, read_fields_class
from .flow import flow_data, flow_fields, move_tools, moves_of
from .group import base_value
from .link import link_code_of, linked_link_of
from .names import Found, setup_key, snake, uses_closure
from .page import add_view, linked_drawn, views_by_type
from .part import SEEN_BY_ALL, add, seed
from .written_by import writers_of

HEAD_TIMES = ("at", "seq")   # a record's own times, read from its head, never its body (Shell host.js HEAD)
META = {"retired_fields", "abstract", "strict", "key", "key_prefix", "icon", "sourced", "written_by", "read_from", "title", "requires", "stands_alone", "answer"}   # sourced: drawn stale once a record it is About changes after it   # icon: the one its sidebar entry and pins take, from the Shell's set


# abstract: a base for other Types, never a Type itself; strict: its records are checked; key: the field that names a record made
# from outside, unique within its owner's group; key_prefix: put before that value in the key (default: the Type's name and a colon)
# written_by = "install" (Base and the Shell only): only the install writes its records (seeded: ViewWords; compiled: the Shell's
# Contribution); a tool or an automation that makes one is refused
# written_by = ["<Tool>", ...]: only these tools of the Type's own package write its records; every other tool, and every automation
# and mapping of any package, that creates, edits, ends or unends one is refused (written_by_guard)
# requires = ["<relation>", ...]: the links a record of it needs; stands_alone = "<why>": it needs none. Read by the schema checks only
# (moves/checks.py), in no compiled record
# title = ["<field>", ...]: what a record of it is called, the first of these fields it holds (a StripeCustomer: name, else email,
# else its Stripe id); compiled into the Type body as title_fields, which lists and boxes read before the record's kind
# answer = {...}: a person answers a record of it with one press on the core's own page; the words are in answer.py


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
    # Type of the package (for a package of many Types, a batch past the core's bound)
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
        body["written_by"] = sorted(snake(t) for t in meta["written_by"])   # the only tools that write its records
    if "title" in meta:
        body["title_fields"] = title_fields(meta["title"], fields, "%s.%s" % (package.dir, cls.name))
    if "answer" in meta:
        body["answer"] = answer_words(packages, package, meta["answer"], fields, "%s.%s" % (package.dir, cls.name))
    if "read_from" in meta:
        rf = meta["read_from"]
        if not isinstance(rf, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", rf):
            raise Refused("%s.%s: Meta read_from is a source's name: lowercase letters, digits and -" % (package.dir, cls.name))
        body["read_from"] = rf                    # the source its records are read from (a Connection's name): a box over them is as fresh as the last run of every Automation with a step that requests that connection (their run facts), all ok
    # an Entry's order, then each of its columns, is a list order the core allows on this Type (core/api/records/search.py); the first is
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
        named += [v["bar"]] if v.get("bar") else []   # the field drawn as one bar over the list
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


LINKED_NAME_MAX = 40   # a drawn <key>_<field> column name: the Shell catalog's limit for a column


def add_types(packages, package, parts):
    """every Type that is not abstract, with its View if it has one, and the Kind/2 the core checks its records against;
    returns their bodies, the Kinds' names, and the tools of the Flows the Types are on"""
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
        add(parts, "types/%s.json" % cls.name, body, seed("type:" + cls.name, order, see=SEEN_BY_ALL))
        refuse = package.dir == BASE or body.get("strict") is True
        add(parts, "kinds/%s.json" % cls.name, kind_of(body, flow, data, refuse),
            seed("kind:" + cls.name, 37, inside=["@seed:" + setup_key(package)], see=SEEN_BY_ALL))
        bodies.append(body)
        kinds.append(cls.name)
        if flow:
            for move_name, move in data["moves"].items():
                if "by" in move and move["by"] not in package.tools:
                    raise Refused("%s.%s: move %s is by %s, no Tool of this package" % (package.dir, flow.name, move_name, move["by"]))
            tools += move_tools(flow.spec, cls.name, data, says_next="next" in body.get("fields", {}))
    return bodies, kinds, tools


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


def made_type(packages, package, kind):
    """the Type a create's kind names: one the package declares or imports, else one of a package it uses (a create names its
    kind as text, so Email makes an AgentJob without importing it); None when no such Type is there"""
    found = packages.seek(package, kind)
    if found is None:
        for folder, used in sorted(uses_closure(packages, package).items()):
            if kind in used.classes:
                found = Found("type", used, kind, used.classes[kind])
                break
    if not found or found.what != "type" or found.spec.meta.get("abstract"):
        return None
    return found


INSTALL_WRITES = (BASE, "shell")   # the packages whose Types may say Meta written_by = "install"


def read_type_class(classdef, word, package, where):
    """`class Story(Named)`: its Field lines, its access, its flow and its Meta."""
    package.classes[classdef.name] = read_fields_class(classdef, word, package, where)
