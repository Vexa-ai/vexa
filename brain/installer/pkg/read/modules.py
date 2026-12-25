"""Declarative package modules and typed graph declarations. No Python code is executed."""
import ast
import re

from .values import Refused

SECTIONS = {
    "views": {"View", "Entry", "PagePart", "Columns", "HomeBox", "Component", "Words", "Colors"},
    "tools": {"Tool", "StepTemplate"},
    "automations": {"Automation"},
    "connections": {"Connection", "Mapping"},
    "setup": {"Seeded", "Group", "Collection", "Declaration", "Act", "Audience"},
    "models": set(),  # concrete types may inherit another package's abstract type
}


def check_section(section, item, location):
    if not section or isinstance(item, ast.ImportFrom):
        return
    if isinstance(item, ast.Expr) and isinstance(item.value, ast.Constant) and isinstance(item.value.value, str):
        return
    if section == "setup" and isinstance(item, ast.Assign):
        return
    if isinstance(item, ast.ClassDef) and len(item.bases) == 1:
        base = getattr(item.bases[0], "id", None)
        if section == "models" and base and not any(base in allowed for allowed in SECTIONS.values()):
            return
        if base in SECTIONS[section]:
            return
    raise Refused(f"{location}: declaration does not belong in {section}")


def check_update(old, new):
    """Preserve the installed graph contract through package updates."""
    retired = set(old.get("retired_fields", ()))
    if retired.intersection(new["fields"]) or not retired.issubset(new.get("retired_fields", ())):
        raise Refused(new["name"] + ": preserve retired field names")
    edges = old.get("relations") or {}
    if not edges:
        return
    owner = new["name"]
    if old.get("strict") and not new.get("strict"):
        raise Refused(f"{owner}: cannot weaken a strict graph type")
    current = list((new.get("relations") or {}).values())
    for name, spec in edges.items():
        if name not in new.get("relations", {}) and name not in new.get("retired_fields", ()):
            raise Refused(f"{owner}.{name}: reserve the old name in retired_fields when renaming a relation")
        if name in new["fields"] or spec not in current:
            raise Refused(f"{owner}.{name}: preserve the installed relation, direction and target")


