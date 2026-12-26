"""StepTemplate: a named list of steps with parameters, declared by one package and used by any package that uses it.

    from pkg import StepTemplate, Param, do
    from base import About

    class MakeAgentJob(StepTemplate):
        '''what the steps do'''
        title = Param()                       # required
        handle = Param(default="job")         # optional: its default when left out
        key = Param(default=None)             # optional: left out, a keyword or dict entry it fills is left out too
        steps = [do.create(as_=handle, body={"kind": "AgentJob", "title": title, "how": f"Follow the {title} practice."}),
                 do.link(About, frm=handle, to=...)]

    from jobs import MakeAgentJob             # imported the way a Type is
    class RecapAgain(Tool):
        steps = [do.use(MakeAgentJob, title="Recap this call", about=arg.meeting, practice="Meeting"), do.fact(...)]

It is data and one constructor: no class of its own is made, nothing is compiled for it. At load, each do.use(T, p=v) in a Tool's,
an Automation's or a template's steps is replaced, in place, by T's steps with every parameter's name put back as the value it
was given, so the steps are plain steps before any reader sees them, and a package compiles as if it had written them by hand.
An f-string in a template joins text: each part a parameter given a literal. A name in a template's steps that is not a
parameter or a pkg word is a class of the template's package (About): the using package gets it as an import, and is refused
when it already means something else by that name. A default may name a parameter declared before it (job = Param(default=title)):
left out, it is that parameter's value. Only a Param(default=None) is left out: when it is not given, or given None. A step whose
positional argument is a parameter left out is left out whole (do.link(link, ...) with link left out: no link). A dict entry
**<param> spreads the dict it is given into that place; left out, it adds nothing. Refused: an unknown parameter, a missing
required one, None given to a required parameter or to one whose default is not None (None never drops a step or an entry a
parameter with a value fills), a template that uses itself (directly or through another), and a use of anything that is not a
StepTemplate. A <Seeded>.<field> given to a parameter, or in a template's steps or defaults, is read first (read/values.py):
do.use(MakeAgentJob, title=RecapPractice.job, ...) names the job by its practice's job, written once in the practice's body.
"""
import ast
import copy

from .values import Refused, is_docstring, with_seeded

REQUIRED = object()      # a Param() with no default
OMIT = object()          # a Param(default=None) left out: the keyword or entry it fills is left out


class TemplateSpec:
    def __init__(self, name, package, params, steps, where, in_tool=()):
        self.name, self.package, self.params, self.steps, self.where = name, package, params, steps, where
        self.in_tool = set(in_tool)     # the params a Tool's do.use must give (Param(..., tool=True))


def read_template(classdef, package, where):
    """class T(StepTemplate): a docstring, `<param> = Param(...)` lines, and steps = [...]"""
    params, steps, doc, in_tool = {}, None, None, set()
    for line in classdef.body:
        at = "%s line %d" % (where, getattr(line, "lineno", 0))
        if is_docstring(line):
            doc = line.value.value
            continue
        if not (isinstance(line, ast.Assign) and len(line.targets) == 1 and isinstance(line.targets[0], ast.Name)):
            raise Refused(at + ": a StepTemplate holds a docstring, <param> = Param(...) lines and steps = [...]")
        name, value = line.targets[0].id, line.value
        if name == "steps":
            if not (isinstance(value, ast.List) and value.elts):
                raise Refused(at + ": steps = [do.<step>(...), ...]")
            steps = value.elts
        elif isinstance(value, ast.Call) and getattr(value.func, "id", None) == "Param":
            if value.args or set(k.arg for k in value.keywords) - {"default", "tool"}:
                raise Refused(at + ": Param(), Param(default=<a value>) or Param(default=None, tool=True)")
            tool = next((k.value for k in value.keywords if k.arg == "tool"), None)
            if tool is not None:
                if not (isinstance(tool, ast.Constant) and tool.value is True):
                    raise Refused(at + ": Param(..., tool=True) is the only tool= form")
                in_tool.add(name)
            value.keywords = [k for k in value.keywords if k.arg != "tool"]
            if name in package.markers or name in package.imports:
                raise Refused("%s: parameter %s is already a name the package imports" % (at, name))
            default = next((k.value for k in value.keywords), None) if value.keywords else REQUIRED
            if isinstance(default, ast.Constant) and default.value is None:
                default = OMIT
            params[name] = default
        else:
            raise Refused(at + ": a StepTemplate holds a docstring, <param> = Param(...) lines and steps = [...]")
    if not doc:
        raise Refused(where + ": a StepTemplate needs a docstring: it says what its steps do")
    if steps is None:
        raise Refused(where + ": a StepTemplate needs steps")
    return TemplateSpec(classdef.name, package, params, steps, where, in_tool)


