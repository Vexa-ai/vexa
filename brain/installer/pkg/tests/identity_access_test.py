"""python3 installer/pkg/tests/identity_access_test.py · the core's "a Identity record written or retired", judged by the package.

An automation added or renamed rewrites the package identity's "shared" list; the core cannot judge an Identity and says access
unknown, so every such install waited for a security review. pkg.identity_access drops that one item only when every condition the
review set holds, fail closed: each case below breaks one condition and must keep the item.
"""
import copy, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import where  # noqa: F401  (makes `import pkg` work)
from pkg import identity_access as ia
from pkg import hot

ROWS = []
def check(name, ok, detail=""):
    ROWS.append(ok); print(("ok   " if ok else "FAIL ") + name + ("" if ok else "  · %s" % str(detail)[:300]), flush=True)

IDENT, AUTO, COLL, SETUP = "id-identity", "id-auto", "id-coll", "id-setup"
IKEY, AKEY, CKEY, TKEY = "automation-identity:x", "automation:3_scratch/tidy", "collection:3_scratch/notes", "type:ScratchNote"
IDS = {IKEY: IDENT, AKEY: AUTO, CKEY: COLL, TKEY: "id-type", "setup:scratch": SETUP}
OLD_IDENTITY = {"kind": "Identity", "name": "Scratch automations", "automation": "id-anchor", "shared": ["id-old"]}
NEW_IDENTITY = dict(OLD_IDENTITY, shared=["id-old", AUTO])


class Brain:
    def sid(self, key):
        return IDS[key]
    def read(self, key):
        return {"id": IDS[key], "rev": 3, "body": json.dumps(OLD_IDENTITY)} if key == IKEY else None


def automation(**over):
    body = {"kind": "Automation", "name": "tidy", "run_as": IDENT, "scope": COLL, "trigger": {"on": "create", "kind": "ScratchNote"},
            "steps": [{"action": "set_field", "on": "record", "field": "title", "value": "x"},
                      {"step": {"action": "create", "in": COLL, "key": "k", "body": {"kind": "ScratchNote", "title": "t"}}}]}
    body.update(over)
    return body


def case(identity_op="edit", identity=None, auto=None, facts=None, desired_extra=(), retire=()):
    desired = [{"key": IKEY, "body": json.dumps(identity or NEW_IDENTITY)},
               {"key": AKEY, "body": json.dumps(auto or automation())},
               {"key": CKEY, "body": json.dumps({"kind": "Collection", "name": "Notes"})},
               {"key": TKEY, "body": json.dumps({"kind": "Type", "name": "ScratchNote"})}] + list(desired_extra)
    first = {"apply": {"setup": {"key": "setup:scratch", "body": json.dumps({"kind": "Setup"})}, "desired": desired}}
    shown = [{"op": identity_op, "key": IKEY, "id": IDENT, "body": json.dumps(identity or NEW_IDENTITY)},
             {"op": "node", "key": AKEY, "id": AUTO, "body": json.dumps(auto or automation())}]
    f = facts or {"access": {"grants": [], "members": [], "filings": [], "outside": [], "unknown": [ia.IDENTITY_UNKNOWN],
                             "setup_changed_by": []}}
    return ia.judge(first, shown, f, Brain(), list(retire))


ok = case()
check("neutral: only the list changes, steps set_field on record and create of its own kind in its own Collection",
      ok["neutral"], ok)
check("line: each automation with its step actions, names only", ok["automations"] == {AKEY: ["set_field", "create"]}, ok)
check("words: the Identity item drops when neutral", ia.unknown_left([ia.IDENTITY_UNKNOWN], ok) == [])
check("words: another unknown stays beside it", ia.unknown_left([ia.IDENTITY_UNKNOWN, "declarations altered"], ok) == ["declarations altered"])

def kept(name, judged):
    check(name, not judged["neutral"] and ia.unknown_left([ia.IDENTITY_UNKNOWN], judged) == [ia.IDENTITY_UNKNOWN], judged)

kept("1: a new identity keeps the unknown", case(identity_op="node"))
kept("2: a renamed identity keeps it", case(identity=dict(NEW_IDENTITY, name="Other")))
kept("2: another automation anchor keeps it", case(identity=dict(NEW_IDENTITY, automation="id-elsewhere")))
grant = {"access": {"grants": [{"key": AKEY, "node": COLL, "kind": "change", "holder": IDENT}], "members": [], "filings": [],
                    "outside": [], "unknown": [ia.IDENTITY_UNKNOWN], "setup_changed_by": []}}
