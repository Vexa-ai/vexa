"""python3 installer/pkg/tests/group_automation_test.py · a Group's members = ["@automation"]: the package's own automation identity is a
member of its own Group. Refused on a person's id, another token, a core access group, a package with no automation identity and one
not named as its folder. Whose Group it is, the brain judges (adopts)."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import FULL as PACKAGES, SAMPLES

from pkg.compiler import compile_package
from pkg.disk import from_disk
from pkg.load import Refused
from in_memory import brain_with, changed, look, put, records

SOURCES = from_disk(PACKAGES, SAMPLES)
IDENTITY_KEY = "automation-identity:@seed:automations:feed"
failures = 0


def check(name, ok, why=""):
    global failures
    failures += not ok
    print(("ok  " if ok else "FAIL"), name, "" if ok else why)


def refusal(run):
    try:
        run()
        return None
    except Refused as e:
        return str(e)


def feed(group, version="1.0.0", automations=True):
    """Feed with a Group of its own, declared as `group`"""
    def sources(name):
        files = SOURCES(name)
        if name != "feed":
            return files
        text = files["package.py"].decode() if isinstance(files["package.py"], bytes) else files["package.py"]
        text = text.replace("class Inbox(Collection): pass", group + "\n\nclass Inbox(Collection): pass", 1)
        text = text.replace("from pkg import (", "from pkg import (Group, ", 1)
        text = text.replace('Package("Feed", "1.0.0"', 'Package("Feed", "%s"' % version, 1)
        if not automations:                             # every Automation class (and what only they name) taken out
            head, _, rest = text.partition("class ItemArrives(Automation):")
            text = head + "\n" + rest[rest.index("\npackage = Package("):]
        return dict(files, **{"package.py": text.encode()})
    return sources


WITH = 'class Keepers(Group):\n    key = "fixture:group"\n    members = ["@automation"]\n'
WITHOUT = 'class Keepers(Group):\n    key = "fixture:group"\n'


# ── accepted on its own Group ──────────────────────────────────────────────────────────────────────────────────────────────
src = feed(WITH)
seed = json.loads(compile_package(src, "feed")["identity.json.seed.json"])
check("1 the identity's seed names the Group (member_of), by its seed key", seed.get("member_of") == ["@seed:fixture:group"], seed)
sent = records(src, "feed")
member = {"kind": "member", "dst_key": "fixture:group"}
check("2 the identity is sent as a member of the Group, and nothing else is a member of anything",
      [key for key, one in sent.items() for link in one.get("links", ()) if link["kind"] == "member"] == [IDENTITY_KEY]
      and member in sent[IDENTITY_KEY]["links"], sent[IDENTITY_KEY])
check("2b the release says so, for the brain to judge whose Group it is", sent["release:Feed@1.0.0"]["body"].get("members") == [[IDENTITY_KEY, "fixture:group"]],
      sent["release:Feed@1.0.0"]["body"].get("members"))
brain = brain_with("base", "shell")
put(brain, src, "feed")
check("3 written: the identity is a member of the Group",
      (brain.id_of("@identity:automations:feed"), brain.sid("fixture:group"), "member") in brain.links)
check("4 a second install changes nothing", not changed(look(brain, src, "feed")[1]))
sent = records(feed(WITHOUT, "1.0.1"), "feed")
check("5 the token dropped: the release names no member", "members" not in sent["release:Feed@1.0.1"]["body"]
      and member not in sent[IDENTITY_KEY].get("links", ()))

# ── refused ────────────────────────────────────────────────────────────────────────────────────────────────────────────────
for label, group in (("a person's id", 'class Keepers(Group):\n    key = "fixture:group"\n    members = ["11111111-2222-4333-8444-555555555555"]\n'),
                     ("another token", 'class Keepers(Group):\n    key = "fixture:group"\n    members = ["@operator"]\n'),
                     ("the token and more", 'class Keepers(Group):\n    key = "fixture:group"\n    members = ["@automation", "@automation"]\n'),
                     ("a bare token, not a list", 'class Keepers(Group):\n    key = "fixture:group"\n    members = "@automation"\n'),
                     ("the operator's group", 'class Keepers(Group):\n    key = "operator:group"\n    members = ["@automation"]\n'),
                     ("an audience's core group", 'class Keepers(Group):\n    key = "group:audiences/everyone"\n    members = ["@automation"]\n'),
                     ("the worker's", 'class Keepers(Group):\n    key = "worker:automations"\n    members = ["@automation"]\n')):
    bad = feed(group)
    message = refusal(lambda: compile_package(bad, "feed"))
    check("9 refused: %s" % label, bool(message), message)

bare = feed(WITH, automations=False)
message = refusal(lambda: compile_package(bare, "feed")) or ""
check("10 refused: a package with no automation identity", "no automation" in message or "has none" in message, message)

bad = feed('class Keepers(Group):\n    key = "account-group:x"\n    members = ["@automation"]\n')
message = refusal(lambda: compile_package(bad, "feed"))
check("11 refused: an account group", bool(message) and "core access group" in message, message)


def named_otherwise(name):
    files = feed(WITH)(name)
    return dict(files, **{"package.py": files["package.py"].replace(b'Package("Feed"', b'Package("Twin"', 1)}) if name == "feed" else files


message = refusal(lambda: compile_package(named_otherwise, "feed")) or ""
check("12 refused: a package not named as its folder", "named as its folder" in message, message)

print("group_automation: %d failed" % failures)
sys.exit(1 if failures else 0)
