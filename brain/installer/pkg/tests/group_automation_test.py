"""python3 installer/pkg/tests/group_automation_test.py · a Group's members = ["@automation"]: the package's own automation identity is a
member of its own Group. Accepted on the package's own Group, with the core's member link
written by the install and said in the plan (members_added, and access); refused on a person's id, another token, a core access
group, a package with no automation identity, and a Group another installed package owns; the link is taken away when the token
is dropped and at uninstall; a second install writes nothing."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import PACKAGES, SAMPLES

from pkg.compiler import compile_package
from pkg.disk import from_disk
from pkg.install import plan
from pkg.load import Refused
from fake import FakeBrain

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


def fresh():
    brain = FakeBrain()
    for name in ("base", "shell"):
        brain.apply(plan(name, SOURCES(name), brain, deps=SOURCES)["ops"])
    return brain


def identity_of(brain):
    return brain.sid("automation-identity:" + brain.sid("automations:feed"))


# ── accepted on its own Group ──────────────────────────────────────────────────────────────────────────────────────────────
brain = fresh()
src = feed(WITH)
first = plan("feed", src("feed"), brain, deps=src)
GROUP, IDENT = brain.sid("fixture:group"), identity_of(brain)
member_ops = [op for op in first["ops"] if op.get("kind") == "member"]
check("1 the install writes the core's member link: the package's identity -> its own Group",
      member_ops == [{"op": "link", "src": IDENT, "dst": GROUP, "kind": "member"}], member_ops)
seed = json.loads(compile_package(src, "feed")["identity.json.seed.json"])
check("1b the identity's seed names the Group (member_of), by its seed key", seed.get("member_of") == ["@seed:fixture:group"], seed)
check("2 the plan says it: members_added", first["report"].get("members_added") == [{"identity": IDENTITY_KEY, "group": "fixture:group"}],
      first["report"].get("members_added"))
check("2b ...and among its access facts", any("member of its own Group" in a and "fixture:group" in a for a in first["report"]["access"]),
      first["report"]["access"])
brain.apply(first["ops"])
check("3 written: the identity is a member of the Group", GROUP in brain.groups_of(IDENT))
again = plan("feed", src("feed"), brain, deps=src)
check("4 a second install writes nothing, and says no member again", again["ops"] == [] and not again["report"].get("members_added"),
      (again["ops"][:3], again["report"].get("members_added")))

# apply's input: an install that makes the Group goes the batch way (apply would upsert a key taken between plan and write); one
# whose Group is there already carries the link on the identity's desired record, kind 1
applied = plan("feed", src("feed"), fresh(), deps=src, apply=True)
check("5 apply: an install that makes the Group its identity joins goes the batch way",
      applied.get("apply") is None and "makes a Group" in (applied.get("apply_not") or ""), applied.get("apply_not"))
relinked = fresh()
relinked.apply(plan("feed", src("feed"), relinked, deps=src)["ops"])
relinked.links.discard((identity_of(relinked), relinked.sid("fixture:group"), "member"))
again_apply = plan("feed", src("feed"), relinked, deps=src, apply=True)
desired = [d for d in (again_apply.get("apply") or {}).get("desired") or [] if d["key"].startswith("automation-identity:")]
check("5b apply: the identity's desired record names the member link (kind 1, the Group's id)",
      bool(desired) and {"kind": 1, "dst": relinked.sid("fixture:group")} in (desired[0].get("links") or []), (again_apply.get("apply_not"), desired))

# an adopted identity (Package(identity=...)) whose member link is missing gets it, and only it
adopted = fresh()
adopted.apply([op for op in plan("feed", src("feed"), adopted, deps=src)["ops"] if op.get("kind") != "member"])
missing = plan("feed", src("feed"), adopted, deps=src)
check("6 an identity already there that is not a member yet: the link alone is planned",
      [op for op in missing["ops"] if op.get("kind") == "member"] == [{"op": "link", "src": IDENT, "dst": GROUP, "kind": "member"}]
      and missing["report"].get("members_added"), missing["ops"][:5])

# ── removed when dropped, and at uninstall ─────────────────────────────────────────────────────────────────────────────────
dropped = feed(WITHOUT, version="1.0.1")
later = plan("feed", dropped("feed"), brain, deps=dropped)
check("7 the token dropped: the next install takes the member link away",
      [op for op in later["ops"] if op.get("kind") == "member"] == [{"op": "unlink", "src": IDENT, "dst": GROUP, "kind": "member"}],
      [op for op in later["ops"] if op.get("kind") == "member"])
check("7b ...and says it (members_ended, and access)", later["report"].get("members_ended")
      and any("no longer" in a and "fixture:group" in a for a in later["report"]["access"]),
      (later["report"].get("members_ended"), later["report"]["access"]))
brain.apply(later["ops"])
check("7c written: the identity is in the Group no more", GROUP not in brain.groups_of(IDENT))
none_left = plan("feed", dropped("feed"), brain, deps=dropped)
check("7d once gone, nothing more is planned", not [op for op in none_left["ops"] if op.get("kind") == "member"])

from pkg import __main__ as cli
from pkg import wire
class Client:                                            # uninstall's dry run over the fake: LiveBrain's reads, answered by it
    pass
gone = fresh()
gone.apply(plan("feed", src("feed"), gone, deps=src)["ops"])
real_live = wire.LiveBrain
wire.LiveBrain = lambda client: gone
try:
    out = cli.uninstall(Client(), "feed", dry_run=True)
finally:
    wire.LiveBrain = real_live
check("8 uninstall takes the member link away, in its one batch",
      {"op": "unlink", "src": IDENT, "dst": GROUP, "kind": "member"} in out.get("ops", []), out)

# ── refused ────────────────────────────────────────────────────────────────────────────────────────────────────────────────
for label, group in (("a person's id", 'class Keepers(Group):\n    key = "fixture:group"\n    members = ["f79d8f5b-c29e-862d-8413-30a78b2c73a1"]\n'),
                     ("another token", 'class Keepers(Group):\n    key = "fixture:group"\n    members = ["@operator"]\n'),
                     ("the token and more", 'class Keepers(Group):\n    key = "fixture:group"\n    members = ["@automation", "@automation"]\n'),
                     ("a bare token, not a list", 'class Keepers(Group):\n    key = "fixture:group"\n    members = "@automation"\n'),
                     ("the operator's group", 'class Keepers(Group):\n    key = "operator:group"\n    members = ["@automation"]\n'),
                     ("an audience's core group", 'class Keepers(Group):\n    key = "group:audiences/everyone"\n    members = ["@automation"]\n'),
                     ("the worker's", 'class Keepers(Group):\n    key = "worker:automations"\n    members = ["@automation"]\n')):
    bad = feed(group)
    message = refusal(lambda: plan("feed", bad("feed"), fresh(), deps=bad))
    check("9 refused: %s" % label, bool(message), message)

bare = feed(WITH, automations=False)
message = refusal(lambda: plan("feed", bare("feed"), fresh(), deps=bare)) or ""
check("10 refused: a package with no automation identity", "no automation" in message or "has none" in message, message)

# another installed package owns the Group's key: its Setup lists it (owns), so this package may not put its identity there
TWIN = '''"""Twin · a package of its own Group only."""
from pkg import Group, Package


class Keepers(Group):
    key = "fixture:group"


package = Package("Twin", "1.0.0", uses={"Base": "^1.0"})
'''
theirs = fresh()
owner = lambda name: {"package.py": TWIN} if name == "twin" else SOURCES(name)
theirs.apply(plan("twin", owner("twin"), theirs, deps=owner)["ops"])
both = lambda name: feed(WITH)(name) if name == "feed" else owner(name)
message = refusal(lambda: plan("feed", both("feed"), theirs, deps=both)) or ""
check("11 refused: a Group another installed package owns", "Setup of Twin" in message, message)

# a record at the key that is no Group
odd = fresh()
odd.add("fixture:group", {"kind": "Note", "name": "not a group"}, changed_by="op")
message = refusal(lambda: plan("feed", src("feed"), odd, deps=src)) or ""
check("12 refused: the key holds a record this package did not make", "did not make" in message, message)

# ── an allow list, ended packages counted, the batch path ────────────────────────────────
class LiveLike(FakeBrain):
    """as the live brain reads: of_kind leaves ended records out (find without ended=1), ever_of_kind keeps them"""
    def of_kind(self, kind):
        return [r for r in super().of_kind(kind) if r["id"] not in self.ended]

    def ever_of_kind(self, kind):
        return super().of_kind(kind)


def live_like():
    brain = LiveLike()
    for name in ("base", "shell"):
        brain.apply(plan(name, SOURCES(name), brain, deps=SOURCES)["ops"])
    return brain


# an uninstalled package's Group (its Installed and Setup ended, the Group still there with what people shared)
gone_owner = live_like()
gone_owner.apply(plan("twin", owner("twin"), gone_owner, deps=owner)["ops"])
gone_owner.apply([{"op": "end", "id": gone_owner.sid("setup:twin/1.0.0")}, {"op": "end", "id": gone_owner.sid("installed:twin")}])
check("13a the uninstalled package's Group is still there, its Setup and Installed ended",
      gone_owner.sid("fixture:group") in gone_owner.records and gone_owner.sid("setup:twin/1.0.0") in gone_owner.ended)
message = refusal(lambda: plan("feed", src("feed"), gone_owner, deps=src)) or ""
check("13 refused: the Group of an uninstalled (ended) package", "Setup of Twin" in message, message)

# a Group already on the brain that no Setup owns (made by hand, or left by a release that no longer lists it)
loose = live_like()
loose.add("fixture:group", {"kind": "Group", "name": "Someone's"}, changed_by="op")
message = refusal(lambda: plan("feed", src("feed"), loose, deps=src)) or ""
check("14 refused: an existing Group this package did not make", "did not make" in message, message)

# a package that first takes the Group without the token, then adds it: still refused, the ended owner counts
sneak = live_like()
sneak.apply(plan("twin", owner("twin"), sneak, deps=owner)["ops"])
sneak.apply([{"op": "end", "id": sneak.sid("setup:twin/1.0.0")}, {"op": "end", "id": sneak.sid("installed:twin")}])
plain_src = feed(WITHOUT)
try:
    sneak.apply(plan("feed", plain_src("feed"), sneak, deps=plain_src)["ops"])
except Exception:
    pass
message = refusal(lambda: plan("feed", feed(WITH, version="1.0.1")("feed"), sneak, deps=feed(WITH, version="1.0.1"))) or ""
check("15 refused: the token added later to a Group an ended package owned", "Setup of Twin" in message, message)

# a Group itself a member of another Group: its identity would see what that one sees
nested = fresh()
nested.apply(plan("feed", feed(WITHOUT)("feed"), nested, deps=feed(WITHOUT))["ops"])
nested.links.add((nested.sid("fixture:group"), nested.sid("operator:group"), "member"))
message = refusal(lambda: plan("feed", feed(WITH, version="1.0.1")("feed"), nested, deps=feed(WITH, version="1.0.1"))) or ""
check("16 refused: a Group that is itself a member of another Group", "itself a member of another Group" in message, message)

# the plan lists who is in the Group already
crowd = fresh()
crowd.apply(plan("feed", feed(WITHOUT)("feed"), crowd, deps=feed(WITHOUT))["ops"])
crowd.links.add(("person-1", crowd.sid("fixture:group"), "member"))
listed = plan("feed", feed(WITH, version="1.0.1")("feed"), crowd, deps=feed(WITH, version="1.0.1"))
check("17 the plan lists the Group's members already there", (listed["report"].get("members_added") or [{}])[0].get("members_there") == ["person-1"],
      listed["report"].get("members_added"))
check("17b the access line says the identity sees what any member shares with the Group",
      any("whatever any member shares" in a for a in listed["report"]["access"]), listed["report"]["access"])

# the batch path: a release that retires something (Reconcile dropped) is planned the old way; the same check, the same link
def retiring(group, version):
    base = feed(group, version)
    def sources(name):
        files = base(name)
        if name != "feed":
            return files
        text = files["package.py"].decode()
        head, _, rest = text.partition("class Reconcile(Automation):")
        text = head + rest[rest.index("\n\n\n# ── Tools"):]
        return dict(files, **{"package.py": text.encode()})
    return sources
batch = fresh()
batch.apply(plan("feed", feed(WITHOUT)("feed"), batch, deps=feed(WITHOUT))["ops"])
r = retiring(WITH, "1.0.1")
retired = plan("feed", r("feed"), batch, deps=r, apply=True)
check("18a a release that retires goes the batch path (no apply)", retired.get("apply") is None and retired["report"].get("retired"),
      (retired.get("apply_not"), retired["report"].get("retired")))
batch_ops = plan("feed", r("feed"), batch, deps=r)["ops"]
check("18b ...and writes the member link there", [op for op in batch_ops if op.get("kind") == "member"]
      == [{"op": "link", "src": identity_of(batch), "dst": batch.sid("fixture:group"), "kind": "member"}],
      [op for op in batch_ops if op.get("kind") == "member"])
ended_batch = live_like()
ended_batch.apply(plan("twin", owner("twin"), ended_batch, deps=owner)["ops"])
ended_batch.apply([{"op": "end", "id": ended_batch.sid("setup:twin/1.0.0")}, {"op": "end", "id": ended_batch.sid("installed:twin")}])
try:
    ended_batch.apply(plan("feed", feed(WITHOUT)("feed"), ended_batch, deps=feed(WITHOUT))["ops"])
except Exception:
    pass
message = refusal(lambda: plan("feed", r("feed"), ended_batch, deps=r)) or ""
check("18c refused on the batch path too: an ended package's Group, through a retiring release", "Setup of Twin" in message, message)

# an adopted identity another package's Setup owns
from pkg.install import check_group_members
claimed = fresh()
claimed.add("setup:other/1.0.0", {"kind": "Setup", "name": "Other", "owns": ["automation-identity:" + claimed.sid("automations:feed")]})
message = refusal(lambda: check_group_members(claimed, {"package": "Feed", "members": [[IDENTITY_KEY, "fixture:group"]]}, None, "feed"))
check("19 refused: an identity another package's Setup owns", bool(message) and "Setup of Other" in message, message)

# uninstall says what it ended
check("20 uninstall's answer names the member links it ends", out.get("members_ended") == [{"identity": IDENTITY_KEY, "group": "fixture:group", "why": "uninstalled"}],
      out.get("members_ended"))

for label, key in (("an account group", "account-group:x"),):
    bad = feed('class Keepers(Group):\n    key = "%s"\n    members = ["@automation"]\n' % key)
    message = refusal(lambda: plan("feed", bad("feed"), fresh(), deps=bad))
    check("21 refused: %s" % label, bool(message) and "core access group" in message, message)

# ── "own" faked three ways ────────────────────────────────────────────────────────────────
# 1. by name: folder feed calls itself Twin, and ended Twin's Setup owned the Group
by_name = live_like()
by_name.apply(plan("twin", owner("twin"), by_name, deps=owner)["ops"])
by_name.apply([{"op": "end", "id": by_name.sid("setup:twin/1.0.0")}, {"op": "end", "id": by_name.sid("installed:twin")}])
def named_twin(name):
    files = feed(WITH, "1.0.1")(name)
    if name != "feed":
        return files
    return dict(files, **{"package.py": files["package.py"].replace(b'Package("Feed"', b'Package("Twin"', 1)})
message = refusal(lambda: plan("feed", named_twin("feed"), by_name, deps=named_twin)) or ""
check("A1 refused: a package not named as its folder, posing as the ended owner of the Group", "named as its folder" in message, message)

# 2. in two steps: a hand-made Group adopted by a plain install (the batch path), then the token added
two = live_like()
two.add("fixture:group", {"kind": "Group", "name": "Sales"}, changed_by="op")
first_step = plan("feed", feed(WITHOUT)("feed"), two, deps=feed(WITHOUT))
two.apply(first_step["ops"])
setup_owns = json.loads(two.records[two.sid("setup:feed/1.0.0")]["body"]).get("owns") or []
check("A2a the plain install adopted the hand-made Group: its Setup owns the key", "fixture:group" in setup_owns, setup_owns)
release_made = json.loads(two.records[two.sid("release:Feed@1.0.0")]["body"]).get("groups_made")
check("A2b ...but its release does not list it as made", not release_made, release_made)
message = refusal(lambda: plan("feed", feed(WITH, "1.0.1")("feed"), two, deps=feed(WITH, "1.0.1"))) or ""
check("A2 refused: the token added to a Group the package adopted, not made", "did not make" in message, message)

# 3. a stray Setup record naming the package and owning the key
stray = live_like()
stray.add("fixture:group", {"kind": "Group", "name": "Sales"}, changed_by="op")
stray.add("someone:setup", {"kind": "Setup", "name": "Feed", "owns": ["fixture:group"], "holds": [stray.sid("fixture:group")]}, changed_by="op")
message = refusal(lambda: plan("feed", src("feed"), stray, deps=src)) or ""
check("A3 refused: a stray Setup that names the package and owns the key counts for nothing (and, not the folder's own, it claims)",
      "did not make" in message or "Setup of Feed" in message, message)

# the way that stays open: a Group the package made, the token added later; and its release carries that forward
grown = fresh()
grown.apply(plan("feed", feed(WITHOUT)("feed"), grown, deps=feed(WITHOUT))["ops"])
made_list = json.loads(grown.records[grown.sid("release:Feed@1.0.0")]["body"]).get("groups_made")
check("B1 a release lists the Group it made (groups_made)", made_list == ["fixture:group"], made_list)
later_on = plan("feed", feed(WITH, "1.0.1")("feed"), grown, deps=feed(WITH, "1.0.1"))
check("B2 the token added later to a Group the package made: the link is planned",
      [op for op in later_on["ops"] if op.get("kind") == "member"] == [{"op": "link", "src": identity_of(grown), "dst": grown.sid("fixture:group"), "kind": "member"}],
      later_on["ops"][:3])
grown.apply(later_on["ops"])
carried = json.loads(grown.records[grown.sid("release:Feed@1.0.1")]["body"]).get("groups_made")
check("B3 ...and the next release carries groups_made forward", carried == ["fixture:group"], carried)

# the batch path at write time: the key taken between plan and write; the node op is refused, nothing attaches
racy = fresh()
racy_plan = plan("feed", src("feed"), racy, deps=src)
racy.add("fixture:group", {"kind": "Group", "name": "Someone's"}, changed_by="op")
try:
    racy.apply(racy_plan["ops"]); took = True
except AssertionError:
    took = False
check("C1 a Group made at write time by someone else: the batch's create is refused (the core's Existing), no link attaches",
      not took and not any(k == "member" for (_, _, k) in racy.links), racy.links)

# advisories
operator_cut = fresh()
operator_cut.apply(plan("feed", src("feed"), operator_cut, deps=src)["ops"])
operator_cut.links.discard((identity_of(operator_cut), operator_cut.sid("fixture:group"), "member"))
re_add = plan("feed", src("feed"), operator_cut, deps=src)
check("D1 a reinstall that puts back a member link the operator removed says it among its access facts",
      any("member link written" in a for a in re_add["report"].get("access") or []), re_add["report"].get("access"))
gone_release = fresh()
gone_release.apply(plan("feed", src("feed"), gone_release, deps=src)["ops"])
del gone_release.records[gone_release.sid("release:Feed@1.0.0")]
message = refusal(lambda: plan("feed", feed(WITHOUT, "1.0.1")("feed"), gone_release, deps=feed(WITHOUT, "1.0.1"))) or ""
check("D2 the installed release not there to read: refused, fail closed", "not there to read" in message, message)
plain_gone = fresh()
plain_gone.apply(plan("feed", feed(WITHOUT)("feed"), plain_gone, deps=feed(WITHOUT))["ops"])
del plain_gone.records[plain_gone.sid("release:Feed@1.0.0")]
check("D2b ...but an identity in no Group, with no member declared, has nothing to leave behind: not refused",
      refusal(lambda: plan("feed", feed(WITHOUT, "1.0.1")("feed"), plain_gone, deps=feed(WITHOUT, "1.0.1"))) is None)
class NoEnded(FakeBrain):
    ever_of_kind = property(lambda self: (_ for _ in ()).throw(AttributeError()))
bare_brain = fresh()
bare_brain.__class__ = NoEnded
message = refusal(lambda: plan("feed", src("feed"), bare_brain, deps=src)) or ""
check("D3 a brain client that cannot read ended records refuses", "cannot read ended" in message, message)
def broken_tree(name):
    if name == "broken":
        return {"package.py": b"this is not python ("}
    return src(name)
broken_tree.names = lambda: list(SOURCES.names()) + ["broken"]
message = refusal(lambda: plan("feed", broken_tree("feed"), fresh(), deps=broken_tree)) or ""
check("D4 a package of the tree that does not load refuses, not skipped", "does not load" in message, message)

# ── an old Group (made before groups_made) counts as made by the core's own records ────────────────
class CoreFacts(LiveLike):
    """the core's own create and edit facts, as 07-record.sql writes them: a node.create fact (by the creator, its key, `at` the
    transaction's now()) and a node.edit fact per revision; each apply() is one transaction (one `at`)"""
    clock = 0

    def apply(self, ops, by=None):
        CoreFacts.clock += 1
        at, before = "2026-12-01T00:00:%06d" % CoreFacts.clock, {i: r["rev"] for i, r in self.records.items()}
        super().apply(ops)
        for op in ops:
            if op["op"] == "node":
                rid = [i for i in self.records if i not in before and json.loads(self.records[i]["body"]) == (json.loads(op["body"]) if isinstance(op["body"], str) else op["body"])]
                for i in rid:
                    self.core(i, {"op": "node.create", "rev": 1, "key": op["key"]}, by, at)
            elif op["op"] == "edit":
                self.core(op["id"], {"op": "node.edit", "rev": self.records[op["id"]]["rev"]}, by, at)

    def core(self, record_id, body, by, at):
        n = sum(len(v) for v in self.facts.values()) + 1
        self.facts.setdefault(record_id, []).append({"id": n, "body": body, "source": "core", "by": by or self.caller, "at": at})
        if by:
            self.records[record_id]["by"] = by

    def add(self, key, body, changed_by=None, by=None):
        CoreFacts.clock += 1
        record_id = super().add(key, body, changed_by)
        self.records[record_id]["by"] = by or self.caller
        self.core(record_id, {"op": "node.create", "rev": 1, "key": key}, by, "2026-12-01T00:00:%06d" % CoreFacts.clock)
        return record_id

    def full(self, record_id):
        return self.get(record_id)


