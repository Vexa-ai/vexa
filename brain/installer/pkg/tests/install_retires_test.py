"""python3 installer/pkg/tests/install_retires_test.py · an upgrade ends, and never deletes, the automations its release no longer
declares (pkg/install.py retire_automations), on the fake brain: the dry run (the plan, written nowhere) lists exactly those, the
install ends exactly those with a "retired by" fact, nothing of another package or a person is touched, a reinstall is a no-op,
a release that drops nothing ends nothing, and a later release that declares one again un-ends it. What the installed release
declared is read from the brain (its Setup's members, at the keys its automation identity lists), never compiled again: a
release holding generated parts (contracts/words.json, ui/colors.css) and Meetings 1.6.0, whose own modules no release stores,
are read alike."""
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import FULL as PACKAGES, SAMPLES

import pkg.install
from pkg.disk import from_disk
from pkg.install import plan, retired_read_back
from pkg.load import load
from fake import FakeBrain

SOURCES = from_disk(PACKAGES, SAMPLES)
VERSION = load("feed", SOURCES("feed")).line["version"]
EXTRA = ["Recount", "Resync", "Recheck"]             # Feed's two automations and three more: five

failures = 0


def check(name, ok, why=""):
    global failures
    failures += not ok
    print(("ok  " if ok else "FAIL"), name, "" if ok else why)


def feed(version, extra):
    """Feed at a version, with Reconcile copied once for each extra automation"""
    def sources(folder):
        files = SOURCES(folder)
        if folder != "feed":
            return files
        text = files["package.py"].decode() if isinstance(files["package.py"], bytes) else files["package.py"]
        more = "".join('\n\nclass %s(Automation):\n    """the feed\'s own list read again: %s"""\n    scope = Inbox\n'
                       '    trigger = every(3600)\n    steps = [do.request(connection=Feed, call="items.list", as_="self", mapping=FeedItems)]\n'
                       '    interval = 3600\n' % (name, name.lower()) for name in extra)
        text = text.replace("\n\n# ── Tools", more + "\n\n# ── Tools", 1).replace('"Feed", "%s"' % VERSION, '"Feed", "%s"' % version, 1)
        return dict(files, **{"package.py": text.encode()})
    return sources


def install(brain, sources):
    result = plan("feed", sources("feed"), brain, deps=sources)
    brain.apply(result["ops"])
    return result


def state(brain):
    return copy.deepcopy((brain.records, brain.links, brain.facts, brain.ended))


def next_version(version):
    head, last = version.rsplit(".", 1)
    return "%s.%d" % (head, int(last) + 1)


brain = FakeBrain()
for name in ("base", "shell"):
    plan_ = plan(name, SOURCES(name), brain, deps=SOURCES)
    brain.apply(plan_["ops"])
first = install(brain, feed(VERSION, EXTRA))
automations = sorted(k for k in first["report"]["created"] if k.startswith("automation:feed/"))
old_setup = brain.sid("setup:feed/" + VERSION)
check("the first release declares five automations, each in its Setup", len(automations) == 5
      and all((brain.sid(k), old_setup, "in") in brain.links for k in automations), automations)

# another package's automation at the same name, and a person's own automation filed in Feed's Setup: never touched
brain.add("setup:other/1.0.0", {"kind": "Setup", "name": "Other", "version": 10000})
other = brain.add("automation:other/recount", {"kind": "Automation", "name": "another package's recount"})
brain.links.add((other, brain.sid("setup:other/1.0.0"), "in"))
person = str(uuid.uuid4())
brain.records[person] = {"id": person, "rev": 1, "body": json.dumps({"kind": "Automation", "name": "a person's own"})}
brain.links.add((person, old_setup, "in"))
hand = brain.add("automation:by-hand", {"kind": "Automation", "name": "the operator's own, filed by hand"})   # the installer's
brain.records[hand]["by"] = brain.caller             # own hand, but at no key of Feed's: its identity does not list it
brain.links.add((hand, old_setup, "in"))

V2 = next_version(VERSION)
dropping = feed(V2, ["Recheck"])                     # drops Recount and Resync: 2 of 5
dropped = sorted(["automation:feed/recount", "automation:feed/resync"])
before = state(brain)
dry = plan("feed", dropping("feed"), brain, deps=dropping)
listed = dry["report"].get("retired") or []
check("dry run: it lists exactly the two dropped, with ids and names",
      sorted(r["id"] for r in listed) == sorted(brain.sid(k) for k in dropped) and all(r["name"] for r in listed), listed)
check("dry run: it writes nothing", state(brain) == before)
print("dry run:", json.dumps(listed, ensure_ascii=False, indent=1))

