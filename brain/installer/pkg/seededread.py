"""pkg.seededread · X.field: a Seeded record's body field, read where a step needs the same text, so it is written once.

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

from .load import Refused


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


def body_of(package, name, where):
    """the body of the Seeded a name means in a package: its own, else one it imports (through package.resolve_seeded)"""
    if name in package.seeded_bodies:
        return package.seeded_bodies[name]
    if name in package.imports:
        folder, original = package.imports[name]
        if package.resolve_seeded is None:
            raise Unresolved(name)
        body = package.resolve_seeded(folder, original)
        if body is None:
            raise Refused("%s: %s.<field>: %s is not a Seeded of %s" % (where, name, original, folder))
        return body
    raise Refused("%s: %s.<field>: %s is not a Seeded this package declares or imports" % (where, name, name))


class Read(ast.NodeTransformer):
    def __init__(self, package, where):
        self.package, self.where = package, where

    def visit_Attribute(self, node):
        if not isinstance(node.value, ast.Name) or node.value.id in self.package.markers:
            return self.generic_visit(node)         # arg.x, fact.body.y, do.use: pkg words, read by the compiler
        name, field = node.value.id, node.attr
        body = body_of(self.package, name, self.where)
        if field not in body:
            raise Refused("%s: %s.%s: %s's body has no %s (it holds %s)" % (self.where, name, field, name, field, ", ".join(body)))
        value = body[field]
        if not (isinstance(value, ast.Constant) and isinstance(value.value, str)):
            raise Refused("%s: %s.%s: only a literal text of a Seeded's body is read; %s is %s" % (self.where, name, field, field, ast.unparse(value)))
        return ast.copy_location(ast.Constant(value.value), node)


def read(node, package, where):
    """node with each <Seeded>.<field> in it replaced by that field's text, as package means the name"""
    return Read(package, where).visit(node)


def read_steps(steps, package, where):
    """a Tool's or Automation's steps, each <Seeded>.<field> replaced in place"""
    steps[:] = [read(s, package, where) for s in steps]