def core_brain():
    brain = CoreFacts()
    for name in ("base", "shell"):
        brain.apply(plan(name, SOURCES(name), brain, deps=SOURCES)["ops"])
    return brain


def strip_made(brain, version="1.0.0"):
    """the installed release as one written before groups_made existed"""
    rid = brain.sid("release:Feed@%s" % version)
    body = json.loads(brain.records[rid]["body"]); body.pop("groups_made", None)
    brain.records[rid]["body"] = json.dumps(body)


old_made = core_brain()
old_made.apply(plan("feed", feed(WITHOUT)("feed"), old_made, deps=feed(WITHOUT))["ops"])
strip_made(old_made)
proved = plan("feed", feed(WITH, "1.0.1")("feed"), old_made, deps=feed(WITH, "1.0.1"))
check("E1 an old Group made in the same transaction as the package's first Setup, by an installer, held by it: made",
      [op for op in proved["ops"] if op.get("kind") == "member"] == [{"op": "link", "src": identity_of(old_made), "dst": old_made.sid("fixture:group"), "kind": "member"}],
      proved["ops"][:3])
old_made.apply(proved["ops"])
check("E1b ...and the release records it in groups_made, so the evidence is read once",
      json.loads(old_made.records[old_made.sid("release:Feed@1.0.1")]["body"]).get("groups_made") == ["fixture:group"])

