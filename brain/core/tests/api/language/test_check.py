"""The code agrees with the sealed contracts: every golden of automation.v1, mapping.v1 and broker.v1 gets
the same verdict from automations.check as it names (and as shared/checks/gates/contractgoldens gets from the schema).
The Limits record bounds every automation; a cause and an own-person slot are the checker's alone. Run: python3 core/tests/api/language/test_check.py <the seeded Limits record> (shared/checks/check runs it)."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.language import check
from core.api.language import automation_limits
from core.api.language import clock as language_clock
from core.api.language import convert
from core.api.language import forms
from core.api.language import mapping
from core.api.language import paths
from core.api.language import pipeline
from core.api.language import totals
from core.api.language import values
from core.api.language import when
from core.api.limits import limits
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import glob, json, os, sys

ROOT = os.path.join(BRAIN, "shared", "contracts")
bad = n = 0
for g in sorted(glob.glob(os.path.join(ROOT, "*.v1", "golden", "*.json"))):
    d = json.load(open(g))
    if "verdict" not in d or d["schema"] not in check.CHECKS: continue     # connection: the broker's, not the core's
    n += 1; why = check.check(d["schema"], d["value"])
    if (why is None) != (d["verdict"] == "accept"):
        bad += 1; print("  RED %s: golden says %s, code says %s" % (os.path.relpath(g, ROOT), d["verdict"], why or "accept"))
ctx = {"record": {"stage": "Queued", "n": 3, "tags": ["a"], "who": {"name": "Ana"}}, "prev": {"stage": "Proposed"}, "fact": None}
for v, want in (({"copy": "record.who.name"}, (True, "Ana")), ({"copy": "record.nope"}, (False, None)), ("lit", (True, "lit")),
                ({"copy": "cursor"}, (False, None))):
    n += 1
    if values.value(v, ctx) != want: bad += 1; print("  RED value %s -> %s" % (v, values.value(v, ctx)))
# ---- the Limits record: the numbers live in the operator's record, never here --------------------------------------------
SEEDED = json.loads(open(os.path.join(BRAIN, "core", "sql", "first-operator.sql")).read().split("$limits$")[1])   # the record a fresh install writes
LIM, CEIL, why = limits.check(SEEDED)
n += 1
if why: bad += 1; print("  RED the seeded Limits record does not fit limits.check: %s" % why)
for g in sorted(glob.glob(ROOT + "/automation.v1/limits/*.json")):   # once the shape's refusals; now the record's
    d = json.load(open(g)); n += 1
    shape, within = check.check(d["schema"], d["value"]), automation_limits.within(d["value"], LIM, CEIL) if check.check(d["schema"], d["value"]) is None else None
    if shape is not None or within is None:
        bad += 1; print("  RED %s: the shape must fit (%s) and the seeded record refuse it (%s)" % (os.path.relpath(g, ROOT), shape, within))
AUTO = json.load(open(ROOT + "/automation.v1/limits/refuse-03-eleven-steps.json"))["value"]
TEN = dict(AUTO, steps=AUTO["steps"][:10])
for b, lim, ceil, want, what in (
        (TEN, LIM, CEIL, True, "ten steps under the seeded record"),
        (AUTO, LIM, CEIL, False, "eleven steps under the seeded record"),
        (dict(AUTO, needs={"automation_steps": 11}), LIM, CEIL, False, "needs 11 steps above the seeded ceiling 10"),
        (dict(AUTO, needs={"automation_steps": 11}), LIM, dict(CEIL, automation_steps=12), True, "needs 11 steps under a ceiling of 12"),
        (dict(AUTO, needs={"automation_steps": 11}), LIM, {k: v for k, v in CEIL.items() if k != "automation_steps"}, False, "needs a raise with no ceiling"),
        (dict(TEN, needs={"no_such_limit": 3}), LIM, CEIL, False, "needs a name the record does not have"),
        (dict(TEN, needs={"automation_steps": 5}), LIM, CEIL, True, "needs below the value: the value stays")):
    n += 1
    shape = check.check_automation(b); got = shape is None and automation_limits.within(b, lim, ceil) is None
    if got != want: bad += 1; print("  RED limits %s: shape %s, within %s" % (what, shape, automation_limits.within(b, lim, ceil)))
for body, want, what in ((SEEDED, True, "the seeded record"), (dict(SEEDED, kind="Setting"), False, "another kind"),
                         (dict(SEEDED, values={k: v for k, v in SEEDED["values"].items() if k != "fanout_nodes"}), False, "a name missing"),
                         (dict(SEEDED, values=dict(SEEDED["values"], fanout_nodes="50")), False, "a value that is no whole number"),
                         (dict(SEEDED, values=dict(SEEDED["values"], fanout_nodes=True)), False, "a boolean"),
                         (dict(SEEDED, ceilings=dict(SEEDED["ceilings"], fanout_nodes=10)), False, "a ceiling under its value"),
                         (dict(SEEDED, ceilings={"busy_retries": 9}), False, "a ceiling on a name that cannot be raised"),
                         (dict(SEEDED, values=dict(SEEDED["values"], schedule_min_seconds=10 ** 7)), False, "min schedule above max")):
    n += 1
    if (limits.check(body)[2] is None) != want: bad += 1; print("  RED limits record %s: %s" % (what, limits.check(body)[2]))
CAUSE = {"automation": "77777777-7777-4777-8777-777777777777", "rev": 3, "item": "55555555-5555-4555-8555-555555555555"}
for c, want, what in ((dict(CAUSE, depth=50), True, "depth 50: no top"), (dict(CAUSE, depth=0), False, "depth 0"),
                      (dict(CAUSE, depth=4, chain={"id": "event:9", "by": CAUSE["item"], "seen": ["0123456789abcdef"]}), True, "a chain"),
                      (dict(CAUSE, depth=4, chain={"id": "event:9", "by": CAUSE["item"], "seen": ["xyz"]}), False, "a chain with a bad fingerprint"),
                      (dict(CAUSE, depth=4, chain={"id": "event 9", "by": CAUSE["item"], "seen": []}), False, "a chain id with a space"),
                      (dict(CAUSE, depth=4, chain={"id": "event:9", "seen": []}), False, "a chain with no by")):
    n += 1
    if (check.check("automation.schema.json#/$defs/cause", c) is None) != want: bad += 1; print("  RED cause %s: %s" % (what, check.check("automation.schema.json#/$defs/cause", c)))
# a for_each {kind: Person, grant: C} schedule files in the slot's own Person's collection only under that same C. The
# schema cannot say two fields are equal, so this refusal is the checker's alone (README), beside goldens accept-95 and refuse-95..97
own = json.load(open(glob.glob(ROOT + "/automation.v1/golden/accept-95-*.json")[0]))["value"]
for g, want in (("svc-x", True), ("svc-y", False)):
    b = json.loads(json.dumps(own)); b["steps"][0]["in"]["grant"] = g; n += 1
    if (check.check("automation.schema.json#", b) is None) != want or pipeline.own_person_slot(b) != want:
        bad += 1; print("  RED R23: in.grant %s against for_each.grant svc-x: want %s" % (g, "accept" if want else "refuse"))
print("automations: %d checked, %d wrong" % (n, bad))
sys.exit(1 if bad else 0)
