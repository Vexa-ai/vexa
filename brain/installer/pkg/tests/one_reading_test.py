"""One reading of a package serves every compile of it: the same bytes are read once, a compile changes nothing of what was read, and
other bytes, here or in a package it takes from, are read again."""
import ast
import types

from where import PACKAGES
from pkg.read import from_disk
from pkg.release import compile_package
from pkg.release import packages as at


def said(thing, seen=()):
    """everything a reading holds, as text"""
    if isinstance(thing, ast.AST):
        return ast.dump(thing, include_attributes=True)
    if isinstance(thing, dict):
        return "{%s}" % ", ".join("%s: %s" % (said(k, seen), said(v, seen)) for k, v in thing.items())
    if isinstance(thing, (list, tuple)):
        return "[%s]" % ", ".join(said(x, seen) for x in thing)
    if isinstance(thing, (set, frozenset)):
        return "{%s}" % ", ".join(sorted(said(x, seen) for x in thing))
    if isinstance(thing, (type, types.FunctionType)):
        return thing.__qualname__
    if hasattr(thing, "__dict__"):
        return "again" if id(thing) in seen else thing.__class__.__name__ + said(vars(thing), (*seen, id(thing)))
    return repr(thing)


def readings():
    return {name: [(package, said(package)) for _, _, package in kept] for name, kept in at.KEPT.items()}


sources = from_disk(PACKAGES)
names = sorted(sources.names())
at.KEPT.clear()
first = {name: compile_package(sources, name) for name in names}
before = readings()
assert set(before) == set(names) and all(len(kept) == 1 for kept in before.values()), {n: len(k) for n, k in before.items()}
again = {name: compile_package(sources, name) for name in reversed(names)}
assert again == first, "a second compile from the kept readings makes another release"
after = readings()
for name in names:
    assert after[name][0][0] is before[name][0][0], "%s was read again" % name
    assert after[name] == before[name], "a compile changed what was read of %s" % name

at.KEPT.clear()                                          # and the same release with nothing kept
assert {name: compile_package(sources, name) for name in reversed(names)} == first

# other bytes are another reading, also in a package this one takes a template or a seeded text from


class Package:
    def __init__(self, templates):
        self.templates, self.seeded_bodies = templates, {}


def reader(folder, files, templates, seeded):
    if folder == "user":
        templates("lender", "Note")
    return Package({"Note": files["package.py"]})


real, at.read_package = at.read_package, reader
try:
    held = {"lender": {"package.py": b"one"}, "user": {"package.py": b"u"}}
    one = at.Packages(held.get)
    user = one.get("user")
    assert at.Packages(held.get).get("user") is user
    held["lender"] = {"package.py": b"two"}
    other = at.Packages(held.get).get("user")
    assert other is not user, "the package it takes a template from changed, and the old reading was used"
    held["lender"] = {"package.py": b"one"}
    assert at.Packages(held.get).get("user") is user
finally:
    at.read_package = real
    at.KEPT.clear()
# a template read in one compile, whose text comes from a third package, is filled in by the compile that uses it


def text(name, body, **uses):
    return {"package.py": ("%s\n\npackage = Package(\"%s\", \"1.0.0\", uses=%r)\n" % (body, name, {k.capitalize(): v for k, v in uses.items()})).encode()}


def words_saying(job):
    return text("Words", 'from pkg import Package, Seeded\n\nclass Practice(Seeded):\n    kind = Note\n    inside = Box\n    body = {"job": "%s"}' % job)


held = {"words": words_saying("one"),
        "kit": text("Kit", "from pkg import Package, StepTemplate, do\nfrom words import Practice\n\n"
                           "class Ask(StepTemplate):\n    \"\"\"keeps the words\"\"\"\n    steps = [do.create(body={\"kind\": \"Note\", \"name\": Practice.job})]", words="^1.0"),
        "app": text("App", "from pkg import Package, Tool, do\nfrom kit import Ask\n\nclass Add(Tool):\n    \"\"\"Add a note\"\"\"\n    steps = [do.use(Ask)]", kit="^1.0")}


def steps_said():
    return repr(at.Packages(held.get).get("app").tools["Add"].steps)


kit = at.Packages(held.get).get("kit")
assert kit.resolve_seeded is None and kit.resolve_template is None, "a kept package holds on to the compile that read it"
held["words"] = words_saying("two")
assert "two" in steps_said()
held["words"] = words_saying("three")
assert "three" in steps_said() and at.Packages(held.get).get("kit") is kit
at.KEPT.clear()

# a template inside another package's template: what its names mean goes to the package being read, and the kept one stays as it was


def box(name, leaf):
    return text(name, "from pkg import Collection, Package, StepTemplate, do\n\nclass Box(Collection):\n    name = \"Box\"\n\n"
                      "class %s(StepTemplate):\n    \"\"\"a note in the box\"\"\"\n    steps = [do.create(body={\"kind\": \"Note\"}, in_=Box)]" % leaf)


def asks(name, lender, ask):
    return text(name, "from pkg import Automation, Package, change_on, do\nfrom kit import %s\nfrom %s import Box\n\nclass Keep(Automation):\n"
                      "    \"\"\"a note for each change\"\"\"\n    scope = Box\n    trigger = change_on(kind=\"Note\", field=\"name\")\n    interval = 60\n"
                      "    steps = [do.use(%s)]" % (ask, lender, ask), kit="^1.0", **{lender: "^1.0"})


held = {"a": box("A", "LeafA"), "b": box("B", "LeafB"), "app1": asks("App1", "a", "AskA"), "app2": asks("App2", "b", "AskB"),
        "kit": text("Kit", "from pkg import Package, StepTemplate, do\nfrom a import LeafA\nfrom b import LeafB\n\n" + "\n\n".join(
            "class Ask%s(StepTemplate):\n    \"\"\"asks\"\"\"\n    steps = [do.use(Leaf%s)]" % (x, x) for x in "AB"), a="^1.0", b="^1.0")}
kit = at.Packages(held.get).get("kit")
untouched = said(kit)
for app, lender in (("app1", "a"), ("app2", "b")):
    assert at.Packages(held.get).get(app).imports["Box"] == (lender, "Box")
    assert at.Packages(held.get).get("kit") is kit and said(kit) == untouched, "%s wrote into the kept package" % app
at.KEPT.clear()
print("one reading ok: %d packages" % len(names))
