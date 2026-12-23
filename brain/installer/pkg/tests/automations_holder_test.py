"""check_automations names a missing holder by key: a scope or identity no record holds and the install makes none is refused
with the automation, the key and its id, never a bare 404; an identity this install makes is counted as present"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from pkg.install import check_automations, Refused
from pkg.wire import key_id

CALLER = "00000000-0000-4000-8000-000000000001"
fails = []


class B:
    caller = CALLER

    def __init__(self, records):
        self.records = records

    def sid(self, key):
        return key_id(CALLER, key)

    def get(self, i):
        return self.records.get(i)

    def groups_of(self, i):
        if i not in self.records:
            raise RuntimeError("404")            # what the live walk does on a missing record
        return []


def auto(scope, run_as):
    return {"automations/a.json": json.dumps({"name": "a", "scope": scope, "run_as": run_as, "trigger": {"every": 60}, "steps": []})}


def check(name, ok, why=""):
    print(("ok   " if ok else "FAIL ") + name, why)
    ok or fails.append(name)


def refused(parts, b):
    try:
        check_automations(parts, b)
    except Refused as e:
        return str(e)
    except Exception as e:
        return "CRASH %r" % e
    return None


ident = "@identity:x:pkg"
ident_id = key_id(CALLER, "automation-identity:" + key_id(CALLER, "x:pkg"))
scope_id = key_id(CALLER, "collection:things")
seed_ident = {"automations/id.seed.json": json.dumps({"key": "automation-identity:@seed:x:pkg"})}

why = refused(auto("@seed:collection:things", ident), B({}))
check("a missing scope is named by its key and id", why and "@seed:collection:things" in why and scope_id in why and "CRASH" not in why, why)
why = refused(auto("@seed:collection:things", ident), B({scope_id: {"grants": []}}))
check("a missing identity is named by its key and id", why and ident in why and ident_id in why and "CRASH" not in why, why)
why = refused(dict(auto("@seed:collection:things", ident), **seed_ident), B({scope_id: {"grants": [{"holder": ident_id, "kind": "change"}]}}))
check("an identity this install makes is present: its grant counts, no walk", why is None, why)
why = refused(dict(auto("@seed:collection:things", ident), **seed_ident), B({scope_id: {"grants": []}}))
check("an identity this install makes, with no right, is refused by name", why and "may not change" in why and ident in why, why)
print("all passed" if not fails else "%d FAILED" % len(fails)); sys.exit(1 if fails else 0)