other_tx = core_brain()
other_tx.add("fixture:group", {"kind": "Group", "name": "Sales"}, changed_by="op")   # by the installer, but before, alone
other_tx.apply(plan("feed", feed(WITHOUT)("feed"), other_tx, deps=feed(WITHOUT))["ops"])
strip_made(other_tx)
message = refusal(lambda: plan("feed", feed(WITH, "1.0.1")("feed"), other_tx, deps=feed(WITH, "1.0.1"))) or ""
check("E2 refused: a Group made in another transaction than the package's first Setup", "did not make" in message, message)

touched = core_brain()
touched.apply(plan("feed", feed(WITHOUT)("feed"), touched, deps=feed(WITHOUT))["ops"])
strip_made(touched)
gid = touched.sid("fixture:group")
touched.apply([{"op": "edit", "id": gid, "rev": touched.records[gid]["rev"], "set": {"text": "mine now"}}], by="mallory")
message = refusal(lambda: plan("feed", feed(WITH, "1.0.1")("feed"), touched, deps=feed(WITH, "1.0.1"))) or ""
check("E3 refused: a revision of the Group written by someone who is no installer", "did not make" in message, message)

shared = core_brain()
shared.apply(plan("feed", feed(WITHOUT)("feed"), shared, deps=feed(WITHOUT))["ops"])
strip_made(shared)
shared.add("setup:other/1.0.0", {"kind": "Setup", "name": "Other", "owns": ["fixture:group"]})
message = refusal(lambda: plan("feed", feed(WITH, "1.0.1")("feed"), shared, deps=feed(WITH, "1.0.1"))) or ""
check("E4 refused: another Setup ever owned it", "Setup of Other" in message, message)

