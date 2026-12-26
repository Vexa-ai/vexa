"""Automation.v1 rule 28: a create keyed by {period} gets the start of its schedule slot, read
from the work item and not the clock, in one fixed form; the checker accepts it only as a create's key under every() of whole
minutes. Run: python3 core/tests/api/language/test_period_key.py (shared/checks/check runs it)."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.language import check
from core.api.language import values
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import datetime, os, re, sys

bad = n = 0


def want(name, got, exp):
    global bad, n
    n += 1
    if got != exp: bad += 1; print("  RED %s: got %r, want %r" % (name, got, exp))


UTC = datetime.timezone.utc
MON = int(datetime.datetime(2026, 12, 21, tzinfo=UTC).timestamp())   # Monday 21 Dec 2026, 00:00Z


def item(e, slot, tail="", **more):
    """the work item schedules() queues: trigger every/<e>/<slot>[tail], input {slot, at: slot * e}"""
    return {"trigger": "every/%d/%d%s" % (e, slot, tail), "input": dict({"slot": slot, "at": slot * e}, **more)}


def run(ib, clock):
    return values.key_value({"period": True, "prefix": "merge-duplicates"}, {"item_body": ib, "_clock": clock})


# the fixed form: UTC, to the minute, with and without the prefix
day = MON // 86400
want("form, alone", values.key_value({"period": True}, {"item_body": item(86400, day)}), (True, "2026-12-21T00:00Z"))
want("form, with prefix", run(item(86400, day), MON + 5), (True, "merge-duplicates:2026-12-21T00:00Z"))
ok, k = values.key_value({"period": True}, {"item_body": item(3600, MON // 3600 + 13)})
want("form, an hourly slot", (ok, k), (True, "2026-12-21T13:00Z"))
want("form, its pattern", bool(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}Z", k)), True)
week = MON // 604800                                                    # weekly slots start on Thursdays (1 Jan 1970 was one)
want("a weekly slot starts on its Thursday", run(item(604800, week), MON), (True, "merge-duplicates:2026-12-17T00:00Z"))

# the same slot twice: the same key, whatever the clock says
want("same slot, two runs", run(item(604800, week), MON), run(item(604800, week), MON + 3600))
# a late run (claimed after the next slot began) keeps its own slot's key
want("a late run keeps its slot", run(item(604800, week), MON + 604800 * 2), (True, "merge-duplicates:2026-12-17T00:00Z"))
want("the next slot is another key", run(item(604800, week + 1), MON)[1] != run(item(604800, week), MON)[1], True)
# a retry item of the slot and a for_each item of the slot: the same key
want("a retry of the slot", run(item(604800, week, "/retry/12345"), MON), run(item(604800, week), MON))
want("a for_each item of the slot", run(item(604800, week, "/0b1d6c2e-0000-4000-8000-000000000001", node="x"), MON), run(item(604800, week), MON))

# not a slot, or fields that disagree: no key (the worker refuses the step, writes nothing)
want("an event item", run({"trigger": "create/abc", "input": {"node": "x"}}, MON), (False, None))
want("no item", values.key_value({"period": True}, {}), (False, None))
want("slot disagrees", run({"trigger": "every/3600/10", "input": {"slot": 11, "at": 11 * 3600}}, MON), (False, None))
want("at disagrees", run({"trigger": "every/3600/10", "input": {"slot": 10, "at": 10 * 3600 + 1}}, MON), (False, None))
want("every of seconds", run(item(90, 1000), MON), (False, None))

# the checker: only a create's key, only under every() of whole minutes
RUN_AS = "11111111-1111-4111-8111-111111111111"


def auto(trigger, steps):
    return {"kind": "Automation", "name": "weekly merge", "run_as": RUN_AS, "scope": "@seed:calls", "trigger": trigger, "steps": steps}


def create(key, body=None):
    return {"action": "create", "in": "@seed:calls", "key": key, "body": body or {"kind": "MergeRun"}}


P = {"period": True, "prefix": "merge-duplicates"}
want("every, a create keyed by period", check.check_automation(auto({"every": 604800}, [create(P)])), None)
want("every, period alone", check.check_automation(auto({"every": 60}, [create({"period": True})])), None)
want("every with for_each", check.check_automation(auto({"every": 3600, "for_each": {"kind": "Person"}}, [create(P)])), None)
want("every, in on_fail", check.check_automation(dict(auto({"every": 3600}, [create("x")]), on_fail=[create(P)])), None)
for name, b in (
        ("a create trigger", auto({"on": "create", "kind": "Person"}, [create(P)])),
        ("a fact trigger", auto({"on": "fact", "kind": "Connection", "fact_kind": "hook"}, [create(P)])),
        ("a change trigger, in on_fail", dict(auto({"on": "change", "kind": "Person"}, [create("x")]), on_fail=[create(P)])),
        ("every 90 s", auto({"every": 90}, [create(P)])),
        ("in a body", auto({"every": 3600}, [create("x", {"kind": "MergeRun", "week": {"period": True}})])),
        ("in a set_field value", auto({"every": 3600}, [{"action": "set_field", "on": "@seed:calls", "field": "week", "value": {"period": True}}])),
        ("as a keyed target's key", auto({"every": 3600}, [create({"key": {"period": True}, "space": "@seed:g", "prefix": "m"})])),
        ("a prefix with a colon", auto({"every": 3600}, [create({"period": True, "prefix": "a:b"})])),
        ("period false", auto({"every": 3600}, [create({"period": False})])),
        ("period with another key", auto({"every": 3600}, [create({"period": True, "space": "x"})]))):
    want("refused: " + name, check.check_automation(b) is not None, True)

print("period key: %d checked, %d red" % (n, bad))
sys.exit(1 if bad else 0)
