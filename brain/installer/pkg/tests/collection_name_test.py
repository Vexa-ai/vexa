"""python3 installer/pkg/tests/collection_name_test.py · a Collection may carry its name: `name = "<text>"` on it, else the class name.
A second install with the same name writes nothing; a name changed in the package is an edit of that one field on the same record;
a name that is not text is refused, by name."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import FULL as PACKAGES, SAMPLES

from pkg.compiler import compile_package
from pkg.disk import from_disk
from pkg.load import Refused
from in_memory import brain_with, changed, look, put

SOURCES = from_disk(PACKAGES, SAMPLES)
failures = 0


def check(name, ok, why=""):
    global failures
    failures += not ok
    print(("ok  " if ok else "FAIL"), name, "" if ok else why)


def feed(inbox):
    """Feed with its Inbox declared as `inbox`"""
    def sources(folder):
        files = SOURCES(folder)
        if folder != "feed":
            return files
        text = files["package.py"].decode() if isinstance(files["package.py"], bytes) else files["package.py"]
        old = "class Inbox(Collection): pass"
        assert old in text
        return dict(files, **{"package.py": text.replace(old, inbox, 1).encode()})
    return sources


DEFAULT = feed('class Inbox(Collection):\n    key = "fixture:inbox"\n')
NAMED = feed('class Inbox(Collection):\n    key = "fixture:inbox"\n    name = "Arrived items"\n')
RENAMED = feed('class Inbox(Collection):\n    key = "fixture:inbox"\n    name = "Items in"\n')

KEY = "fixture:inbox"

brain = brain_with("base", "shell")
put(brain, DEFAULT, "feed")
check("1 no name: the Collection is called by its class name", brain.read(KEY).get("name") == "Inbox", brain.read(KEY))

brain = brain_with("base", "shell")
put(brain, NAMED, "feed")
before = brain.read(KEY)
check("2 name = \"...\": the Collection keeps that name", before.get("name") == "Arrived items", before)
check("3 a second install with the same name changes nothing", not changed(look(brain, NAMED, "feed")[1]))
answer = put(brain, RENAMED, "feed")
check("4 a changed name is a change of that field only, on the same record",
      changed(answer).get(KEY) == "changed" and brain.read(KEY) == dict(before, name="Items in"), (changed(answer), brain.read(KEY)))

for label, inbox in (("a number", 'class Inbox(Collection):\n    name = 3\n'),
                     ("empty", 'class Inbox(Collection):\n    name = ""\n')):
    try:
        compile_package(feed(inbox), "feed")
        why = None
    except Refused as error:
        why = str(error)
    check("5 refused when the name is %s: %s" % (label, why), bool(why) and "name" in why, why)

print("all passed" if not failures else "%d failed" % failures)
sys.exit(failures > 0)
