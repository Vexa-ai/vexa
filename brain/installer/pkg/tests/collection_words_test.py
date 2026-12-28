"""python3 installer/pkg/tests/collection_words_test.py · a Collection's name and key space, as Feed's Inbox, put in force on the stand-in brain.

`name = "<text>"` names it, else its class name does; a changed name is an edit of that field on the same record. `space = <a Group>`
keys it in the Group's names, and every scope, filing and Setup hold that names it resolves there. A second install changes nothing;
what cannot be is refused, by name."""
import sys

from where import FULL as PACKAGES, SAMPLES  # (also makes `import pkg` work)

from pkg.read import Refused, from_disk
from pkg.release import compile_package
from pkg.release.ids import key_id, space_key_id, with_ids
from in_memory import brain_with, changed, look, put, records

SOURCES = from_disk(PACKAGES, SAMPLES)
KEY = "fixture:inbox"
fails = []


def check(name, ok, got=None):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else "  got %r" % (got,)))
    if not ok:
        fails.append(name)


def feed(inbox, group=False):
    """Feed with its Inbox declared as `inbox`, and with a Group of its own when asked"""
    def sources(folder):
        files = SOURCES(folder)
        if folder != "feed":
            return files
        text = files["package.py"].decode() if isinstance(files["package.py"], bytes) else files["package.py"]
        assert "class Inbox(Collection): pass" in text
        declared = inbox
        if group:
            declared = 'class Keepers(Group):\n    key = "fixture:group"\n\n\n' + inbox
            text = text.replace("from pkg import (", "from pkg import (Group, ", 1)
        return dict(files, **{"package.py": text.replace("class Inbox(Collection): pass", declared, 1).encode()})
    return sources


def refusal(inbox, group=False):
    try:
        compile_package(feed(inbox, group), "feed")
    except Refused as error:
        return str(error)
    return ""


def in_force(sources):
    brain = brain_with("base", "shell")
    put(brain, sources, "feed")
    return brain


# its name
brain = in_force(feed('class Inbox(Collection):\n    key = "%s"\n' % KEY))
check("with no name a Collection is called by its class name", brain.read(KEY).get("name") == "Inbox", brain.read(KEY))
NAMED = feed('class Inbox(Collection):\n    key = "%s"\n    name = "Arrived items"\n' % KEY)
brain = in_force(NAMED)
before = brain.read(KEY)
check("with name = \"...\" it keeps that name", before.get("name") == "Arrived items", before)
check("a second install with the same name changes nothing", not changed(look(brain, NAMED, "feed")[1]))
answer = put(brain, feed('class Inbox(Collection):\n    key = "%s"\n    name = "Items in"\n' % KEY), "feed")
check("a changed name is a change of that field only, on the same record",
      changed(answer).get(KEY) == "changed" and brain.read(KEY) == dict(before, name="Items in"), (changed(answer), brain.read(KEY)))
for label, inbox in (("a number", "    name = 3\n"), ("empty", '    name = ""\n')):
    why = refusal("class Inbox(Collection):\n" + inbox)
    check("a name that is %s is refused, saying so" % label, "name" in why, why)

# its key space
SPACED = feed('class Inbox(Collection):\n    key = "%s"\n    space = Keepers\n' % KEY, group=True)
brain = in_force(SPACED)
GROUP = brain.sid("fixture:group")
INBOX = space_key_id(GROUP, KEY)
check("a spaced Collection's record names the Group's key", records(SPACED, "feed")[KEY].get("space") == "fixture:group")
check("it stands at the id of its key in the Group's names, never at the caller's own key",
      INBOX in brain.records and brain.sid(KEY) not in brain.records)
check("an automation's scope = Inbox is that id",
      all(brain.read(key)["scope"] == INBOX for key in ("automation:feed/item-arrives", "automation:feed/reconcile")))
check("the Connection that sets one off is filed there", (brain.sid("connection:example-feed"), INBOX, "in") in brain.links)
check("the package's automation identity may change it", (brain.id_of("@identity:automations:feed"), INBOX, "change") in brain.links)
held = brain.read("setup:feed/1.0.0")["holds"]
check("the Setup holds the Group and not the Collection: a lander who may change the Group is never refused the landing",
      GROUP in held and INBOX not in held, held)
check("a second install changes nothing", not changed(look(brain, SPACED, "feed")[1]))
caller = "00000000-0000-4000-8000-0000000000aa"
check("a space is keyed as the core keys it: the group's id first, then the key in its names",
      with_ids("@space{g:k|c:k}", lambda key: key_id(caller, key)) == space_key_id(key_id(caller, "g:k"), "c:k"))
for label, inbox in (("no such class", "class Inbox(Collection):\n    space = Nobody\n"),
                     ("a Collection, not a Group", "class Other(Collection): pass\n\n\nclass Inbox(Collection):\n    space = Other\n"),
                     ("a literal", 'class Inbox(Collection):\n    space = "fixture:group"\n')):
    why = refusal(inbox, group=True)
    check("a space that is %s is refused, naming the Group it wants" % label, "space" in why and "Group" in why, why)

print("collection words: %s" % ("%d failed" % len(fails) if fails else "all passed"))
sys.exit(1 if fails else 0)
