"""Read a package's package.py as a syntax tree, never importing or running it.

A package.py holds, at the top level, only:
    - a docstring;
    - imports: `from pkg import <word>, ...` for the package language, and `from <package> import <class>` for another
      package's classes;
    - classes, each with one base: one of the language's words (READERS below), or a class of this or a used package;
    - `NAME = ["<value>", ...]`: a list of literals, named once in UPPER_CASE, that the package's automations name in a condition
      (`record.domain not in NAME`, `isin(record.x, NAME)`) instead of typing the same values in each;
    - `package = Package("<Name>", "<version>", uses={...}, files=[...], audience="everyone")`. audience says who gets the
      package: "everyone", every group in the brain. Left out, nobody's sidebar lists its entries.

What a class is depends only on its base. READERS maps each word to the function that reads a class on it. A class on any other
base is a Type: a record kind, built on Node or on another Type. Anything else is refused, and so is a word used but not imported.
"""
import ast
import re

from .line import (
    check_imports, expand_keys, is_key_line, is_list_line, is_package_line, read_import, read_keys, read_list,
    read_package_line, words_used,
)
from .modules import expand_modules, expand_relations
from .templates import check_template, expand_class, needs_resolver, read_template, steps_of, uses_any
from .values import Refused, Unresolved, assigned_name, is_docstring, once, seeded_bodies, steps_with_seeded


class ClassSpec:
    """A Type, Shape or NodeFact as written: its fields in order, and its Meta."""
    def __init__(self, name, base, package):
        self.name, self.base, self.pkg = name, base, package
        self.members = []      # (attr, "field" | "access" | "drop", payload), in written order
        self.meta = {}
        self.doc = None


class PackageSpec:
    def __init__(self, name, files):
        self.dir, self.files = name, files
        self.line = None       # the Package(...) arguments
        self.source = b""
        self.imports = {}      # local name -> (package dir, class name)
        self.markers = set()   # the words imported from pkg
        self.classes = {}      # Types, in written order
        self.shapes = {}
        self.node_facts = {}
        self.vocab = {}        # Base's vocabulary: name -> (word, {key: literal})
        self.tools = {}
        self.views = {}
        self.components = {}
        self.flows = {}
        self.connections = {}
        self.automations = {}
        self.mappings = {}
        self.entries = {}      # sidebar entries, in written order
        self.contributions = {}  # Columns and PagePart: what it adds to another package's list or page (words/extension.py)
        self.words = None      # the words it puts on screen itself (the Shell's)
        self.colors = None     # its colour tokens (the Shell's only)
        self.declarations = {}  # what it declares to the core: class name -> {"key": str, "value": literal}
        self.groups = {}        # its own Groups: class name -> {"key": str, "name": str}
        self.text_files = []    # (path, where): every text_file a Seeded body reads, each a file the release carries
        self.seeded = {}        # the records it seeds into its own Collections: class name -> {"kind", "inside", "body"}
        self.lists = {}         # its named lists of literals: NAME -> [value, ...], read by its automations' conditions
        self.templates = {}     # its StepTemplates: class name -> templates.TemplateSpec (read/templates.py)
        self.seeded_bodies = {} # its Seeded classes' bodies as written: class name -> {field: node}, for <Seeded>.<field> (read/values.py)
        self.resolve_seeded = None
        self.unexpanded = []    # Tools and Automations using another package's StepTemplate or Seeded, left unread by a load with no resolver


def load(name, files, readers, templates=None, seeded=None):
    """name: the package's folder name; files: {path inside the package: bytes}, package.py among them. readers: what reads a class
    on each word (words.READERS), its "Node" any other class. templates(package, class)
    gives another package's StepTemplate, and seeded(package, class) another package's Seeded body (the compile's Packages passes
    both); without them, a Tool or Automation that uses one is left unread (package.unexpanded): enough for what needs only the
    Package(...) line."""
    source = files.get("package.py")
    if source is None:
        raise Refused("%s: no package.py" % name)
    if isinstance(source, str):
        source = source.encode()
    try:
        tree = ast.parse(source, name + "/package.py")
    except SyntaxError as e:
        raise Refused("%s/package.py: %s (line %s)" % (name, e.msg, e.lineno))

    package = PackageSpec(name, files)
    package.readers = readers
    package.source = source
    package.modules = set()
    expand_modules(tree, package)
    package.resolve_template = templates
    package.resolve_seeded = seeded
    seen = set()
    keys = read_keys(tree, name)                     # NAME = Key(...): each NAME(value) is read as the key dict it stands for
    graph = any(isinstance(n, ast.ImportFrom) and n.module == "pkg" and
                any(a.name in ("Relation", "Reverse") for a in n.names) for n in tree.body)
    written = words_used(tree) if keys or graph else None   # what the file itself says, before the lines below write it out
    package.relations = {}
    if graph:
        expand_relations(tree, package)
    expand_keys(tree, keys, name)
    package.seeded_bodies = seeded_bodies(tree)      # before any class: a step may read one declared below it
    read_templates(tree, package, name)              # after the Keys: a template's steps may name one
    for statement in tree.body:
        where = "%s line %d" % (name, getattr(statement, "lineno", 0))
        if is_docstring(statement):
            continue
        if isinstance(statement, ast.ImportFrom) and statement.level == 1:
            read_module(statement, package, files, seen, where)
        elif isinstance(statement, ast.ImportFrom):
            read_import(statement, package, where)
        elif is_package_line(statement):
            if package.line is not None:
                raise Refused(where + ": package declared twice: keep one")
            package.line = read_package_line(statement.value, where)
        elif is_key_line(statement):
            continue
        elif is_list_line(statement):
            list_name = assigned_name(statement)
            if list_name in package.lists:
                raise Refused("%s: %s declared twice" % (where, list_name))
            package.lists[list_name] = read_list(statement.value, where)
        elif isinstance(statement, ast.ClassDef):
            if statement.name in seen:
                raise Refused("%s: %s declared twice" % (where, statement.name))
            seen.add(statement.name)
            read_class(statement, package, where)
        else:
            raise Refused(where + ": a package.py holds imports, classes, NAME = [...] lists, NAME = Key(...) and `package = Package(...)` only")

    if package.line is None:
        raise Refused(name + ": no `package = Package(...)`")
    clash = set(keys) & (seen | set(package.lists))
    if clash:
        raise Refused("%s: %s names both a Key and a class or list" % (package.dir, ", ".join(sorted(clash))))
    for owner, attr in package.relations:
        if owner not in package.classes:
            raise Refused(f"{name}.{owner}.{attr}: only a record type declares relations")
    check_imports(written or words_used(tree), package)
    package.resolve_template = package.resolve_seeded = None    # read: another compile may take this package, with others of its own
    return package