def expand_modules(tree, package):
    """Expand explicit 'from . import a, b' in manifest order before reading keys or templates.
    Named imports of individual Connection classes retain their original semantics.
    """
    merged, modules, dependencies, imports = [], {}, [], {}
    for line in tree.body:
        if not (isinstance(line, ast.ImportFrom) and line.level == 1 and (not line.module or line.module in SECTIONS)):
            merged.append(line)
            continue
        for alias in line.names:
            name = (line.module + "." if line.module else "") + alias.name
            if alias.asname or not re.fullmatch(r"[a-z][a-z0-9_]{0,40}", alias.name) or name in modules or alias.name == "package":
                raise Refused(f"{package.dir}: invalid or repeated module {name}")
            path = name.replace(".", "/") + ".py"
            if "/" in path and "src/" + path in package.files:
                if path in package.files:
                    raise Refused(f"{package.dir}: duplicate source {path}")
                path = "src/" + path
            if path not in package.files:
                raise Refused(f"{package.dir}: missing module {path}")
            package.modules.add(path)
            try:
                content = ast.parse(package.files[path], package.dir + "/" + path)
            except (SyntaxError, ValueError) as err:
                raise Refused(f"{package.dir}/{path}: {err}") from err
            exports = modules[name] = set()
            for item in content.body:
                location = f"{package.dir}/{path} line {item.lineno}"
                check_section(line.module, item, location)
                if isinstance(item, ast.ImportFrom) and item.level:
                    if not item.module or item.level > (2 if line.module else 1):
                        raise Refused(f"{location}: import names from a sibling module")
                    for a in item.names:
                        if a.asname:
                            raise Refused(f"{location}: sibling imports cannot use aliases")
                        origin = line.module + "." + item.module if line.module and item.level == 1 else item.module
                        dependencies.append((location, origin, a.name))
                    continue
                if isinstance(item, ast.ClassDef):
                    if any(getattr(b, "id", None) == "LinkKind" for b in item.bases):
                        raise Refused(f"{location}: declare link codes in package.py")
                    exports.add(item.name)
                elif isinstance(item, ast.Assign):
                    for target in item.targets:
                        if not isinstance(target, ast.Name) or target.id == "package":
                            raise Refused(f"{location}: only package.py declares the package")
                        exports.add(target.id)
                merged.append(item)
    for location, module, symbol in dependencies:
        if symbol not in modules.get(module, ()):
            raise Refused(f"{location}: missing {module}.{symbol} in package manifest")
    if modules:
        # Component names and the schema primitives inside their definitions
        # occupy distinct namespaces in the declarative language.
        components = {item.name for item in merged if isinstance(item, ast.ClassDef)
                      and len(item.bases) == 1 and getattr(item.bases[0], "id", None) == "Component"}
        for item in merged:
            if isinstance(item, ast.ImportFrom):
                for a in item.names:
                    key = a.asname or a.name
                    if item.module == "pkg" and not a.asname and key in components and key in {"Text", "Items", "Type"}:
                        continue
                    binding = (item.level, item.module, a.name)
                    if imports.setdefault(key, binding) != binding:
                        raise Refused(f"{package.dir}: conflicting import {key}")
            elif isinstance(item, (ast.ClassDef, ast.Assign)):
                names = [item.name] if isinstance(item, ast.ClassDef) else [n.id for n in item.targets if isinstance(n, ast.Name)]
                for key in names:
                    if key in imports:
                        raise Refused(f"{package.dir}: duplicate declaration or import {key}")
                    imports[key] = None
    tree.body = merged


def expand_relations(tree, package):
    """Resolve class members into the ordinary links and do.link expressions.
    Keep one stored edge regardless of which side a view reads.
    """
    forward, reverse = {}, {}
    for cls in tree.body:
        if not isinstance(cls, ast.ClassDef):
            continue
        keep, names = [], set()
        for line in cls.body:
            if not (isinstance(line, ast.Assign) and len(line.targets) == 1 and isinstance(line.targets[0], ast.Name)):
                keep.append(line)
                continue
            name = line.targets[0].id
            key = (cls.name, name)
            v = line.value
            word = v.func.id if isinstance(v, ast.Call) and isinstance(v.func, ast.Name) else None
            where = f"{package.dir}.{cls.name}.{name}"
            if key in forward or key in reverse or (word in ("Relation", "Reverse") and name in names):
                raise Refused(f"{where}: duplicate relation or field")
            names.add(name)
            if word not in ("Relation", "Reverse"):
                keep.append(line)
                continue
            arg = v.args[0] if len(v.args) == 1 else None
            if word == "Relation":
                target = arg.id if isinstance(arg, ast.Name) else arg.value if isinstance(arg, ast.Constant) else None
                if not isinstance(target, str) or not target.isidentifier() or len(v.keywords) != 1 or v.keywords[0].arg != "via" or not isinstance(v.keywords[0].value, ast.Name):
                    raise Refused(f"{where}: Relation(Type, via=LinkKind)")
                forward[key] = (target, v.keywords[0].value.id, "out")
            else:
                if v.keywords or not isinstance(arg, ast.Attribute) or not isinstance(arg.value, ast.Name):
                    raise Refused(f"{where}: Reverse(Type.relation)")
                reverse[key] = (arg.value.id, arg.attr)
        cls.body = keep
    for key, other in reverse.items():
        spec = forward.get(other)
        if not spec or spec[0] != key[0] or spec[2] != "out":
            raise Refused(f"{package.dir}.{key[0]}.{key[1]}: reverse must name a direct relation to {key[0]}")
        forward[key] = (other[0], spec[1], "in")
    package.relations = forward
    for cls in tree.body:
        if not isinstance(cls, ast.ClassDef):
            continue
        lower_traversals(cls, package)


