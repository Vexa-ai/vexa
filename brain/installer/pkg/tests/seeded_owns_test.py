"""python3 installer/pkg/tests/seeded_owns_test.py · a once-seeded record's owned fields (Seeded owns): a later install that
changed them writes them as the package's new default, one version on; nothing else of the record moves, and an unchanged
default writes nothing. a practice of the example Calls owns its base."""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import FULL as PACKAGES, SAMPLES
from pkg.disk import from_disk
from pkg.compiler import compile_package
from pkg.install import put

fails = []
def check(name, ok, why=""):
    print(("ok  " if ok else "FAIL"), name, "" if ok else why)
    if not ok: fails.append(name)

class B:
    caller = "op"
    def __init__(self, body): self.rec = {"id": "p1", "rev": 4, "body": json.dumps(body)}
    def read(self, key): return dict(self.rec)
    def get(self, i): return dict(self.rec, grants=[], links=[], facts=[])
    def sid(self, key): return "p1"

def run(old, new, seed):
    rep = {"created": [], "changed": [], "unchanged": []}
    return put("record:x", json.dumps(new), seed, B(old), rep, release="Mail@0.3.1"), rep

old = {"kind": "JobPractice", "job": "Triage my inbox", "base": "old text", "version": "v5", "last_change": "a rule"}
new = {"kind": "JobPractice", "job": "Triage my inbox", "base": "new text", "version": "v1", "last_change": "Vexa's default"}
ops, rep = run(old, new, {"once": True, "owns": ["base"]})
check("a changed owned field is written as the new default, one version on from the record's own, the rest kept",
      ops[0] == {"op": "edit", "id": "p1", "rev": 4, "set": {"base": "new text", "version": "v6", "last_change": "Vexa updated the default"}}
      and rep.get("default_updated") == ["record:x"], ops)
check("and a changed fact names the release, as set_base writes it",
      ops[1]["op"] == "fact" and ops[1]["body"] == {"kind": "changed", "what": "Vexa updated the default", "why": "Mail@0.3.1", "where": "Vexa", "version": "v6"}, ops)
ops, rep = run(old, dict(new, base="old text"), {"once": True, "owns": ["base"]})
check("an unchanged owned field writes nothing", ops == [] and rep["unchanged"] == ["record:x"], ops)
ops, rep = run(old, new, {"once": True})
check("once without owns stays the person's: nothing written", ops == [] and rep["unchanged"] == ["record:x"], ops)

tree = from_disk(PACKAGES, SAMPLES)
seed = json.loads(compile_package(tree, "calls")["records/recap-practice.json.seed.json"])
check("a practice of the example Calls is once and owns its base", seed.get("once") is True and seed.get("owns") == ["base"], seed)

from pkg.load import Refused
src = open(os.path.join(PACKAGES, "2_calls", "package.py")).read()
def bad(old_, new_):
    def f(d):
        x = tree(d)
        return dict(x, **{"package.py": src.replace(old_, new_, 1).encode()}) if d == "calls" else x
    try: compile_package(f, "calls"); return None
    except Refused as e: return str(e)
check("owns names fields of the body only", "owns =" in (bad('owns = ["base"]', 'owns = ["nope"]') or ""))
check("owns only with once", "owns =" in (bad('    once = True\n    owns', '    owns') or ""))
sys.exit(1 if fails else 0)
