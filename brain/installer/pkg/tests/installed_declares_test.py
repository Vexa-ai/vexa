"""python3 installer/pkg/tests/installed_declares_test.py · the Installed record carries its release's declarations.

installed:<Package>.declares is {key: value} of the GlobalDeclarations the compiled release carries (declarations/*.json), so any
reader takes a package's config from the one record the operator wrote, with no new key. A release that declares nothing carries
no `declares` field. A new version rewrites it. Sample is the neutral package, given a Declaration here.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import PACKAGES, SAMPLES

from pkg.compiler import compile_package
from pkg.disk import from_disk
from pkg.fits import fits
from pkg.install import plan
from fake import FakeBrain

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


def install(brain, name, sources):
    result = plan(name, sources(name), brain, deps=sources)
    brain.apply(result["ops"])
    return result


def body_of(brain, key):
    return json.loads(brain.read(key)["body"])


def compiled_declares(sources):
    parts = compile_package(sources, "sample")
    return {json.loads(c)["key"]: json.loads(c)["value"] for p, c in parts.items()
            if p.startswith("declarations/") and not p.endswith(".seed.json")}


brain = FakeBrain()
for name in ("base", "shell"):
    install(brain, name, SOURCES)

check("a package that declares nothing: its Installed record has no declares field",
      "declares" not in body_of(brain, "installed:base"))
install(brain, "sample", SOURCES)
check("Sample as it is declares nothing: no declares field", "declares" not in body_of(brain, "installed:sample"))

one = {"items": [{"key": "red", "label": "Red"}, {"key": "blue", "label": "Blue", "aliases": ["navy"]}]}
v1 = sample("9.0.0", one)
install(brain, "sample", v1)
installed = body_of(brain, "installed:sample")
check("the install body carries the release's declarations, equal to its compiled declarations/*.json parts",
      installed.get("declares") == compiled_declares(v1) == {"sample.colours": one}, installed.get("declares"))
check("the record stays at its key installed:<package>, at the new release", installed["release"] == "Sample@9.0.0", installed)
check("the Installed record with declares fits Base's strict Installed Type",
      fits(installed, body_of(brain, "type:Installed")) == [], fits(installed, body_of(brain, "type:Installed")))
check("a second install of the same release writes nothing", not plan("sample", v1("sample"), brain, deps=v1)["ops"])

two = {"items": [{"key": "green", "label": "Green"}]}
v2 = sample("9.1.0", two)
bumped = install(brain, "sample", v2)
check("a version bump rewrites declares from the new release", body_of(brain, "installed:sample").get("declares") ==
      compiled_declares(v2) == {"sample.colours": two} and "installed:sample" in bumped["report"]["changed"],
      body_of(brain, "installed:sample").get("declares"))

sys.exit(1 if failures else 0)