def lower_traversals(cls, package):
    """Prove both endpoint types before lowering each traversal to the existing vocabulary."""
    where = f"{package.dir}.{cls.name}"
    base = getattr(cls.bases[0], "id", None) if len(cls.bases) == 1 else None
    members = {}
    for line in cls.body:
        if isinstance(line, ast.Assign) and len(line.targets) == 1 and isinstance(line.targets[0], ast.Name):
            name = line.targets[0].id
            if name in members and base in ("Tool", "View"):
                raise Refused(f"{where}: repeated member {name}")
            members[name] = line.value
    opened = getattr(members.get("on"), "id", None)
    handles = {}
    steps = members.get("steps")

    def endpoint(arg):
        if isinstance(arg, ast.Name) and arg.id == "it":
            return opened
        if isinstance(arg, ast.Attribute) and getattr(arg.value, "id", None) == "arg":
            spec = members.get(arg.attr)
            if isinstance(spec, ast.Call) and getattr(spec.func, "id", None) == "Ref" and len(spec.args) == 1:
                return getattr(spec.args[0], "id", None)
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            return handles.get(arg.value)

    def visit(node, item=None, step=False):
        if not isinstance(node, ast.Call):
            for child in ast.iter_child_nodes(node):
                visit(child, item)
            return
        fn = getattr(node.func, "id", None)
        op = node.func.attr if isinstance(node.func, ast.Attribute) and getattr(node.func.value, "id", None) == "do" else None
        if fn == "each" and len(node.args) == 1:
            inner = visit(node.args[0], item)
            for kw in node.keywords:
                visit(kw.value, inner)
            return
        if step and op == "create":
            kw = {k.arg: k.value for k in node.keywords}
            name = getattr(kw.get("as_"), "value", None)
            body = kw.get("body")
            if isinstance(name, str) and isinstance(body, ast.Dict):
                kinds = [v for k, v in zip(body.keys, body.values) if getattr(k, "value", None) == "kind"]
                if name in handles or len(kinds) != 1:
                    raise Refused(f"{where}: ambiguous created record {name}")
                handles[name] = getattr(kinds[0], "value", None)
        read = fn == "links"
        if not (read or op in ("link", "unlink")) or len(node.args) != (2 if read else 1):
            for child in ast.iter_child_nodes(node):
                visit(child, item)
            return
        ref = node.args[-1]
        if not isinstance(ref, ast.Attribute) or not isinstance(ref.value, ast.Name):
            return
        owner = ref.value.id
        if (owner, ref.attr) not in package.relations:
            raise Refused(f"{where}: unknown relation {owner}.{ref.attr}")
        target, via, direction = package.relations[owner, ref.attr]
        if read:
            start = getattr(node.args[0], "id", None)
            if base != "View" or owner != {"it": opened, "at": item}.get(start) or node.keywords:
                raise Refused(f"{where}: links needs a {owner} and derives direction and kind")
            node.keywords = [ast.keyword(arg="dir", value=ast.Constant(direction)),
                             ast.keyword(arg="kind", value=ast.Name(id=target, ctx=ast.Load()))]
        else:
            if base != "Tool" or not step or direction != "out":
                raise Refused(f"{where}: write the forward side in a tool step")
            args = {k.arg: k.value for k in node.keywords}
            if len(args) != len(node.keywords) or endpoint(args.get("frm")) != owner or endpoint(args.get("to")) != target:
                raise Refused(f"{where}: {owner}.{ref.attr} requires {owner} to {target}")
        node.args[-1] = ast.copy_location(ast.Name(id=via, ctx=ast.Load()), ref)
        ast.fix_missing_locations(node)
        return target

    for value in members.values():
        if value is steps and isinstance(steps, ast.List):
            for call in steps.elts:
                visit(call, step=True)
        else:
            visit(value)
