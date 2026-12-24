"""python3 installer/pkg/tests/collection_space_test.py · a Collection keyed in a Group's key space: `space = <a Group>` on it.
The install makes it there (the core's node op with space, id core_space_key_id(<the Group's id>, <key>)), and every automation
scope, Connection filing and Setup hold that names it resolves to that id, so no package writes the id. A second install writes
nothing; a space that names no Group declared here or imported is refused, by name, and nothing is planned."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import PACKAGES, SAMPLES

from pkg.disk import from_disk
from pkg.install import plan, resolve
from pkg.load import Refused
from pkg.wire import key_id, space_key_id
from fake import FakeBrain

SOURCES = from_disk(PACKAGES, SAMPLES)
failures = 0


def check(name, ok, why=""):
    global failures
    failures += not ok
    print(("ok  " if ok else "FAIL"), name, "" if ok else why)


def feed(inbox):
    """Feed with a Group of its own, and its Inbox declared as `inbox`"""
    def sources(folder):
        files = SOURCES(folder)
        if folder != "feed":
            return files
        text = files["package.py"].decode() if isinstance(files["package.py"], bytes) else files["package.py"]
        old = "class Inbox(Collection): pass"
        assert old in text
        text = text.replace(old, 'class Keepers(Group):\n    key = "fixture:group"\n\n\n' + inbox, 1)
        text = text.replace("from pkg import (", "from pkg import (Group, ", 1)
        return dict(files, **{"package.py": text.encode()})
    return sources


SPACED = feed('class Inbox(Collection):\n    key = "fixture:inbox"\n    space = Keepers\n')

brain = FakeBrain()
for name in ("base", "shell"):
    brain.apply(plan(name, SOURCES(name), brain, deps=SOURCES)["ops"])
first = plan("feed", SPACED("feed"), brain, deps=SPACED)
brain.apply(first["ops"])
GROUP = brain.sid("fixture:group")
INBOX = space_key_id(GROUP, "fixture:inbox")
made = [op for op in first["ops"] if op["op"] == "node" and op["key"] == "fixture:inbox"]
check("1 the Collection is made in the Group's key space, by the core's node op with space",
      made == [dict(made[0], space=GROUP)] if made else False, made)
check("1b ...at core_space_key_id(<the Group's id>, key), never at the caller's own key",
      INBOX in brain.records and brain.sid("fixture:inbox") not in brain.records)
autos = {k: json.loads(brain.records[brain.sid(k)]["body"]) for k in ("automation:feed/item-arrives", "automation:feed/reconcile")}
check("2 an automation's scope = Inbox resolves to that id", all(a["scope"] == INBOX for a in autos.values()),
      [a["scope"] for a in autos.values()])
conn = brain.sid("connection:example-feed")
check("3 the Connection that sets one off is filed there", (conn, INBOX, "in") in brain.links)
ident = [i for i, r in brain.records.items() if json.loads(r["body"]).get("kind") == "Identity"]
check("4 the package's automation identity may change it", any((i, INBOX, "change") in brain.links for i in ident))
setup = [json.loads(r["body"]) for r in brain.records.values() if json.loads(r["body"]).get("kind") == "Setup"
         and json.loads(r["body"]).get("name") == "Feed"]
check("5 the Setup holds its Group, and not it by its id: it is held through the Group (a lander who may change the Group "
      "but not a Collection someone else made there is never refused the landing)",
      bool(setup) and GROUP in setup[0].get("holds", []) and INBOX not in setup[0].get("holds", []), setup and setup[0].get("holds"))

again = plan("feed", SPACED("feed"), brain, deps=SPACED)
check("6 a second install writes nothing", again["ops"] == [] and not again["report"]["created"] and not again["report"]["changed"],
      (again["ops"][:3], again["report"]["created"], again["report"]["changed"]))

check("7 the reference resolves as the core keys a space: key_id(caller, group key), then core_space_key_id",
      resolve("@space{g:k|c:k}", type("B", (), {"sid": lambda self, k: key_id("00000000-0000-4000-8000-0000000000aa", k)})())
      == space_key_id(key_id("00000000-0000-4000-8000-0000000000aa", "g:k"), "c:k"))

for label, inbox in (("no such class", "class Inbox(Collection):\n    space = Nobody\n"),
                     ("a Collection, not a Group", "class Other(Collection): pass\n\n\nclass Inbox(Collection):\n    space = Other\n"),
                     ("a literal", 'class Inbox(Collection):\n    space = "fixture:group"\n')):
    bad = feed(inbox)
    try:
        plan("feed", bad("feed"), brain, deps=bad)          # refused at plan: nothing to write
        why = None
    except Refused as error:
        why = str(error)
    check("8 refused, by name, when space is %s: %s" % (label, why), bool(why) and "space" in why and "Group" in why, why)

print("all passed" if not failures else "%d failed" % failures)
sys.exit(failures > 0)
