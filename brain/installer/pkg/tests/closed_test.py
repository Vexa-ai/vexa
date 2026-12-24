"""A closed Collection: the install is refused while anyone it does not name could read it. python3 installer/pkg/tests/closed_test.py"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from pkg.install import check_closed
from pkg.load import Refused

bad = 0
def check(what, ok):
    global bad
    bad += not ok
    print("ok  " if ok else "FAIL", what)

class Brain:
    caller = "me"
    def __init__(self, records): self.records = records
    def sid(self, key): return "id:" + key
    def get(self, i): return self.records.get(i)

PARTS = {"collections/a.json.seed.json": json.dumps({"key": "a", "change": ["@seed:robot"], "see": [], "closed": {"g": ["me", "mac"]}}).encode()}
def join(by): return {"source": "core", "by": by, "body": {"op": "link.add", "kind": 1, "side": "dst"}}
def world(grants=("me", "g", "id:robot"), joined=("me", "mac"), group=True, **more):
    r = {"id:a": dict({"grants": [{"holder": h, "kind": "see"} for h in grants]}, **more)}
    if group: r["g"] = {"facts": [join(b) for b in joined] + [{"source": "core", "by": "x", "body": {"op": "link.add", "kind": 1, "side": "src"}}]}
    return Brain(r)
def refused(b):
    try: check_closed(PARTS, b)
    except Refused: return True
    return False

check("only those it names: installs", not refused(world()))
check("not made yet: installs", not refused(Brain({})))
check("someone else holds it", refused(world(grants=("me", "g", "stranger"))))
check("everyone holds it", refused(world(grants=("me", "00000000-0000-0000-0000-000000000001"))))
check("a holder this sign-in may not see", refused(world(grants_hidden=["x"])))
check("filed in another collection", refused(world(filed_in=[{"dst": "b"}])))
check("a stranger joined the group", refused(world(joined=("me", "mac", "stranger"))))
check("one added by a member joined the group", refused(world(joined=("me", "mac", "me"))))
check("the group is not to be read", refused(world(group=False)))
check("a group not made yet, holding nothing: installs", not refused(world(grants=("me",), group=False)))
# a holder declared as one Person ({id: []}): the installer may not read a Person, so the core's readable: false stands for it
PP = {"collections/a.json.seed.json": json.dumps({"key": "a", "change": ["@seed:robot"], "see": [], "closed": {"g": ["me", "mac"], "p": []}}).encode()}
def pworld(readable=False, pnode=None, holds=True, grants=("me", "g", "id:robot"), **kw):
    b = world(grants=grants, **kw)
    if holds: b.records["id:a"]["grants"].append(dict({"holder": "p", "kind": "change"}, **({} if readable is None else {"readable": readable})))
    if pnode is not None: b.records["p"] = pnode
    return b
def prefused(b):
    try: check_closed(PP, b)
    except Refused: return True
    return False
check("a person holder the core marks unreadable: installs", not prefused(pworld()))
check("a person holder named but not holding: installs", not prefused(pworld(holds=False)))
check("a person holder unreadable with no word from the core (no readable field): refused", prefused(pworld(readable=None)))
check("a person holder marked readable yet not to be read: refused", prefused(pworld(readable=True)))
check("a person holder that reads, with no member: installs", not prefused(pworld(readable=True, pnode={"facts": []})))
check("a 'person' holder that is a group with a member: refused", prefused(pworld(readable=True, pnode={"facts": [join("x")]})))
check("a person holder beside a stranger: still refused", prefused(pworld(grants=("me", "g", "id:robot", "stranger"))))
check("the groups beside it are still checked: a stranger joined g", prefused(pworld(joined=("me", "mac", "stranger"))))
sys.exit(1 if bad else 0)
