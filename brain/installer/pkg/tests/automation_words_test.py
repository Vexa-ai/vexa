"""python3 installer/pkg/tests/automation_words_test.py · what an Automation's words compile to, and what is refused.

An interval derives from every(N) and an explicit one wins; a trigger that says nothing of how often needs one. A scope is a
Collection or each person's own account. any_of is one rule with alternatives, compiled to one automation per set."""
import ast
import sys

import where  # noqa: F401  (makes `import pkg` work)
from pkg.read import Refused
from pkg.words import automation as A

fails = []


def check(name, ok, got=None):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else "  got %r" % (got,)))
    if not ok:
        fails.append(name)


EVERY = 'every(3600, for_each={"kind": "Item"})'


def spec(trigger=EVERY, interval=None, scope="SupportRecords", doc="a test automation", any_of=None):
    src = ('class Auto(Automation):\n    """%s"""\n    scope = %s\n    trigger = %s\n'
           '    steps = [do.create(in_=SupportRecords, key={"copy": "node"}, body={"kind": "Seen"})]\n' % (doc, scope, trigger))
    src += "    interval = %s\n" % interval if interval is not None else ""
    src += "    any_of = %s\n" % any_of if any_of is not None else ""
    return A.read_automation(ast.parse(src).body[0], "Test.Auto")


def compiled(**words):
    name = lambda word: "@seed:collection:support/support-records" if word == "SupportRecords" else None
    return A.automation_body(spec(**words), name, "@identity:automations:support")


def refusal(make, **words):
    try:
        make(**words)
    except Refused as error:
        return str(error)
    return None


# the interval: what health expects of it
body, interval = compiled()
check("every(N) with no interval runs in N seconds", interval == 3600, interval)
check("the body carries no interval: automation.v1 has no field for it", "interval" not in body, body)
check("an explicit interval wins over the trigger's seconds", compiled(trigger=EVERY.replace("3600", "86400"), interval=172800)[1] == 172800)
for trigger in ('create_on(kind="Ticket")', 'change_on(kind="Ticket")', 'fact_on(kind="Ticket", fact_kind="hook")'):
    word = trigger.split("(")[0]
    check("%s with no interval is refused, saying how to give one" % word, "interval = <seconds>" in (refusal(spec, trigger=trigger) or ""))
    check("%s with an interval keeps it" % word, compiled(trigger=trigger, interval=86400)[1] == 86400)
check("an interval from every() is held to 60 seconds .. 366 days", "60 to 366 days" in (refusal(spec, trigger="every(30)") or ""))
check("so is an explicit one", "60 to 366 days" in (refusal(spec, interval=30) or ""))

# the scope: a collection, or each person's own account
check("an account scope compiles as written", compiled(scope='{"account": "tickets"}')[0]["scope"] == {"account": "tickets"})
check("a collection scope is the collection's id", compiled()[0]["scope"] == "@seed:collection:support/support-records")
check("an account scope names one account key and nothing else",
      refusal(compiled, scope='{"account": "Bad Key"}') is not None and refusal(compiled, scope='{"account": "t", "x": 1}') is not None)

# any_of: one rule, several guarded sets
GUARD = 'do.require(on="record", field="%s", value=1)'
TWO = '{"": [%s], "On": [%s]}' % (GUARD % "x", GUARD % "y")
sets = A.alternatives(spec(any_of=TWO))
check("any_of gives one automation per set: at the class, and at the class with the suffix", sorted(sets) == ["Auto", "AutoOn"], sorted(sets))
check("a set's guard comes before the rule's steps", [len(s.lines["steps"].elts) for s in sets.values()] == [2, 2])
for bad, why in (('{"On": [%s]}' % GUARD % "x", "no set at the class itself"),
                 ('{"": [do.set_field(on="record", field="x", value=1)]}', "a set that writes"),
                 ('{"": [%s], "on": [%s]}' % (GUARD % "x", GUARD % "y"), "a suffix not CamelCase")):
    check("any_of refuses " + why, refusal(lambda: A.alternatives(spec(any_of=bad))) is not None)
named = A.alternatives(spec(doc="Sends the weekly digest", any_of='{"": [%s], "Admins": [%s]}' % (GUARD % "x", GUARD % "y")))
check("a set's name that fits keeps every word", named["AutoAdmins"].doc == "Sends the weekly digest · Admins", named["AutoAdmins"].doc)
long = A.alternatives(spec(doc=("word " * 30).strip(), any_of=TWO))["AutoOn"].doc
check("a set's name that does not fit is cut at a word", len(long) <= 120 and long.endswith("word · On"), long)

print("automation words: %s" % ("%d failed" % len(fails) if fails else "all passed"))
sys.exit(1 if fails else 0)