upgrade = install(brain, dropping)
ends = [op for op in upgrade["ops"] if op["op"] == "end"]
check("install: it ends exactly those two, reason retired, and deletes nothing",
      sorted(op["id"] for op in ends) == sorted(brain.sid(k) for k in dropped) and all(op["reason"] == "retired" for op in ends)
      and set(before[0]) <= set(brain.records), ends)
back = retired_read_back(upgrade["report"]["retired"], brain.get)
check("read back: each is ended and carries «retired by release:Feed@%s», its source the install" % V2,
      len(back) == 2 and all(r["ended"] and r["fact"] for r in back)
      and all(f["source"] == "install:Feed@" + V2 and f["body"]["says"] == "retired by release:Feed@" + V2
              for k in dropped for f in brain.facts[brain.sid(k)]), back)
check("install: the ones still declared stay live, moved to the new Setup",
      all(brain.sid(k) not in brain.ended and (brain.sid(k), brain.sid("setup:feed/" + V2), "in") in brain.links
          for k in automations if k not in dropped))
check("nothing of another package or a person is touched, even filed in the Setup", all(
      r not in brain.ended and r not in brain.facts for r in (other, person, hand))
      and {(person, old_setup, "in"), (hand, old_setup, "in")} <= brain.links)
check("history kept: a retired one stays in the Setup that held it", all((brain.sid(k), old_setup, "in") in brain.links for k in dropped))

again = plan("feed", dropping("feed"), brain, deps=dropping)
check("re-install of the same release: a no-op", not again["ops"] and not again["report"].get("retired"), again["ops"])

V3 = next_version(V2)
same = feed(V3, ["Recheck"])
kept = install(brain, same)
check("a release that drops nothing ends nothing", not [op for op in kept["ops"] if op["op"] == "end"]
      and not kept["report"].get("retired"), kept["report"].get("retired"))

V4 = next_version(V3)
back_again = install(brain, feed(V4, ["Recount", "Recheck"]))
check("a later release that declares one again un-ends it (put), and ends nothing",
      brain.sid("automation:feed/recount") not in brain.ended and brain.sid("automation:feed/resync") in brain.ended
      and "automation:feed/recount" in back_again["report"].get("unended", [])
      and not [op for op in back_again["ops"] if op["op"] == "end"], back_again["report"].get("unended"))

# a sealed automation owns its self-held identity, which owns every record it put (core/api/worker.py sealed, put): core_end
# cascades down owner links (core/sql/57-link-life.sql), so retiring one would end those. It is kept, listed, and not ended.
brain = FakeBrain()
for name in ("base", "shell"):
    brain.apply(plan(name, SOURCES(name), brain, deps=SOURCES)["ops"])
install(brain, feed(VERSION, EXTRA))
sealed, owner = brain.sid("automation:feed/resync"), brain.sid("automation:feed/recount")
body = json.loads(brain.records[sealed]["body"])
body["steps"] = [{"action": "snapshot", "list": "x"}, {"action": "put_copies", "list": "x"}]   # as a sealed one's steps read
brain.records[sealed]["body"] = json.dumps(body)
identity, page, doc = (str(uuid.uuid4()) for _ in range(3))
brain.records[identity] = {"id": identity, "rev": 1, "body": json.dumps({"kind": "Identity", "automation": sealed, "sealed": True})}
brain.records[page] = {"id": page, "rev": 2, "body": json.dumps({"kind": "Page", "title": "a page it put"})}
brain.records[doc] = {"id": doc, "rev": 2, "body": json.dumps({"kind": "Doc", "title": "a doc it put"})}
brain.links |= {(identity, sealed, "owned_by"), (page, identity, "owned_by"), (doc, identity, "owned_by")}
holder = str(uuid.uuid4())                           # a record owned_by an unsealed automation: kept as well
brain.records[holder] = {"id": holder, "rev": 1, "body": json.dumps({"kind": "Page", "title": "owned by recount"})}
brain.links.add((holder, owner, "owned_by"))
owned = {k: copy.deepcopy(brain.records[k]) for k in (identity, page, doc, holder)}
recheck = brain.sid("automation:feed/recheck")

V2 = next_version(VERSION)
dropping = feed(V2, ["Recheck"])                     # drops Recount (owned) and Resync (sealed)
before = state(brain)
dry = plan("feed", dropping("feed"), brain, deps=dropping)
kept = {r["id"]: r for r in dry["report"].get("retire_kept") or []}
check("dry run: the sealed one and the owned one are kept, listed in retire_kept with id, name and why",
      set(kept) == {sealed, owner}
      and kept[sealed]["why"] == "sealed: ending would end what it owns"
      and kept[owner]["why"] == "owned: ending would end what it owns"
      and all(r["name"] for r in kept.values())
      and not dry["report"].get("retired") and state(brain) == before, dry["report"].get("retire_kept"))
