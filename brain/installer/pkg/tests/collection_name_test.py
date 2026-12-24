"""python3 installer/pkg/tests/collection_name_test.py · a Collection may carry its name: `name = "<text>"` on it, else the class name.
A second install with the same name writes nothing; a name changed in the package is an edit of that one field on the same record;
a name that is not text is refused, by name, and nothing is planned."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import PACKAGES, SAMPLES

from pkg.disk import from_disk
from pkg.install import plan
from pkg.load import Refused
from fake import FakeBrain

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


def body(brain, key):
    return json.loads(brain.records[brain.sid(key)]["body"])


def installed(sources):
    brain = FakeBrain()
    for name in ("base", "shell"):
        brain.apply(plan(name, SOURCES(name), brain, deps=SOURCES)["ops"])
    brain.apply(plan("feed", sources("feed"), brain, deps=sources)["ops"])
    return brain


DEFAULT = feed('class Inbox(Collection):\n    key = "fixture:inbox"\n')
NAMED = feed('class Inbox(Collection):\n    key = "fixture:inbox"\n    name = "Arrived items"\n')
RENAMED = feed('class Inbox(Collection):\n    key = "fixture:inbox"\n    name = "Items in"\n')

brain = installed(DEFAULT)
check("1 no name: the Collection is called by its class name", body(brain, "fixture:inbox").get("name") == "Inbox",
      body(brain, "fixture:inbox"))

brain = installed(NAMED)
before = body(brain, "fixture:inbox")
check("2 name = \"...\": the Collection keeps that name", before.get("name") == "Arrived items", before)

again = plan("feed", NAMED("feed"), brain, deps=NAMED)
check("3 a second install with the same name writes nothing",
      again["ops"] == [] and not again["report"]["created"] and not again["report"]["changed"],
      (again["ops"][:3], again["report"]["created"], again["report"]["changed"]))

changed = plan("feed", RENAMED("feed"), brain, deps=RENAMED)
brain.apply(changed["ops"])
after = body(brain, "fixture:inbox")
check("4 a changed name is an edit of that field only, on the same record",
      "fixture:inbox" in changed["report"]["changed"] and "fixture:inbox" not in changed["report"]["created"]
      and after == dict(before, name="Items in"), (changed["report"], before, after))

for label, inbox in (("a number", 'class Inbox(Collection):\n    name = 3\n'),
                     ("empty", 'class Inbox(Collection):\n    name = ""\n')):
    bad = feed(inbox)
    try:
        plan("feed", bad("feed"), FakeBrain(), deps=bad)
        why = None
    except Refused as error:
        why = str(error)
    check("5 refused when the name is %s: %s" % (label, why), bool(why) and "name" in why, why)

print("all passed" if not failures else "%d failed" % failures)
sys.exit(failures > 0)
