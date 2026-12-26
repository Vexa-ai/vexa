"""python3 installer/pkg/tests/seeded_public_test.py · Seeded public = True: that one seeded record is seen by "all" (see ["all"]), never
its Collection. Refused with once; a Collection has no public, and its readers never name "all"."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import FULL as PACKAGES, SAMPLES

from pkg.compiler import compile_package
from pkg.disk import from_disk
from pkg.load import Refused
from pkg.release import EVERYONE
from in_memory import brain_with, changed, look, put, records

SOURCES = from_disk(PACKAGES, SAMPLES)
KEY = "record:feed/welcome-page"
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


def seeded(words, uid="w1"):
    return ('class WelcomePage(Seeded):\n    kind = Item\n    inside = Inbox\n    body = {"name": "Welcome", "uid": "%s", "stage": "draft"}\n%s'
            % (uid, "".join("    %s\n" % w for w in words)))


def feed(extra="", version="1.0.0", collection="class Inbox(Collection): pass"):
    """Feed with `extra` declared after its Inbox"""
    def sources(name):
        files = SOURCES(name)
        if name != "feed":
            return files
        text = files["package.py"].decode() if isinstance(files["package.py"], bytes) else files["package.py"]
        text = text.replace("class Inbox(Collection): pass", collection + "\n\n" + extra, 1)
        text = text.replace("from pkg import (", "from pkg import (Seeded, ", 1)
        text = text.replace('Package("Feed", "1.0.0"', 'Package("Feed", "%s"' % version, 1)
        return dict(files, **{"package.py": text.encode()})
    return sources


# ── compile ────────────────────────────────────────────────────────────────────────────────────────────────────────────────
pub = feed(seeded(["public = True"]))
parts = compile_package(pub, "feed")
seed = json.loads(parts["records/welcome-page.json.seed.json"])
check("1 public = True compiles see [\"all\"] on that one record", seed.get("see") == ["all"] and seed.get("key") == KEY, seed)
inbox = json.loads(parts["collections/inbox.json.seed.json"]) if "collections/inbox.json.seed.json" in parts else \
    next(json.loads(c) for p, c in parts.items() if p.endswith(".seed.json") and json.loads(c).get("key") == "collection:feed/inbox")
check("1b its Collection is not widened", "all" not in (inbox.get("see") or []), inbox)
check("1c the release lists it (public)", json.loads(parts["release.json"]).get("public") == [KEY], json.loads(parts["release.json"]).get("public"))
plain = json.loads(compile_package(feed(seeded([])), "feed")["records/welcome-page.json.seed.json"])
check("2 without the word: see [] as before", plain.get("see") == [], plain)
check("2b ...and the release lists nothing public", "public" not in json.loads(compile_package(feed(seeded([])), "feed")["release.json"]))

# ── refused ────────────────────────────────────────────────────────────────────────────────────────────────────────────────
why = refusal(lambda: compile_package(feed(seeded(["once = True", "public = True"])), "feed"))
check("3 refused with once, with a clear error", why is not None and "public = True only without once" in why, why)
why = refusal(lambda: compile_package(feed(seeded(["public = False"])), "feed"))
check("3b public = True or absent", why is not None and "public = True or absent" in why, why)
why = refusal(lambda: compile_package(feed(collection='class Inbox(Collection):\n    public = True'), "feed"))
check("4 a Collection has no public", why is not None and "a Collection holds only" in why, why)
why = refusal(lambda: compile_package(feed(collection='class Inbox(Collection):\n    readers = ["all"]'), "feed"))
check("4b a Collection's readers still refuse all", why is not None and "readers =" in why, why)

# ── in force ───────────────────────────────────────────────────────────────────────────────────────────────────────────────
sees_all = {"kind": "see", "holder": EVERYONE}
sent = records(pub, "feed")
check("5 the record is sent with a see grant to everyone, and its Collection without one",
      sees_all in sent[KEY].get("grants", ()) and sees_all not in sent["collection:feed/inbox"].get("grants", ()), sent[KEY])
check("5b without the word it is sent without one", sees_all not in records(feed(seeded([])), "feed")[KEY].get("grants", ()))
check("5c the release says which records are public", sent["release:Feed@1.0.0"]["body"].get("public") == [KEY])
brain = brain_with("base", "shell")
put(brain, pub, "feed")
check("6 written", (EVERYONE, brain.sid(KEY), "see") in brain.links)
check("7 a second install changes nothing", not changed(look(brain, pub, "feed")[1]))

print("seeded_public: %d failed" % failures)
sys.exit(1 if failures else 0)
