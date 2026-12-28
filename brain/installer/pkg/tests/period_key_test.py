"""An Automation's create keyed by its schedule slot (automation.v1 rule 28, 19 Dec 2026): key=period or key=keyed("<text>", period)
compiles to {"period": true[, "prefix": "<text>"}], only under every() of whole minutes, only as a create's key; a schedule with no
for_each may then act (one record per slot). Checked against the core's own checker in this tree."""
import ast, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [os.path.dirname(os.path.dirname(HERE)), HERE]
from pkg.words import automation as A
from pkg.read import Refused

failed = 0
def check(name, ok, *why):
    global failed; failed += not ok; print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else "  " + repr(why)[:300]))

def compiled(trigger, steps):
    src = 'class Auto(Automation):\n    """weekly merge of duplicate people"""\n    scope = Calls\n    trigger = %s\n    steps = %s\n' % (trigger, steps)
    if not trigger.startswith("every("): src += "    interval = 3600\n"      # an event trigger declares its interval
    spec = A.read_automation(ast.parse(src).body[0], "Calls.Auto")
    name = lambda w: "@seed:collection:calls/calls" if w == "Calls" else None
    return A.automation_body(spec, name, "11111111-1111-4111-8111-111111111111")[0]

def refused(trigger, steps):
    try:
        compiled(trigger, steps)
    except Refused as e:
        return str(e)
    return None

WEEK = 'every(604800)'
body = compiled(WEEK, '[do.create(in_=Calls, key=keyed("merge-duplicates", period), body={"kind": "MergeRun"})]')
check("1 keyed(text, period) compiles to period with a prefix", body["steps"][0]["key"] == {"period": True, "prefix": "merge-duplicates"}, body)
check("1b a schedule with no for_each may create keyed by its slot", body["trigger"] == {"every": 604800}, body)
body = compiled('every(3600)', '[do.create(in_=Calls, key=period, body={"kind": "MergeRun"})]')
check("2 key=period alone", body["steps"][0]["key"] == {"period": True}, body)
body = compiled('every(3600)', '[do.create(in_=Calls, key=keyed(period), body={"kind": "MergeRun"})]')
check("2b keyed(period) is the same", body["steps"][0]["key"] == {"period": True}, body)
body = compiled('every(3600, for_each={"kind": "Person"})', '[do.create(in_=Calls, key=keyed("merge", period), body={"kind": "MergeRun"})]')
check("3 under every() with for_each too", body["steps"][0]["key"] == {"period": True, "prefix": "merge"}, body)

STEP = '[do.create(in_=Calls, key=keyed("merge-duplicates", period), body={"kind": "MergeRun"})]'
for n, trigger in (("4", 'create_on(kind="Person")'), ("4b", 'change_on(kind="Person")'), ("4c", 'fact_on(kind="Connection", fact_kind="hook")')):
    why = refused(trigger, STEP)
    check("%s refused under %s: no slot" % (n, trigger.split("(")[0]), why is not None and "every()" in why, why)
why = refused('every(90)', STEP)
check("5 refused under every() of seconds", why is not None and "whole minutes" in why, why)
why = refused('every(3600)', '[do.create(in_=Calls, key="merge", body={"kind": "MergeRun", "week": period})]')
check("6 refused as a value in a body", why is not None and "create's key only" in why, why)
why = refused('every(3600)', '[do.create(in_=Calls, key=keyed("merge:dupes", period), body={"kind": "MergeRun"})]')
check("7 refused: a text with a colon", why is not None and "no colon" in why, why)
why = refused('every(3600)', '[do.create(in_=Calls, key=keyed(copy(record.x), period), body={"kind": "MergeRun"})]')
check("8 refused: keyed's text is a literal", why is not None, why)
why = refused('every(3600)', '[do.create(in_=Calls, key=keyed("a", "b"), body={"kind": "MergeRun"})]')
check("9 keyed without period stays a Tool's", why is not None and "Tool" in why, why)
why = refused('every(3600)', '[do.create(in_=Calls, key="merge", body={"kind": "MergeRun"})]')
check("10 a schedule with no for_each and a create not keyed by its slot is still refused", why is not None and "missed slot" in why, why)

from pkg.words.automation import pattern_refusal
GUARD = {"all": [{"path": "record.x", "op": "exists"}]}
why = pattern_refusal({"trigger": {"every": 3600}, "steps": [{"when": GUARD, "step": {"action": "request", "connection": "c", "call": "x"}}]})
check("11 a schedule with no for_each may hold a guarded request", why is None, why)
why = pattern_refusal({"trigger": {"every": 3600}, "steps": [{"when": GUARD, "step": {"action": "set_field", "field": "a", "value": 1}}]})
check("11b a guarded write on such a schedule is still refused", why is not None and "missed slot" in why, why)

sys.exit(1 if failed else 0)