print("dry run kept:", json.dumps(list(kept.values()), ensure_ascii=False, indent=1))
upgrade = install(brain, dropping)
check("install: a dropped sealed automation is not ended, carries no «retired» fact, and nothing is read back for it",
      sealed not in brain.ended and owner not in brain.ended and not [op for op in upgrade["ops"] if op["op"] == "end"]
      and not any(f["body"].get("kind") == "retired" for k in (sealed, owner) for f in brain.facts.get(k, []))
      and not upgrade["report"].get("retired") and not retired_read_back(upgrade["report"].get("retired") or [], brain.get))
check("install: its identity and the pages and docs it owns are untouched",
      all(k not in brain.ended and k not in brain.facts and brain.records[k] == owned[k] for k in owned)
      and {(identity, sealed, "owned_by"), (page, identity, "owned_by"), (doc, identity, "owned_by"), (holder, owner, "owned_by")}
      <= brain.links)

# a release holds the parts the compiler generated beside what the author sent (install.release_body): the Shell's ui/colors.css
# from its Colors, a package's contracts/words.json from its Words. The retire read never compiles those files again: it reads
# what the installed release's Setup holds.
WORDS = ('\n\nclass FeedWords(Words):\n    missing = "-"\n    times = "x"\n    arrows = {"up": "^", "down": "v"}\n'
         '    dates = {"locale": "en", "day": {}, "dayThisYear": {}, "time": {}, "join": " "}\n    refresh = "Refresh"\n')


def worded(sources):
    """Feed's sources with a Words class: its release then holds contracts/words.json, which the compiler generates"""
    def with_words(folder):
        files = sources(folder)
        if folder != "feed":
            return files
        text = files["package.py"].decode().replace("\n\n# ── Tools", WORDS + "\n\n# ── Tools", 1).replace("from pkg import (", "from pkg import (Words, ", 1)
        return dict(files, **{"package.py": text.encode()})
    return with_words


def stored_files(brain, name):
    installed = json.loads(brain.read("installed:" + name)["body"])
    return json.loads(brain.read("release:" + installed["release"])["body"])["files"]


brain = FakeBrain()
for name in ("base", "shell"):
    brain.apply(plan(name, SOURCES(name), brain, deps=SOURCES)["ops"])
install(brain, worded(feed(VERSION, EXTRA)))
check("the installed release holds a generated part: contracts/words.json", "contracts/words.json" in stored_files(brain, "feed"),
      sorted(stored_files(brain, "feed")))
V2 = next_version(VERSION)
dropping = worded(feed(V2, ["Recheck"]))
before = state(brain)
dry = plan("feed", dropping("feed"), brain, deps=dropping)
check("a release holding a generated part: the dry run reads it and lists exactly the two dropped, writing nothing",
      not dry["report"].get("retire_unread") and sorted(r["id"] for r in dry["report"].get("retired") or []) == sorted(brain.sid(k) for k in dropped)
      and state(brain) == before, dry["report"].get("retire_unread") or dry["report"].get("retired"))
upgrade = install(brain, dropping)
check("a release holding a generated part: the install ends exactly those two",
      sorted(op["id"] for op in upgrade["ops"] if op["op"] == "end") == sorted(brain.sid(k) for k in dropped))

# the Shell's release holds ui/colors.css, generated from its Colors: an upgrade of the Shell reads it (as on Shell 1.99.5)
brain = FakeBrain()
for name in ("base", "shell"):
    brain.apply(plan(name, SOURCES(name), brain, deps=SOURCES)["ops"])
check("the Shell's installed release holds ui/colors.css", "ui/colors.css" in stored_files(brain, "shell"))
shell_version = json.loads(brain.read("installed:shell")["body"])["version"]
text = SOURCES("shell")["package.py"].decode()
shell_next = lambda folder: (dict(SOURCES(folder), **{"package.py": text.replace('"%s"' % shell_version, '"%s"' % next_version(shell_version), 1)
                                                      .encode()}) if folder == "shell" else SOURCES(folder))
up = plan("shell", shell_next("shell"), brain, deps=shell_next)
check("the Shell's upgrade reads its installed release: no retire_unread", up["report"]["version"] == next_version(shell_version)
      and not up["report"].get("retire_unread"), up["report"].get("retire_unread"))


# fail-safe: the old Setup not to be read (its members), or no identity that lists the package's automations: nothing is ended
def unlisted(brain):
    """the walk of Feed's old Setup refused; every other collection read as before"""
    members, setup = brain.members, brain.sid("setup:feed/" + VERSION)
    def refused(collection_id):
        if collection_id == setup:
            raise OSError("walk refused")
        return members(collection_id)
    brain.members = refused