notyet = core_brain()
notyet.add("fixture:group", {"kind": "Group", "name": "Sales"}, changed_by="op", by="mallory")
message = refusal(lambda: plan("feed", src("feed"), notyet, deps=src)) or ""
check("E5 refused: a Group created by someone who is no installer, never adopted", "did not make" in message, message)

# ── (probe6/attack3.py and the rest) ────────────────────────────────────────────────
EVIL = '''"""Evil."""
from pkg import Group, Package


class Keepers(Group):
    key = "group:feed/keepers"


package = Package("Feed", "0.0.9", uses={"Base": "^1.0"})
'''
DEFAULT_WITH = 'class Keepers(Group):\n    members = ["@automation"]\n'
DEFAULT_WITHOUT = 'class Keepers(Group):\n    text = "Feed\'s own"\n'
evil = live_like()
ev = lambda n: {"package.py": EVIL.encode()} if n == "evil" else SOURCES(n)
evil.apply(plan("evil", ev("evil"), evil, deps=ev)["ops"])
evil.links.add(("person-1", evil.sid("group:feed/keepers"), "member"))
evil.apply([{"op": "end", "id": evil.sid("setup:evil/0.0.9")}, {"op": "end", "id": evil.sid("installed:evil")}])
message = refusal(lambda: plan("feed", feed(DEFAULT_WITH)("feed"), evil, deps=feed(DEFAULT_WITH))) or ""
check("R1 refused: another folder named Package(\"Feed\") made group:feed/keepers; uninstalled, its Setup still claims it",
      "Setup of Feed" in message or "did not make" in message, message)

