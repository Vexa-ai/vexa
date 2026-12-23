"""holds_change_test.py · the install's "could never write there" check reads change as the core does: a grant the identity holds,
or one a Group it is a member of holds (one hop). The connectors identity writes its Collections through the connectors Group, so
Calendar (which adopts that identity) was refused at plan though every one of its automations writes there today.
Run from brain/: python3 installer/pkg/tests/holds_change_test.py"""
import json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import where  # noqa: F401  (puts brain/ on the path)
from fake import FakeBrain
from pkg.install import holds_change, missing_grant_ops

fails = []


def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok: fails.append(name)


B = FakeBrain()
scope = B.add("c:scope", {"kind": "Collection"})
group = B.add("c:group", {"kind": "Group"})
ident = B.add("c:ident", {"kind": "Identity"})
other = B.add("c:other", {"kind": "Identity"})
B.links.add((group, scope, "change"))
B.links.add((ident, group, "member"))

check("a member of a Group that holds change may change the scope", holds_change(B, scope, ident))
check("an identity in no such Group may not", not holds_change(B, scope, other))
B.links.add((other, scope, "change"))
check("a change grant it holds itself still counts", holds_change(B, scope, other))
B.links.add((group, scope, "see")); B.links.discard((group, scope, "change"))
check("a Group that only sees the scope gives no change", not holds_change(B, scope, ident))
check("a missing scope is never held", not holds_change(B, "nope", ident))

# an adopted record: a change grant its seed names is missing only when its holder has no change there, itself or through a Group
B.links.add((group, scope, "change"))
B.sid = lambda key: {"ident": ident, "other": other}[key]
B.caller = "c:installer"
record = {"id": scope, "grants": [{"holder": group, "kind": "change"}]}
check("a change the identity has through its Group is not written again (the installer may not be able to)",
      missing_grant_ops({"change": ["@seed:ident"], "see": []}, record, B) == [])
B.links.discard((other, scope, "change"))
check("a change it has no way to is still written", missing_grant_ops({"change": ["@seed:other"], "see": []}, record, B)
      == [{"op": "link", "src": other, "dst": scope, "kind": "change"}])
# an ended grant gives nothing: a Group's change that has ended neither counts as held nor skips the direct grant
ended = {"id": scope, "grants": [{"holder": group, "kind": "change", "until": "2026-12-12T21:10:25Z"}]}
B.get = lambda record_id: ended if record_id == scope else None
check("a Group's ended change is not held", not holds_change(B, scope, ident))
check("so the direct change is still written", missing_grant_ops({"change": ["@seed:ident"], "see": []}, ended, B)
      == [{"op": "link", "src": ident, "dst": scope, "kind": "change"}])
# a holder the installer may not read (the broker's identity): its Groups cannot be walked, so nothing is held through one and
# the direct change is planned; any other refusal of the walk still stops the plan
from pkg.wire import Refused as WireRefused
B.get = lambda record_id: {"id": scope, "grants": [{"holder": group, "kind": "change"}]} if record_id == scope else None
def unseen(record_id):
    raise WireRefused(json.dumps({"status": 404, "error": "not found", "id": record_id}))
B.groups_of = unseen
check("a holder the installer may not read holds nothing through a Group", not holds_change(B, scope, ident))
check("so its direct change is planned", missing_grant_ops({"change": ["@seed:ident"], "see": []}, B.get(scope), B)
      == [{"op": "link", "src": ident, "dst": scope, "kind": "change"}])
def down(record_id):
    raise WireRefused(json.dumps({"status": 503, "error": "unavailable"}))
B.groups_of = down
try:
    holds_change(B, scope, ident); stopped = False
except WireRefused:
    stopped = True
check("any other refusal of the walk stops the plan", stopped)

print("holds_change: %d failed" % len(fails) if fails else "holds_change: all ok")
sys.exit(1 if fails else 0)