def is_use(step):
    return (isinstance(step, ast.Call) and isinstance(step.func, ast.Attribute) and step.func.attr == "use"
            and getattr(step.func.value, "id", None) == "do")


def uses_any(classdef):
    return any(is_use(s) for s in steps_of(classdef) or ())


def steps_of(classdef):
    for line in classdef.body:
        if isinstance(line, ast.Assign) and len(line.targets) == 1 and getattr(line.targets[0], "id", None) == "steps" \
                and isinstance(line.value, ast.List):
            return line.value.elts
    return None


def find_template(package, name, resolve, where):
    """the TemplateSpec a name in this package stands for: its own, else one it imports (through resolve)"""
    if name in package.templates:
        return package.templates[name]
    if name in package.imports:
        folder, original = package.imports[name]
        found = resolve(folder, original) if resolve else None
        if found is not None:
            return found
    raise Refused("%s: do.use(%s): not a StepTemplate this package declares or imports" % (where, name))


def expand_class(classdef, package, resolve, where, seeded=None):
    """a Tool's or Automation's steps with each do.use(...) replaced by the steps it stands for, in place"""
    for line in classdef.body:
        if isinstance(line, ast.Assign) and len(line.targets) == 1 and getattr(line.targets[0], "id", None) == "steps" \
                and isinstance(line.value, ast.List):
            line.value.elts = expand(line.value.elts, package, resolve, where, (), is_tool(classdef), seeded)


def is_tool(classdef):
    """a Tool's class (class X(Tool)): its do.use must give each Param(..., tool=True)"""
    return any(getattr(b, "id", None) == "Tool" for b in classdef.bases)


def expand(steps, package, resolve, where, stack, in_tool=False, seeded=None, into=None):
    """package: whose steps these are, so what a do.use in them names; into: the package being read, which is given what a template's
    names mean. The two differ inside a template of another package, and nothing is written to that one."""
    out = []
    for step in steps:
        if not is_use(step):
            out.append(step)
            continue
        if len(step.args) != 1 or not isinstance(step.args[0], ast.Name):
            raise Refused(where + ": do.use(<a StepTemplate>, <param>=<value>, ...)")
        template = find_template(package, step.args[0].id, resolve, where)
        out.extend(instance(template, step, into or package, resolve, where, stack, in_tool, seeded))
    return out


def instance(template, use, package, resolve, where, stack, in_tool=False, seeded=None):
    """one do.use(T, ...) as T's steps, its parameters filled in"""
    ident = (template.package.dir, template.name)
    if ident in stack:
        raise Refused("%s: StepTemplate %s uses itself (%s)" % (where, template.name, " -> ".join(n for _, n in stack + (ident,))))
    given = {}
    for k in use.keywords:
        if k.arg is None or k.arg not in template.params:
            raise Refused("%s: do.use(%s): no parameter %s (it takes %s)" % (where, template.name, k.arg or "**",
                                                                             ", ".join(template.params)))
        if isinstance(k.value, ast.Constant) and k.value.value is None:
            default = template.params[k.arg]
            if default is REQUIRED:
                raise Refused("%s: do.use(%s): %s is required, and None leaves nothing out: give it a value" % (where, template.name, k.arg))
            if default is not OMIT:
                raise Refused("%s: do.use(%s): %s given None, and None is not its default (%s): only a Param(default=None) is left "
                              "out by None; give it a value, or leave it out for its default" % (where, template.name, k.arg, ast.unparse(default)))
            given[k.arg] = OMIT
        else:
            given[k.arg] = k.value
    if in_tool:
        missing = sorted(n for n in template.in_tool if given.get(n, OMIT) is OMIT)
        if missing:
            raise Refused("%s: do.use(%s) in a Tool must give %s: a tool's job is named and linked here, or it is made unlinked"
                          % (where, template.name, ", ".join(missing)))
    tw = "%s, in %s" % (where, template.name)
    bound, defaults = {}, set()
    for name, default in template.params.items():
        if name in given:
            bound[name] = given[name]
        elif default is REQUIRED:
            raise Refused("%s: do.use(%s): %s is required" % (where, template.name, name))
        else:
            bound[name] = default if default is OMIT else with_seeded(copy.deepcopy(default), template.package, tw, seeded)
            defaults.add(name)
    steps = [Fill(bound, template, package, where, defaults).visit(with_seeded(copy.deepcopy(s), template.package, tw, seeded)) for s in template.steps]
    steps = [s for s in (drop_omitted(s, where) for s in steps) if s is not None]
    inner = expand(steps, template.package, resolve, "%s, in %s" % (where, template.name), stack + (ident,), in_tool, seeded, package)
    return [ast.fix_missing_locations(ast.copy_location(s, use)) for s in inner]