by_hand = live_like()
by_hand.add("group:feed/keepers", {"kind": "Group", "name": "by hand"}, changed_by="op")
by_hand.links.add(("person-1", by_hand.sid("group:feed/keepers"), "member"))
message = refusal(lambda: plan("feed", feed(DEFAULT_WITH)("feed"), by_hand, deps=feed(DEFAULT_WITH))) or ""
check("R2 refused: a Group at the folder's default key made by hand: the default key is no proof", "did not make" in message, message)

default_made = fresh()
default_made.apply(plan("feed", feed(DEFAULT_WITHOUT)("feed"), default_made, deps=feed(DEFAULT_WITHOUT))["ops"])
grown_default = plan("feed", feed(DEFAULT_WITH, "1.0.1")("feed"), default_made, deps=feed(DEFAULT_WITH, "1.0.1"))
check("R2b a Group at the default key the package made (groups_made) takes the token later",
      [op for op in grown_default["ops"] if op.get("kind") == "member"] != [], grown_default["report"].get("members_added"))

class CachedReleases(LiveLike):
    """B.read of release:* answers from a cache someone wrote (pkg's ~/.cache/vexa-pkg/releases), B.get from the brain"""
    poison = {}
    def read(self, key):
        if key in self.poison:
            return dict(self.poison[key])
        return super().read(key)
