"""What a compiled release refers to that another package may own, and what it owns itself: (sort, name) pairs read from
the compiled parts at the places where a name of that sort stands and nothing else can. install/declared.py refuses one that nobody
declares; the brain itself refuses a record's name that leads nowhere.

  record      a record by its key: @seed:<key>, @seed{<key>}, @space{<group key>|...} (the group), @identity:<anchor>, {"key": "<a:b>"}
              in a page's read; a Group as an audience, a Collection as a scope or a place to file, a Type a contribution is added to
  kind        a Type by name: an automation's trigger, for_each, created record and each_linked; a mapping's node; a tool's find,
              created record and `on`; a page's reads, conditions on a record's kind, kind / create / write of its parts; a list's
              linked, joined, refs, calls and places_kind; a written record's own kind, record_kind and row_type
  connection  a Connection by name: an automation's request, grant, for_each and condition on fact.connection; a mapping's grant;
              a page's and a list's connection; a Type's read_from; a declaration's connection
  tool        a tool by name: a Type's written_by
  account     an account.new key: account.right:<key>:<who>, scope = {"account": key}, in = {"account": key, ...}
  link        a link code from 100 up (below it the core's own): tools, automations, mappings, pages, lists
  identity    @identity:<anchor>, a package's automation identity
  id          a record by its id: how a part may name one that is on the brain

Left out, because only free text holds them: names in a practice's prose, in a tool's how or note, in ui/*.js and served files
(pkg.seam_uses counts those in the source), a fact's own kind (no record declares it), and a stage or label equal to a name. A
field or a view is another package's only beside the kind it is of, which is read here. A step's action and a page's component are
the core's and the Shell's, refused by the compiler when unknown, and the Shell is in `uses` of every package that draws."""
import ast
import functools
import json
import re

from pkg.corepath import core_path
from pkg.words import collection_key, connection_key, group_key, snake


def unique_names(manifest):
    """the names a release declares that are unique across installed packages (matrix: Types, Flows, tools, sidebar labels,
    Connections), and its Kinds, which land one setup a kind (kind.v1)"""
    return {"Type": sorted(manifest["types"]), "Kind": sorted(manifest["kinds"]), "Flow": manifest["flows"],
            "Connection": manifest["connections"], "tool": sorted(manifest["tools"] + [h["name"] for h in manifest["held"]]),
            "label": sorted(e["label"] for section in manifest["sidebar"] for e in section["entries"])}


RECORD = re.compile(r"@(seed:|identity:|seed\{|space\{)([A-Za-z0-9_:/.\-]*[A-Za-z0-9_])")
ID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b")
KIND = re.compile(r"[A-Z][A-Za-z0-9]{0,63}")
SLUG = re.compile(r"[a-z][a-z0-9-]{0,40}")
KEYED = re.compile(r"[a-z][a-z0-9_-]*(?::[A-Za-z0-9_./-]+)+")
ACCOUNT = re.compile(r"[a-z][a-z0-9_-]{0,63}")
LINK_FROM = 100                                                # core/api: a link kind below this is the core's own
CONNECTS = {"connection", "grant"}
KIND_OF = {"kind", "create", "write", "calls", "places_kind", "of"}   # in a page or a list: the value is a Type's name when it looks like one
# records no package makes (shared/checks/gates/pkgkeys ALLOW, and operator:connections, the collection the broker reads: connstandcheck.sh)
CORE_RECORDS = {"operator:group", "operator:connections"}


@functools.lru_cache(maxsize=None)
def core_kinds():
    """the core's own kinds (core/api/records/search.py CORE_KINDS, read from the pinned source) and what it reads of every Setup"""
    tree = ast.parse(open(core_path("api", "records", "search.py")).read())
    for node in tree.body:
        if isinstance(node, ast.Assign) and [getattr(t, "id", None) for t in node.targets] == ["CORE_KINDS"]:
            return frozenset(ast.literal_eval(node.value.args[0])) | {"Mapping", "GlobalDeclaration", "LinkKinds", "Node"}
    raise ValueError("core/api/records/search.py sets no CORE_KINDS")


def docs(parts):
    for path, content in sorted(parts.items()):
        top = path.split("/")[0]
        if path.endswith(".seed.json") or path.endswith(".json") and top not in ("release.json", "ui", "served", "contracts"):
            yield path, top, json.loads(content)


def nodes(value, at=()):
    """every object in value, with the keys that lead to it"""
    if isinstance(value, dict):
        yield at, value
        for k, v in value.items():
            yield from nodes(v, at + (k,))
    elif isinstance(value, list):
        for v in value:
            yield from nodes(v, at)


def words(value):
    """a value's strings: itself, or each of a list's"""
    return [v for v in (value if isinstance(value, list) else [value]) if isinstance(v, str)]


def names(parts):
    """{(sort, name)}: what these parts declare"""
    folder = json.loads(parts["release.json"])["package"].lower()
    out = {("record", "automations:" + folder), ("identity", "automations:" + folder)}
    for path, top, doc in docs(parts):
        if path.endswith(".seed.json"):
            out.add(("record", doc["key"]))
        elif top == "types":
            out.add(("kind", doc["name"]))
        elif top == "connections":
            out.add(("connection", doc["name"]))
        elif top == "tools":
            out.add(("tool", doc["name"]))
        elif top == "declarations" and doc["key"].startswith("account.new:"):
            out.add(("account", doc["key"][len("account.new:"):]))
    return out | {("link", code) for code in link_codes(parts.get("package.py", b""))}