def origin(package, name):
    """the (package, class) a name means in a package"""
    return package.imports.get(name, (package.dir, name))


class Fill(ast.NodeTransformer):
    """parameters put back as their values; other names given to the using package as imports of what they mean in the template's"""

    def __init__(self, bound, template, package, where, defaults=()):
        self.bound, self.template, self.package, self.where, self.defaults = bound, template, package, where, defaults

    def visit_Name(self, node):
        if node.id in self.bound:
            value = self.bound[node.id]
            if value is OMIT:
                return OmitNode()
            # a default is written in the template's package, so its names are read as the template's; a given value is the user's
            return self.visit(copy.deepcopy(value)) if node.id in self.defaults else copy.deepcopy(value)
        tp = self.template.package
        if node.id in tp.markers or tp is self.package:
            return node
        means = origin(tp, node.id)
        here = self.package.imports.get(node.id)
        if here is None and node.id in self.package.markers:
            raise Refused("%s: %s's %s means a class of %s, and a pkg word here" % (self.where, self.template.name, node.id, means[0]))
        if here is None:
            self.package.imports[node.id] = means
        elif here != means:
            raise Refused("%s: %s's %s is %s.%s, and %s.%s here" % (self.where, self.template.name, node.id, means[0], means[1], here[0], here[1]))
        return node

    def visit_JoinedStr(self, node):
        node = self.generic_visit(node)
        parts = []
        for v in node.values:
            if isinstance(v, ast.Constant) and isinstance(v.value, str):
                parts.append(v.value)
            elif (isinstance(v, ast.FormattedValue) and v.conversion == -1 and v.format_spec is None
                  and isinstance(v.value, ast.Constant) and isinstance(v.value.value, str)):
                parts.append(v.value.value)
            else:
                raise Refused("%s: %s: an f-string joins text, each part a parameter given a literal text" % (self.where, self.template.name))
        return ast.Constant("".join(parts))


class OmitNode(ast.expr):
    _fields = ()


def drop_omitted(step, where):
    """keywords and dict entries a Param(default=None) left out fills are left out, and a step whose positional argument it is
    (instance refuses None for any other parameter, so only a parameter whose default is None ever drops a step); a **<param>
    entry spreads the dict it was given; anywhere else a left-out parameter is refused"""
    if isinstance(step, ast.Call) and any(isinstance(a, OmitNode) for a in step.args):
        return None
    for node in ast.walk(step):
        if isinstance(node, ast.Call):
            node.keywords = [k for k in node.keywords if not isinstance(k.value, OmitNode)]
        if isinstance(node, ast.Dict):
            kept = []
            for k, v in zip(node.keys, node.values):
                if isinstance(v, OmitNode):
                    continue
                if k is None and isinstance(v, ast.Dict):
                    kept.extend(zip(v.keys, v.values))
                else:
                    kept.append((k, v))
            node.keys, node.values = [k for k, _ in kept], [v for _, v in kept]
    if any(isinstance(n, OmitNode) for n in ast.walk(step)):
        raise Refused(where + ": a parameter left out (default None) fills only a keyword or a dict entry")
    return step


def needs_resolver(classdef, package):
    """True when a do.use names a template of another package, here or inside one of this package's templates it uses, and the
    load has no way to read it"""
    if package.resolve_template is not None:
        return False

    def foreign(steps, seen):
        for s in steps:
            for node in ast.walk(s):
                if not (is_use(node) and node.args and isinstance(node.args[0], ast.Name)):
                    continue
                name = node.args[0].id
                if name not in package.templates:
                    return True
                if name not in seen and foreign(package.templates[name].steps, seen | {name}):
                    return True
        return False
    return foreign(steps_of(classdef) or (), frozenset())


def check_template(template, package):
    """a template of this package that uses itself, directly or through another of its templates, is refused where it is declared"""
    def walk(t, stack):
        for step in t.steps:
            for node in ast.walk(step):
                if is_use(node) and node.args and isinstance(node.args[0], ast.Name) and node.args[0].id in package.templates:
                    used = package.templates[node.args[0].id]
                    if used.name in stack:
                        raise Refused("%s: StepTemplate %s uses itself (%s)" % (template.where, template.name,
                                                                                 " -> ".join(stack + (used.name,))))
                    walk(used, stack + (used.name,))
    walk(template, (template.name,))