for why, spoil in (("the Setup's members", unlisted),
                   ("the identity", lambda brain: brain.records.pop(brain.sid("automation-identity:" + brain.sid("automations:feed"))))):
    brain = FakeBrain()
    for name in ("base", "shell"):
        brain.apply(plan(name, SOURCES(name), brain, deps=SOURCES)["ops"])
    install(brain, feed(VERSION, EXTRA))
    spoil(brain)
    dry = plan("feed", feed(V2, ["Recheck"])("feed"), brain, deps=feed(V2, ["Recheck"]))
    upgrade = install(brain, feed(V2, ["Recheck"]))
    check("%s unreadable: retire_unread says why, and nothing is ended" % why,
          dry["report"].get("retire_unread") and not dry["report"].get("retired")
          and not [op for op in upgrade["ops"] if op["op"] == "end"] and not brain.ended, dry["report"].get("retire_unread"))

# Meetings 1.6.0 holds its own modules (vexa.py), which no release stores, so no compile could read it again. Its
# Setup can: a dry run of this tree's Meetings lists exactly the eight *-from-hook automations it dropped, and keeps none.
OLD_MEETINGS = "32c83aac4"
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
scratch = tempfile.mkdtemp(prefix="retires-meetings-")
archive = subprocess.run(["git", "-C", REPO, "archive", OLD_MEETINGS, "brain/packages/2_meetings"], capture_output=True)
if archive.returncode:                                 # an archive or a shallow checkout holds no 32c83aac4: say so, skip
    print("skip  Meetings 1.6.0 dry run: git has no %s here (%s)" % (OLD_MEETINGS, archive.stderr.decode().strip()[:120]))
    shutil.rmtree(scratch)
    sys.exit(1 if failures else 0)
try:
    subprocess.run(["tar", "-x", "-C", scratch], input=archive.stdout, check=True)
    old_meetings = from_disk(os.path.join(scratch, "brain", "packages"))
    MAIN = from_disk(PACKAGES)
    # it declared Shell ^1.0 and Calls ^0.27.0; this tree's Shell and Calls are past those ranges (pkg.install.satisfies), so
    # the fixture names the ranges this tree's Meetings declares for them: only its automations are under test here
    old_files = dict(old_meetings("meetings"))
    for used, was in (("Shell", b"^1.0"), ("Calls", b"^0.27.0")):
        now = load("meetings", MAIN("meetings")).line["uses"][used].encode()
        old_line = b'"%s": "%s"' % (used.encode(), was)
        assert old_line in old_files["package.py"], old_line
        old_files["package.py"] = old_files["package.py"].replace(old_line, b'"%s": "%s"' % (used.encode(), now), 1)
    then = lambda folder: old_files if folder == "meetings" else MAIN(folder)   # its modules: for installing it only
    check("Meetings at %s is 1.6.0 and holds vexa.py" % OLD_MEETINGS,
          load("meetings", then("meetings")).line["version"] == "1.6.0" and "vexa.py" in then("meetings"))
    brain = FakeBrain()
    checks = pkg.install.check_automations         # the dependencies only: a fake brain holds none of the rights a running
    pkg.install.check_automations = lambda parts, B: None          # one gave People's automations (the operator's Companies)
    try:
        for name in ("base", "shell", "people", "jobs", "calls"):
            brain.apply(plan(name, MAIN(name), brain, deps=MAIN)["ops"])
    finally:
        pkg.install.check_automations = checks
    old = plan("meetings", then("meetings"), brain, deps=then)
    brain.apply(old["ops"])
    check("Meetings 1.6.0 installed", json.loads(brain.read("installed:meetings")["body"])["version"] == "1.6.0"
          and "vexa.py" not in json.loads(brain.read("release:" + json.loads(brain.read("installed:meetings")["body"])["release"])["body"])["files"])
    before = state(brain)
    dry = plan("meetings", MAIN("meetings"), brain, deps=MAIN)
    hooks = ["admitted", "bot-outcome", "departed", "failure-stage", "language", "reason", "segments", "transcription-outcome"]
    want = {brain.sid("automation:meetings/%s-from-hook" % h): h for h in hooks}
    got = dry["report"].get("retired") or []
    check("a dry run of this tree's Meetings retires exactly the eight *-from-hook, keeps none, reads it, writes nothing",
          sorted(r["id"] for r in got) == sorted(want) and not dry["report"].get("retire_kept")
          and not dry["report"].get("retire_unread") and state(brain) == before,
          (dry["report"].get("retire_unread"), dry["report"].get("retire_kept"), [r["name"] for r in got]))
    print("Meetings 1.6.0 -> %s dry run retired:" % dry["report"]["version"],
          json.dumps([dict(r, key="automation:meetings/%s-from-hook" % want.get(r["id"], "?")) for r in got], ensure_ascii=False, indent=1))
finally:
    shutil.rmtree(scratch)

sys.exit(1 if failures else 0)
