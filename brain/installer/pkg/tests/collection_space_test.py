"""python3 installer/pkg/tests/collection_space_test.py · a Collection keyed in a Group's key space: `space = <a Group>` on it.
Its record says so (`space`), its id is that of the key in the Group's names, and every automation
scope, Connection filing and Setup hold that names it resolves to that id, so no package writes the id. A second install changes
nothing; a space that names no Group declared here or imported is refused, by name."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import FULL as PACKAGES, SAMPLES

from pkg.compiler import compile_package
from pkg.disk import from_disk
from pkg.load import Refused
from pkg.release.ids import key_id, space_key_id, with_ids
from in_memory import brain_with, changed, look, put, records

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

brain = brain_with("base", "shell")
put(brain, SPACED, "feed")
GROUP = brain.sid("fixture:group")
INBOX = space_key_id(GROUP, "fixture:inbox")
check("1 the Collection is made in the Group's key space: its record names the Group's key", records(SPACED, "feed")["fixture:inbox"].get("space") == "fixture:group")
check("1b ...at the id of that key in the Group's names, never at the caller's own key",
      INBOX in brain.records and brain.sid("fixture:inbox") not in brain.records)
check("2 an automation's scope = Inbox resolves to that id",
      all(brain.read(key)["scope"] == INBOX for key in ("automation:feed/item-arrives", "automation:feed/reconcile")))
check("3 the Connection that sets one off is filed there", (brain.sid("connection:example-feed"), INBOX, "in") in brain.links)
check("4 the package's automation identity may change it", (brain.id_of("@identity:automations:feed"), INBOX, "change") in brain.links)
held = brain.read("setup:feed/1.0.0")["holds"]
check("5 the Setup holds its Group, and not it by its id: it is held through the Group (a lander who may change the Group "
      "but not a Collection someone else made there is never refused the landing)", GROUP in held and INBOX not in held, held)
check("6 a second install changes nothing", not changed(look(brain, SPACED, "feed")[1]))
CALLER = "00000000-0000-4000-8000-0000000000aa"
check("7 the reference resolves as the core keys a space: the group's id first, then the key in its names",
      with_ids("@space{g:k|c:k}", lambda key: key_id(CALLER, key)) == space_key_id(key_id(CALLER, "g:k"), "c:k"))

for label, inbox in (("no such class", "class Inbox(Collection):\n    space = Nobody\n"),
                     ("a Collection, not a Group", "class Other(Collection): pass\n\n\nclass Inbox(Collection):\n    space = Other\n"),
                     ("a literal", 'class Inbox(Collection):\n    space = "fixture:group"\n')):
    try:
        compile_package(feed(inbox), "feed")
        why = None
    except Refused as error:
        why = str(error)
    check("8 refused, by name, when space is %s: %s" % (label, why), bool(why) and "space" in why and "Group" in why, why)

print("all passed" if not failures else "%d failed" % failures)
sys.exit(failures > 0)
