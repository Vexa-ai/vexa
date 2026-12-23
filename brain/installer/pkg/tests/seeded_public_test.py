"""python3 installer/pkg/tests/seeded_public_test.py · Seeded public = True: that one seeded record is seen by "all" (see ["all"]), never
its Collection. Refused with once; a Collection has no public, and its readers never name "all". The access plan says it per
record ("public: <key>"); a later install that drops the word, or the record, ends "all"'s see, and so does uninstall."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import PACKAGES, SAMPLES

from pkg.compiler import compile_package
from pkg.disk import from_disk
from pkg.install import plan, EVERYONE
from pkg.load import Refused
from fake import FakeBrain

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


def fresh():
    brain = FakeBrain()
    for name in ("base", "shell"):
        brain.apply(plan(name, SOURCES(name), brain, deps=SOURCES)["ops"])
    return brain


def sees_all(brain, key):
    return (EVERYONE, brain.sid(key), "see") in brain.links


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
check("4b a Collection's readers still refuse «all»", why is not None and "readers =" in why, why)

# ── the access plan ────────────────────────────────────────────────────────────────────────────────────────────────────────
brain = fresh()
first = plan("feed", pub("feed"), brain, deps=pub)
check("5 the access plan says it per record: public: <key>", "public: " + KEY in first["report"]["access"], first["report"]["access"])
check("5b ...beside the plain line of a new record, which names «all» too",
      KEY + ': new, seen by ["all"], changed by ["@seed:operator:group"]' in first["report"]["access"], first["report"]["access"])
links = [op for op in first["ops"] if op.get("op") == "link" and op.get("src") == EVERYONE and op.get("kind") == "see"
         and op.get("dst") == brain.sid(KEY)]
check("6 the install writes «all»'s see on the record", len(links) == 1, links)
brain.apply(first["ops"])
check("6b written", sees_all(brain, KEY))
check("6c the Collection is still not seen by «all»", not sees_all(brain, "collection:feed/inbox"))
again = plan("feed", pub("feed"), brain, deps=pub)
check("7 a second install writes nothing", again["ops"] == [] and not again["report"].get("public_ended"), again["ops"][:3])

# ── removed on reinstall ───────────────────────────────────────────────────────────────────────────────────────────────────
for label, src in (("the word", feed(seeded([]), version="1.0.1")), ("the record", feed("", version="1.0.1"))):
    b = fresh()
    b.apply(plan("feed", pub("feed"), b, deps=pub)["ops"])
    later = plan("feed", src("feed"), b, deps=src)
    gone = [op for op in later["ops"] if op.get("op") == "unlink" and op.get("src") == EVERYONE and op.get("dst") == b.sid(KEY)]
    check("8 %s dropped: the next install ends «all»'s see" % label,
          gone == [{"op": "unlink", "src": EVERYONE, "dst": b.sid(KEY), "kind": "see"}], gone)
    check("8b %s dropped: said (public_ended, and the access plan)" % label,
          later["report"].get("public_ended") == [{"record": KEY, "why": "no longer public"}]
          and any(a.startswith("public no longer: " + KEY) for a in later["report"]["access"]),
          (later["report"].get("public_ended"), later["report"]["access"]))
    b.apply(later["ops"])
    check("8c %s dropped: written, «all» sees it no more" % label, not sees_all(b, KEY))
    after = plan("feed", src("feed"), b, deps=src)
    check("8d %s dropped: once gone, nothing more is planned" % label,
          not [op for op in after["ops"] if op.get("src") == EVERYONE and op.get("dst") == b.sid(KEY)])

# the apply path (the core's apply adds grants only): the unlink still goes in the ops written after it
b = fresh()
b.apply(plan("feed", pub("feed"), b, deps=pub)["ops"])
src = feed(seeded([]), version="1.0.1")
applied = plan("feed", src("feed"), b, deps=src, apply=True)
check("9 apply: the unlink is in the ops written beside apply",
      {"op": "unlink", "src": EVERYONE, "dst": b.sid(KEY), "kind": "see"} in applied["ops"], applied["ops"][:5])

# ── uninstall ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
from pkg import __main__ as cli
from pkg import wire
class Client:
    pass
b = fresh()
b.apply(plan("feed", pub("feed"), b, deps=pub)["ops"])
real_live = wire.LiveBrain
wire.LiveBrain = lambda client: b
try:
    out = cli.uninstall(Client(), "feed", dry_run=True)
finally:
    wire.LiveBrain = real_live
check("10 uninstall ends «all»'s see on the public record, in its one batch",
      {"op": "unlink", "src": EVERYONE, "dst": b.sid(KEY), "kind": "see"} in out.get("ops", [])
      and out.get("public_ended") == [{"record": KEY, "why": "uninstalled"}], out)

print("seeded_public: %d failed" % failures)
sys.exit(1 if failures else 0)