MODULE_CLASSES = ("Connection",)   # what a package's own module may hold: one place per outside service, its Connection


def read_module(statement, package, files, seen, where):
    """`from .<module> import X, Y`: a module of the package's own (<module>.py beside package.py) that holds only its docstring,
    `from pkg import ...` and Connection classes; each name imported is read as if declared in package.py."""
    module = statement.module or ""
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,40}", module):
        raise Refused(where + ": from .<module> import ...: a module name in lower case")
    source = files.get(module + ".py")
    if source is None:
        raise Refused("%s: no %s.py beside package.py" % (where, module))
    if isinstance(source, str):
        source = source.encode()
    try:
        tree = ast.parse(source, package.dir + "/" + module + ".py")
    except SyntaxError as e:
        raise Refused("%s/%s.py: %s (line %s)" % (package.dir, module, e.msg, e.lineno))
    package.__dict__.setdefault("modules", set()).add(module + ".py")   # sent with package.py, read as its own
    wanted, classes = {a.name for a in statement.names}, {}
    for st in tree.body:
        at_ = "%s/%s.py line %d" % (package.dir, module, getattr(st, "lineno", 0))
        if is_docstring(st):
            continue
        if isinstance(st, ast.ImportFrom) and st.module == "pkg" and st.level == 0:
            read_import(st, package, at_)
        elif isinstance(st, ast.ClassDef) and len(st.bases) == 1 and getattr(st.bases[0], "id", None) in MODULE_CLASSES:
            classes[st.name] = st
        else:
            raise Refused(at_ + ": a package's module holds its docstring, `from pkg import ...` and %s classes only"
                          % ", ".join(MODULE_CLASSES))
    for name in sorted(wanted):
        if name not in classes:
            raise Refused("%s: %s.py has no %s" % (where, module, name))
        if name in seen:
            raise Refused("%s: %s declared twice" % (where, name))
        seen.add(name)
        read_class(classes[name], package, "%s/%s.py line %d" % (package.dir, module, classes[name].lineno))


def read_templates(tree, package, name):
    """every StepTemplate of the package, read first so a Tool may use one declared below it (read/templates.py)"""
    for statement in tree.body:
        if isinstance(statement, ast.ImportFrom) and statement.level == 0:
            read_import(statement, package, "%s line %d" % (name, statement.lineno))
    for statement in tree.body:
        if isinstance(statement, ast.ClassDef) and len(statement.bases) == 1 and getattr(statement.bases[0], "id", None) == "StepTemplate":
            package.templates[statement.name] = read_template(statement, package, "%s line %d" % (name, statement.lineno))
    for template in package.templates.values():
        check_template(template, package)


def read_class(classdef, package, where):
    if len(classdef.bases) != 1 or not isinstance(classdef.bases[0], ast.Name) or classdef.keywords or classdef.decorator_list:
        raise Refused(where + ": a class has exactly one base, named plainly")
    once(classdef, where)
    base = classdef.bases[0].id
    if base == "StepTemplate":
        return                                          # read by read_templates
    if base in ("Tool", "Automation"):
        try:
            steps_with_seeded(steps_of(classdef) or [], package, where)    # <Seeded>.<field>: its text (read/values.py)
            if uses_any(classdef):
                if needs_resolver(classdef, package):
                    raise Unresolved(classdef.name)
                expand_class(classdef, package, package.resolve_template, where, package.resolve_seeded)
        except Unresolved:
            package.unexpanded.append(classdef.name)
            return
    (package.readers.get(base) or package.readers["Node"])(classdef, base, package, where)
