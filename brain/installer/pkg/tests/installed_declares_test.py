"""python3 installer/pkg/tests/installed_declares_test.py · the Installed record carries its release's declarations.

installed:<Package>.declares is {key: value} of the GlobalDeclarations the compiled release carries (declarations/*.json), so any
reader takes a package's config from the one record the operator wrote, with no new key. A release that declares nothing carries
no `declares` field. A new version rewrites it. Sample is the neutral package, given a Declaration here.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import FULL as PACKAGES, SAMPLES

from pkg.compiler import compile_package
from pkg.disk import from_disk
from in_memory import brain_with, changed, look, put, records

SOURCES = from_disk(PACKAGES, SAMPLES)
failures = 0


def check(name, ok, why=""):
    global failures
    failures += not ok
    print(("ok  " if ok else "FAIL"), name, "" if ok else why)


def sample(version, value):
    """Sample's sources at version, declaring sample.colours = value"""
    def sources(folder):
        files = SOURCES(folder)
        if folder != "sample":
            return files
        source = files["package.py"].decode().replace("from pkg import ", "from pkg import Declaration, ", 1)
        source = source.replace("\npackage = Package(", "\nclass Colours(Declaration):\n    key = \"sample.colours\"\n    value = %r\n\n\n"
                                "package = Package(" % (value,), 1)
        line = source[source.index("\npackage = Package("):]
        old = line.split('"')[3]
        return dict(files, **{"package.py": source.replace(line, line.replace('"%s"' % old, '"%s"' % version, 1)).encode()})
    return sources


def compiled_declares(sources):
    parts = compile_package(sources, "sample")
    return {json.loads(c)["key"]: json.loads(c)["value"] for p, c in parts.items()
            if p.startswith("declarations/") and not p.endswith(".seed.json")}


def installed(sources, name="sample"):
    return records(sources, name)["installed:" + name]["body"]


check("a package that declares nothing: its Installed record has no declares field", "declares" not in installed(SOURCES, "base"))
check("Sample as it is declares nothing: no declares field", "declares" not in installed(SOURCES))

one = {"items": [{"key": "red", "label": "Red"}, {"key": "blue", "label": "Blue", "aliases": ["navy"]}]}
v1 = sample("9.0.0", one)
check("the Installed record carries the release's declarations, equal to its compiled declarations/*.json parts",
      installed(v1).get("declares") == compiled_declares(v1) == {"sample.colours": one}, installed(v1).get("declares"))
check("and says the release", installed(v1)["release"] == "Sample@9.0.0", installed(v1))

brain = brain_with("base", "shell")
put(brain, v1, "sample")
check("a second install of the same release changes nothing", not changed(look(brain, v1, "sample")[1]))
two = {"items": [{"key": "green", "label": "Green"}]}
v2 = sample("9.1.0", two)
answer = put(brain, v2, "sample")
check("a new version rewrites declares from the new release", brain.read("installed:sample")["declares"] == {"sample.colours": two}
      and changed(answer)["installed:sample"] == "changed", brain.read("installed:sample"))

sys.exit(1 if failures else 0)
