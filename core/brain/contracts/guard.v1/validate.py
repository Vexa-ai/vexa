#!/usr/bin/env python3
"""guard.v1 checks.
  python3 validate.py              schema: default.json is a Guard record; every door it names is in routes.json; enforce names only known doors
  python3 validate.py --tables     and routes.json equals the ids derived from brain-api's own tables (imports core/api/server.py)
  python3 validate.py --write      rewrite routes.json from the tables"""
import json, os, sys
from jsonschema import Draft202012Validator
H = os.path.dirname(os.path.abspath(__file__))
S = json.load(open(os.path.join(H, "guard.schema.json"))); Draft202012Validator.check_schema(S)
bad = 0
def out(ok, what):
    global bad; print(("  ok  " if ok else "  BAD ") + what); bad += (not ok)

def ids_from_tables():
    sys.path.insert(0, os.path.join(H, "..", "..", "core", "api"))
    import server
    ids = []
    for pre, table in (("h", server.ROUTES), ("w", server.WROUTES), ("c", server.CROUTES)):
        for e in table:
            if e.match == "exact" and len(e.paths) > 1:
                ids += ["%s:%s:%s" % (pre, e.run, p) for p in e.paths]
            else:
                ids.append("%s:%s" % (pre, e.run))
    ids.append("root")
    ids += ["v1:" + d.name for d in server.V1]
    return sorted(set(ids))

a = sys.argv[1:]
if "--write" in a:
    json.dump(ids_from_tables(), open(os.path.join(H, "routes.json"), "w"), indent=1); open(os.path.join(H, "routes.json"), "a").write("\n")
R = json.load(open(os.path.join(H, "routes.json")))
D = json.load(open(os.path.join(H, "default.json")))
errs = [e.message for e in Draft202012Validator(S).iter_errors(D)]
out(not errs, "default.json is a Guard record " + "; ".join(errs))
unknown = sorted(set(D.get("doors", {})) - set(R))
out(not unknown, "every door in default.json is a known id: %s" % (unknown or "yes"))
out(not (set(D.get("enforce", [])) - set(R)), "enforce names only known ids")
out(D.get("mode") == "shadow" and D.get("ip") == "hint", "the default record is shadow, and the client ip is a hint")
for bad_rec, why in (({**D, "mode": "on"}, "an unknown mode"), ({**D, "extra": 1}, "an unknown key"),
                     ({**D, "global": {**D["global"], "hits": 0}}, "a zero cap")):
    out(any(True for _ in Draft202012Validator(S).iter_errors(bad_rec)), "the schema refuses " + why)
if "--tables" in a:
    t = ids_from_tables()
    out(t == R, "routes.json = the ids from brain-api's tables, both ways: %s" % (sorted(set(t) ^ set(R)) or "equal"))
print("guard.v1: " + ("%d FAILED" % bad if bad else "every check passes")); sys.exit(1 if bad else 0)
