"""python3 pkg/tests/practice_stale_test.py · Jobs 1.3: a stale steer_job, keep_rule or
turn_off_rule writes nothing. The compiled tool's steps are run as the core runs a batch: in one transaction, an edit refused
(409) for a rev that is not the record's, or a version patch whose old text is not there once, and then nothing of it is kept."""
import copy, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from pkg.corepath import packages_root  # noqa: E402
BRAIN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from pkg.compiler import compile_package
from pkg.disk import from_disk

failures = 0
def check(name, ok, why=""):
    global failures
    failures += not ok
    print(("ok  " if ok else "FAIL"), name, "" if ok else why)

def tools():
    out, found = compile_package(from_disk(packages_root()), "jobs"), {}
    def walk(o):
        if isinstance(o, dict):
            if "calls" in o and "name" in o: found[o["name"]] = o["calls"]
            for v in o.values(): walk(v)
        elif isinstance(o, (list, tuple)):
            for v in o: walk(v)
        elif isinstance(o, (str, bytes)) and o[:1] in ("{", b"{"):
            try: walk(json.loads(o))
            except ValueError: pass
    walk(out)
    return found

def fill(o, args):
    if isinstance(o, dict): return args[o["$in"]] if set(o) == {"$in"} else {k: fill(v, args) for k, v in o.items()}
    if isinstance(o, list): return [fill(v, args) for v in o]
    return o

class Refused(Exception): pass

def batch(state, calls):
    """the core's batch: all or nothing"""
    s = copy.deepcopy(state)
    for c in calls:
        if c["op"] == "edit":
            r = s["nodes"][c["id"]]
            if c.get("rev") != r["rev"]: raise Refused("stale rev")
            b = r["body"]
            for e in c.get("patch", []):
                f = e["path"][0]
                if "old" in e:
                    if str(b.get(f, "")).count(e["old"]) != 1: raise Refused("old not there once")
                    b[f] = b[f].replace(e["old"], e["new"], 1)
                elif "is" in e:                             # the core's exact equality (server.py apply_entry)
                    if f not in b or json.dumps(b[f], sort_keys=True) != json.dumps(e["is"], sort_keys=True): raise Refused("not that value")
                else: b[f] = e["set"]
            b.update(c.get("set", {})); r["rev"] += 1
        elif c["op"] == "node": s["nodes"]["new-" + c["as"]] = {"rev": 1, "body": c["body"]}
        elif c["op"] == "link": s["links"].append((c["src"], c["dst"], c["kind"]))
        elif c["op"] == "fact": s["facts"].append((c["node"], c["body"]))
    state.clear(); state.update(s)

T = tools()
check("steer_job, keep_rule, turn_off_rule, edit_rule, teach_job and set_base compile", all(t in T for t in ["steer_job", "keep_rule", "turn_off_rule", "edit_rule", "teach_job", "set_base"]), sorted(T))
for name in ["steer_job", "teach_job", "keep_rule", "turn_off_rule", "edit_rule", "set_base"]:
    check(name + " checks the practice's rev", any(c["op"] == "edit" and c["id"] == {"$in": "practice"} and c.get("rev") in ({"$in": "rev"}, {"$in": "practice_rev"}) for c in T[name]))

def world(version, rev):
    return {"nodes": {"P": {"rev": rev, "body": {"kind": "JobPractice", "job": "Recap this call", "version": version}}}, "links": [], "facts": []}

args = {"practice": "P", "text": "Skip small talk", "why": "said so", "version": "v5", "next": "v6", "rev": 7}
w = world("v5", 7); batch(w, fill(T["steer_job"], args))
check("a fresh steer_job: v5 → v6, one rule, one changed fact", w["nodes"]["P"]["body"]["version"] == "v6" and len(w["facts"]) == 1 and "new-r" in w["nodes"], w)

for label, st, a in [("stale rev (read at 7, now 8)", world("v6", 8), args),
                     ("stale version text (v1 read, now v10) with an old rev", world("v10", 12), dict(args, version="v1", next="v2", rev=3)),
                     ("v1 read, now v12, at the current rev (v1 is inside v12)", world("v12", 7), dict(args, version="v1", next="v2"))]:
    before = copy.deepcopy(st)
    try: batch(st, fill(T["steer_job"], a)); ok = False
    except Refused: ok = st == before
    check("a stale steer_job writes nothing: " + label, ok, st)

# keep_rule edits the rule and the practice, each at its own rev (11 Dec: one rev for both refused every call whose revs differed)
def two():
    w = world("v5", 7); w["nodes"]["R"] = {"rev": 2, "body": {"kind": "JobRule", "state": "proposed"}}
    return w
kept = {"rule": "R", "practice": "P", "text": "Skip small talk", "why": "said so", "version": "v5", "next": "v6", "rule_rev": 2, "practice_rev": 7}
w = two(); batch(w, fill(T["keep_rule"], kept))
check("keep_rule at two different revs: the rule in use, the practice one on", w["nodes"]["R"]["body"]["state"] == "in_use" and w["nodes"]["P"]["body"]["version"] == "v6", w)
for stale in ("rule_rev", "practice_rev"):
    w = two(); before = copy.deepcopy(w)
    try: batch(w, fill(T["keep_rule"], dict(kept, **{stale: 1}))); ok = False
    except Refused: ok = w == before
    check("keep_rule with a stale %s writes nothing" % stale, ok, w)

# the core keeps the practice the person's (Core step 57 on R2's lease): claim takes a lease, release/finish/fail end it, and
# Jobs declares the guards; a Move's lease is only take or end
J = compile_package(from_disk(packages_root()), "jobs")
lease = {n: json.loads(J["tools/%s.json" % n]).get("lease") for n in ("claim_agent_job", "release_agent_job", "finish_agent_job", "fail_agent_job", "propose_rule", "followed")}
check("claim takes a lease; release, finish and fail end it; propose_rule and followed take none",
      lease == {"claim_agent_job": "take", "release_agent_job": "end", "finish_agent_job": "end", "fail_agent_job": "end", "propose_rule": None, "followed": None}, lease)
check("the lease-take tool starts with an edit (R2: the record it edits is the lease)", json.loads(J["tools/claim_agent_job.json"])["calls"][0]["op"] == "edit")
decl = {json.loads(v)["key"]: json.loads(v)["value"] for k, v in J.items() if k.startswith("declarations/") and not k.endswith(".seed.json")}
check("Jobs declares the guards: in_use rules and every practice", decl.get("lease.guard:JobRule") == {"allow": {"state": "proposed"}} and decl.get("lease.guard:JobPractice") == {}, decl)
import ast
from pkg.flows import read_move
from pkg.load import Refused as LoadRefused
try: read_move(ast.parse('Move(frm="a", to="b", lease="keep")').body[0].value, "test"); bad = False
except Exception as e: bad = "take" in str(e)
check("a lease other than take or end is refused", bad)

print("%d failed" % failures); sys.exit(1 if failures else 0)
