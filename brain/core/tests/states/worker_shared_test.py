"""worker_shared_test.py · one identity for the automations that do one piece of work together (30 Nov 2026): Worker.shared says yes only
for the operator's own identity node of another automation that lists this one, at the key derived for that automation.

  python3 core/tests/states/worker_shared_test.py"""
import json, os, sys, types

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "core", "api"))
import seedkeys
import worker as W
import json as _json, limits as LM   # the seeded Limits record (stand-seed/product/operator/limits.json): the values the core had in code
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "installer"))); from pkg.corepath import seed_root   # noqa: E402 (brain/; PKG_SEED: the stand seed)
W.LIMS, W.CEILS, _ = LM.check(_json.load(open(os.path.join(seed_root(), "product", "operator", "limits.json"))))

OP = "4f889674-9e85-4813-800b-e1ee54a3aa36"; OTHER = "5f889674-9e85-4813-800b-e1ee54a3aa37"
def u(i): return "%08x-0000-4000-8000-%012x" % (i, i)
FIRST, SECOND, THIRD = u(0xA1), u(0xA2), u(0xA3)
ME = seedkeys.key_id(OP, "automation-identity:%s" % FIRST)
OK = [0]; BAD = []
def check(name, c, got=None):
    if c: OK[0] += 1
    else: BAD.append("%s: %s" % (name, json.dumps(got, default=str)[:300]))

NODES = {}
W.S = types.SimpleNamespace(seedkeys=seedkeys)
W.read = lambda who, nid: NODES.get(nid)
w = W.Worker.__new__(W.Worker); w.op = OP


def put(nid, body, by=OP): NODES[nid] = {"id": nid, "body": json.dumps(body), "by": by}


put(ME, {"kind": "Identity", "automation": FIRST, "shared": [SECOND]})
check("listed: shared", w.shared(SECOND, ME) is True)
check("not listed: not shared", w.shared(THIRD, ME) is False)
check("no node: not shared", w.shared(SECOND, u(0x99)) is False)
put(ME, {"kind": "Identity", "automation": FIRST})
check("no list: not shared", w.shared(SECOND, ME) is False)
put(ME, {"kind": "Identity", "automation": FIRST, "shared": "x"})
check("a list that is no list: not shared", w.shared(SECOND, ME) is False)
put(ME, {"kind": "Identity", "automation": FIRST, "shared": [SECOND]}, by=OTHER)
check("written by another than the operator: not shared", w.shared(SECOND, ME) is False)
put(ME, {"kind": "Identity", "automation": THIRD, "shared": [SECOND]})
check("the node is not at its first automation's key: not shared", w.shared(SECOND, ME) is False)
put(ME, {"kind": "Group", "automation": FIRST, "shared": [SECOND]})
check("not an Identity: not shared", w.shared(SECOND, ME) is False)
put(ME, {"kind": "Identity", "automation": "x", "shared": [SECOND]})
check("an automation that is no id: not shared", w.shared(SECOND, ME) is False)
src = open(os.path.join(ROOT, "core", "api", "worker.py")).read()
check("the guard never lets a sealed automation share", 'if body_of(a)["run_as"] != identity_of(s.op, aid) and (sealed or not s.shared(' in src)
print("worker shared: %d checked, %d wrong" % (OK[0] + len(BAD), len(BAD)))
for b in BAD: print("  WRONG", b)
sys.exit(1 if BAD else 0)