kept("3: a grant to the identity keeps it", case(facts=grant))
member = copy.deepcopy(grant); member["access"]["grants"] = []; member["access"]["members"] = [{"key": IKEY, "group": "g"}]
kept("3: a membership of the identity keeps it", case(facts=member))
setter = copy.deepcopy(member); setter["access"]["members"] = []; setter["access"]["setup_changed_by"] = [{"setup": SETUP, "holder": "h"}]
kept("3: a changer of the Setup besides the operator keeps it", case(facts=setter))
kept("4: run_as another identity keeps it", case(auto=automation(run_as="id-other")))
kept("6: a scope that is not its own Collection keeps it", case(auto=automation(scope="id-someone-elses")))
kept("6: an account scope keeps it", case(auto=automation(scope={"account": "x"})))
for name, step in [
        ("5: a link step", {"action": "link", "src": "record", "dst": "record", "kind": 120}),
        ("5: an unlink of see", {"action": "unlink", "src": "record", "dst": "record", "kind": "see"}),
        ("5: a grant step", {"action": "grant", "kind": "see", "on": "record", "to": "x"}),
        ("5: a request (a broker call, outward)", {"action": "request", "connection": "c", "call": "x", "on": "record", "args": {}}),
        ("5: an end", {"action": "end", "on": "record"}),
        ("5: write_fact (not on the list)", {"action": "write_fact", "on": "record", "body": {}}),
        ("5: an action it does not know", {"action": "teleport"}),
        ("5: a step it cannot read", "set_field"),
        ("5: set_field on another record", {"action": "set_field", "on": {"copy": "owner"}, "field": "title", "value": 1}),
        ("5: set_field of an owner field", {"action": "set_field", "on": "record", "field": "owner", "value": 1}),
        ("5: set_field of a see field", {"action": "set_field", "on": "record", "field": "see_by", "value": 1}),
        ("5: set_field whose newer guard is an access field", {"action": "set_field", "on": "record", "field": "t", "value": 1,
                                                              "newer": {"field": "group_at", "value": 1}}),
        ("5: create of another package's kind", {"action": "create", "in": COLL, "key": "k", "body": {"kind": "Person"}}),
        ("5: create in a collection it does not ship", {"action": "create", "in": "id-other-coll", "key": "k", "body": {"kind": "ScratchNote"}}),
        ("5: create also_in a collection it does not ship", {"action": "create", "in": COLL, "also_in": "id-x", "key": "k",
                                                            "body": {"kind": "ScratchNote"}}),
        ("5: create in an account", {"action": "create", "in": {"account": "a"}, "key": "k", "body": {"kind": "ScratchNote"}}),
        ("5: create with an access field in its body", {"action": "create", "in": COLL, "key": "k",
                                                       "body": {"kind": "ScratchNote", "members": ["x"]}})]:
    kept(name + " keeps it", case(auto=automation(steps=[step])))
kept("case 1: a create body copying a field of the trigger record keeps it",
     case(auto=automation(steps=[{"action": "create", "in": COLL, "key": "k", "body": {"kind": "ScratchNote", "title": {"copy": "record.title"}}}])))
kept("case 1: a create body with a copy inside a list keeps it",
     case(auto=automation(steps=[{"action": "create", "in": COLL, "key": "k", "body": {"kind": "ScratchNote", "tags": [{"copy": "record.x"}]}}])))
check("case 1: set_field may copy on its own record",
      case(auto=automation(steps=[{"action": "set_field", "on": "record", "field": "title", "value": {"copy": "record.name"}}]))["neutral"])
kept("case 2: a trigger on another package's kind keeps it", case(auto=automation(trigger={"on": "create", "kind": "Person"})))
kept("case 2: no trigger keeps it", case(auto=automation(trigger=None)))
kept("trigger with a grant keeps it", case(auto=automation(trigger={"on": "create", "kind": "ScratchNote", "grant": {"see": "x"}})))
kept("an Identity in the retire list keeps it", case(retire=[{"id": "x", "kind": "Identity"}]))
kept("5: a bad step in on_fail keeps it", case(auto=automation(on_fail=[{"action": "grant", "kind": "see", "on": "record", "to": "x"}])))
kept("1: an automation not of the package keeps it",
     ia.judge({"apply": {"setup": {"key": "setup:scratch", "body": "{}"}, "desired": [{"key": IKEY, "body": json.dumps(NEW_IDENTITY)},
                                                                                     {"key": CKEY, "body": json.dumps({"kind": "Collection"})}]}},
              [{"op": "edit", "key": IKEY, "id": IDENT, "body": json.dumps(NEW_IDENTITY)},
               {"op": "node", "key": AKEY, "id": AUTO, "body": json.dumps(automation())}],
              {"access": {"grants": [], "members": [], "filings": [], "outside": [], "unknown": [ia.IDENTITY_UNKNOWN],
                          "setup_changed_by": []}}, Brain()))

facts = {k: [] for k in hot.APPLY_STOPS}
facts.update(declarations={}, held_ids={}, writers=[], ops=[],
             access={"grants": [], "members": [], "filings": [], "outside": [], "unknown": [ia.IDENTITY_UNKNOWN], "setup_changed_by": []})
check("apply_words: no judgement, the unknown is said as before",
      any("access it cannot tell" in w for w in hot.apply_words(facts)), hot.apply_words(facts))
check("apply_words: judged neutral, nothing is said", hot.apply_words(facts, ok) == [], hot.apply_words(facts, ok))
check("apply_words: judged not neutral, it is said",
      any("access it cannot tell" in w for w in hot.apply_words(facts, case(identity_op="node"))))
facts["access"]["unknown"] = [ia.IDENTITY_UNKNOWN, "link kind 6"]
check("apply_words: neutral, another unknown is still said",
      any("link kind 6" in w and "Identity" not in w for w in hot.apply_words(facts, ok)), hot.apply_words(facts, ok))

print("%d of %d passed" % (sum(ROWS), len(ROWS)))
sys.exit(0 if all(ROWS) else 1)