@functools.lru_cache(maxsize=None)
def link_codes(source):
    """the codes a package.py's LinkKinds take (linkkinds.json leaves out "in", a word of the core's)"""
    tree = ast.parse(source)
    return frozenset(line.value.value for c in tree.body if isinstance(c, ast.ClassDef) and [getattr(b, "id", None) for b in c.bases] == ["LinkKind"]
            for line in c.body if isinstance(line, ast.Assign) and [getattr(t, "id", None) for t in line.targets] == ["code"])


def references(parts):
    """{(sort, name): [the parts that name it]}, its own names included"""
    out = {}

    def say(sort, name, path):
        at = out.setdefault((sort, name), [])
        if path not in at:
            at.append(path)

    def kinds(value, path):
        for v in words(value):
            if KIND.fullmatch(v):
                say("kind", v, path)

    for path, top, doc in docs(parts):
        text = json.dumps(doc, ensure_ascii=False)
        for how, key in RECORD.findall(text):
            say("identity" if how == "identity:" else "record", key, path)
        for record_id in ID.findall(text):
            say("id", record_id, path)
        if path.endswith(".seed.json") or top in ("setup.json", "linkkinds.json", "facts.json"):
            continue
        if top == "declarations":
            found = re.match(r"account\.right:([a-z][a-z0-9_-]{0,63}):", doc["key"])
            if found:
                say("account", found.group(1), path)
        if top in ("types", "kinds"):
            for name in words(doc.get("written_by") or []):
                if name != "install":                      # the install itself, no tool
                    say("tool", name, path)
            for name in words(doc.get("read_from") or []):
                say("connection", name, path)
        if top == "tools":
            kinds(doc.get("on"), path)
            for call in doc.get("calls") or []:
                if call.get("op") == "find":
                    kinds(call.get("kind"), path)
                if call.get("op") == "node" and isinstance(call.get("body"), dict):
                    kinds(call["body"].get("kind"), path)
        if top == "records":
            for field in ("kind", "record_kind", "row_type"):
                kinds(doc.get(field), path)
        for at, node in nodes(doc):
            last = at[-1] if at else ""
            for field in ("kind", "code", "link"):
                if isinstance(node.get(field), int) and not isinstance(node[field], bool) and node[field] >= LINK_FROM:
                    say("link", node[field], path)
            for field in CONNECTS:
                for name in words(node.get(field)):
                    if SLUG.fullmatch(name) and top != "connections":
                        say("connection", name, path)
            if str(node.get("path", "")).endswith("fact.connection"):
                for name in words(node.get("value")):
                    say("connection", name, path)
            if last in ("in", "scope") and isinstance(node.get("account"), str) and ACCOUNT.fullmatch(node["account"]):
                say("account", node["account"], path)
            if top == "automations":
                if last in ("trigger", "for_each", "each_linked") or last == "body" and "kind" in node:
                    kinds(node.get("kind"), path)
                if node.get("path") in ("record.kind", "node.kind"):
                    kinds(node.get("value"), path)
            if top == "mappings" and last == "node":
                kinds(node.get("kind"), path)
            if top == "types":
                page = at[0] if at else ""
                if page in ("projections", "composition", "list_view", "list_command"):
                    for field in KIND_OF:
                        kinds(node.get(field), path)
                    for field in ("ends", "hops"):
                        kinds(node.get(field), path)
                    if page == "list_view" and last == "refs":
                        for value in node.values():
                            kinds(value, path)
                    for compared in node.values():             # a condition on a record's kind: {"$eq": ["@/body/kind", "Article"]}
                        if isinstance(compared, list) and any(isinstance(v, str) and v.endswith("/kind") for v in compared):
                            for v in compared:
                                kinds(v, path)
                    if isinstance(node.get("key"), str) and KEYED.fullmatch(node["key"]) and "args" in at:
                        say("record", node["key"], path)
    return out


def declared(spec):
    """{(sort, name)}: what a package's source declares (pkg.load), without compiling it: enough to say a name has an owner"""
    out = {("kind", name) for name in spec.classes} | {("tool", snake(name)) for name in spec.tools}
    out |= {("link", code) for code in link_codes(spec.source)}
    out |= {("account", d["key"][len("account.new:"):]) for d in spec.declarations.values() if d["key"].startswith("account.new:")}
    for connection in spec.connections.values():
        out |= {("connection", connection.body["name"]), ("record", connection_key(connection.body["name"]))}
    out |= {("record", collection_key(spec, name)) for name, (word, _) in spec.vocab.items() if word == "Collection"}
    return out | {("record", group_key(spec, name)) for name in spec.groups} | {("record", "type:" + name) for name in spec.classes}


def in_force(release, installed):
    """{(sort, name)}: what a package in force declares, from its release record and its Installed record. A release keeps its names and
    its package.py, so nothing of it is compiled."""
    held = release.get("names") or {}
    out = {(sort, name) for sort, what in (("kind", "Type"), ("connection", "Connection"), ("tool", "tool")) for name in held.get(what, ())}
    out |= {("account", key[len("account.new:"):]) for key in installed.get("declares") or {} if key.startswith("account.new:")}
    return out | {("link", code) for code in link_codes((release.get("files") or {}).get("package.py", "").encode())}


def said(sort, name):
    return {"account": "account key %s", "link": "link code %s", "id": "record %s"}.get(sort, sort + " %s") % name