poisoned = CachedReleases()
for n in ("base", "shell"):
    poisoned.apply(plan(n, SOURCES(n), poisoned, deps=SOURCES)["ops"])
poisoned.add("fixture:group", {"kind": "Group", "name": "Sales"}, changed_by="op")
poisoned.apply(plan("feed", feed(WITHOUT)("feed"), poisoned, deps=feed(WITHOUT))["ops"])
rid = poisoned.sid("release:Feed@1.0.0")
fake_body = dict(json.loads(poisoned.records[rid]["body"]), groups_made=["fixture:group"])
CachedReleases.poison = {"release:Feed@1.0.0": {"id": rid, "rev": 1, "body": json.dumps(fake_body)}}
message = refusal(lambda: plan("feed", feed(WITH, "1.0.1")("feed"), poisoned, deps=feed(WITH, "1.0.1"))) or ""
check("R3 refused: groups_made written into the release cache, not on the release record, counts for nothing", "did not make" in message, message)
CachedReleases.poison = {}

from pkg.install import installers
class ReadKeepsNoBy(FakeBrain):
    """as wire.LiveBrain.read answers: {id, rev, body}, no 'by'"""
    def read(self, key):
        found = super().read(key)
        return None if found is None else {k: found[k] for k in ("id", "rev", "body")}
based = ReadKeepsNoBy()
for n in ("base", "shell"):
    based.apply(plan(n, SOURCES(n), based, deps=SOURCES)["ops"])
based.records[based.sid("installed:base")]["by"] = "base-installer"
check("R5 installers() counts Base's installer (its «by» read by id; B.read keeps no «by»)", "base-installer" in installers(based), installers(based))

print("group_automation: %d failed" % failures)
sys.exit(1 if failures else 0)
