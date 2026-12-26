"""X.field: a Seeded record's body field, read where a step needs the same text, so it is written once.

    class RecapPractice(Seeded):                 # Calls
        kind = JobPractice
        body = {"job": "Recap this call", "role": "meetings", ...}

    steps = [do.use(MakeAgentJob, title=RecapPractice.job, ...)]                    # Calls, or Meetings with from calls import RecapPractice
    steps = [do.find(kind="JobPractice", where={"all": [{"path": "record.job", "op": "eq", "value": NextMovesPractice.job}]})]

At load, in a Tool's or an Automation's steps, and in a StepTemplate's steps and Param defaults when it is used, each
<Seeded class>.<field> is replaced by that field's literal text in the class's body, so the steps hold the text itself before any
reader sees them and a package compiles as if it had typed it. The class is the package's own Seeded or one it imports from a
package it uses; a template's are read in the template's package. Refused: a name that is no Seeded, a field its body does not
hold, and a field that is not a literal text (a text_file, a number). A load with no way to read another package (one that needs
only the Package line) leaves the class unread, as it leaves one using another package's StepTemplate.
"""
import ast


class Refused(Exception):
    pass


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


def once(classdef, where):
    """Refuses a word or an inner class that a class says twice: the last one would count, and a reader of the file sees the first."""
    said = [line.name if isinstance(line, ast.ClassDef) else assigned_name(line) for line in classdef.body]
    twice = sorted({name for name in said if name and said.count(name) > 1})
    if twice:
        raise Refused("%s: %s: %s declared twice: keep one" % (where, classdef.name, ", ".join(twice)))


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
            return ""                          # files' first pass reads only the .py sources, to learn Package(files=...)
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


class Unresolved(Exception):
    """a read of another package's Seeded in a load that cannot read other packages"""


def seeded_bodies(tree):
    """every `class X(Seeded): body = {...}` of a package, as written: {X: {field: value node}}, read before any class so a step
    may name one declared below it"""
    out = {}
    for st in tree.body:
        if isinstance(st, ast.ClassDef) and len(st.bases) == 1 and getattr(st.bases[0], "id", None) == "Seeded":
            for line in st.body:
                if (isinstance(line, ast.Assign) and len(line.targets) == 1 and getattr(line.targets[0], "id", None) == "body"
                        and isinstance(line.value, ast.Dict)):
                    out[st.name] = {k.value: v for k, v in zip(line.value.keys, line.value.values)
                                    if isinstance(k, ast.Constant) and isinstance(k.value, str)}
    return out


def body_of(package, name, where, seeded=None):
    """the body of the Seeded a name means in a package: its own, else one it imports, through `seeded` (the package being read asks for
    what a template of another package names), else through package.resolve_seeded"""
    seeded = seeded or package.resolve_seeded
    if name in package.seeded_bodies:
        return package.seeded_bodies[name]
    if name in package.imports:
        folder, original = package.imports[name]
        if seeded is None:
            raise Unresolved(name)
        body = seeded(folder, original)
        if body is None:
            raise Refused("%s: %s.<field>: %s is not a Seeded of %s" % (where, name, original, folder))
        return body
    raise Refused("%s: %s.<field>: %s is not a Seeded this package declares or imports" % (where, name, name))


class SeededFields(ast.NodeTransformer):
    def __init__(self, package, where, seeded=None):
        self.package, self.where, self.seeded = package, where, seeded

    def visit_Attribute(self, node):
        if not isinstance(node.value, ast.Name) or node.value.id in self.package.markers:
            return self.generic_visit(node)         # arg.x, fact.body.y, do.use: pkg words, read by the compiler
        name, field = node.value.id, node.attr
        body = body_of(self.package, name, self.where, self.seeded)
        if field not in body:
            raise Refused("%s: %s.%s: %s's body has no %s (it holds %s)" % (self.where, name, field, name, field, ", ".join(body)))
        value = body[field]
        if not (isinstance(value, ast.Constant) and isinstance(value.value, str)):
            raise Refused("%s: %s.%s: only a literal text of a Seeded's body is read; %s is %s" % (self.where, name, field, field, ast.unparse(value)))
        return ast.copy_location(ast.Constant(value.value), node)


def with_seeded(node, package, where, seeded=None):
    """node with each <Seeded>.<field> in it replaced by that field's text, as package means the name"""
    return SeededFields(package, where, seeded).visit(node)


def steps_with_seeded(steps, package, where):
    """a Tool's or Automation's steps, each <Seeded>.<field> replaced in place"""
    steps[:] = [with_seeded(s, package, where) for s in steps]
