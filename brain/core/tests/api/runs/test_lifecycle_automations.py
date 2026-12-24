"""F16 (brain node 6f681363-3c40-8b48-8133-9f5d28cb03eb):
no automation can react to a removal. A trigger is create, change, fact or every (the language:320-329); a fact trigger skips the
core's own records (the worker), where link.remove is written (07:34); and an unlink step accepts link kinds 100 and up only
(the language:236), so no step can end a see or change grant.
Each case below is an automation.v1 body that is valid in every other way (the base case is accepted). I1/I3 require that some
automation can be written to clean up after a removal: one that fires when a link goes, and one that stops a see grant.
Expected to FAIL today; runs offline with python3, no stand."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.language import check
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import json, os, sys

U1, U2, U3 = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222", "33333333-3333-4333-8333-333333333333"
BASE = {"kind": "Automation", "name": "lc-f16", "run_as": U1, "scope": U2, "trigger": {"on": "create", "kind": "Thing"},
        "steps": [{"action": "link", "src": "record", "dst": U3, "kind": 110}]}


def body(**kw):
    b = json.loads(json.dumps(BASE)); b.update(kw); return b


def said(xs):
    s = ""
    for x in xs: s += ("; " if s else "") + x
    return s


SHAPES = [{"on": "unlink", "kind": "Thing"}, {"on": "remove", "kind": "Thing"}, {"on": "link.remove", "kind": "Thing"},
          {"on": "fact", "kind": "Thing", "fact_kind": "link.remove"}]
STEPS = [{"action": "unlink", "src": U3, "dst": "record", "kind": 2}, {"action": "unlink", "src": U3, "dst": "record", "kind": "see"},
         {"action": "unlink", "src": U3, "dst": "record", "kind": 3}]
base_ok = check.check_automation(BASE) is None
trig = [(t, check.check_automation(body(trigger=t))) for t in SHAPES]
step = [(s, check.check_automation(body(steps=[s]))) for s in STEPS]
ok_t = any(why is None for _, why in trig)
ok_s = any(why is None for s, why in step if s["kind"] in (2, "see"))
print(("ok   " if base_ok else "FAIL ") + "setup: the base automation (trigger on create, a link step of kind 110) is accepted")
print(("ok   " if ok_t else "FAIL ") + "F16: an automation can trigger on a link removal (I1)  · expected >= 1 of %d shapes accepted, actual %d; %s"
      % (len(trig), sum(why is None for _, why in trig), said(["%s -> %s" % (t.get("on") + ("/" + t["fact_kind"] if "fact_kind" in t else ""), why or "accepted") for t, why in trig])))
print(("ok   " if ok_s else "FAIL ") + "F16: an automation can end a see grant (I1)  · expected accepted, actual %s"
      % said(["unlink kind %r -> %s" % (s["kind"], why or "accepted") for s, why in step]))
print(json.dumps({"numbers": {"trigger_shapes": len(trig), "trigger_accepted": sum(why is None for _, why in trig),
                              "unlink_see_or_change_accepted": sum(why is None for _, why in step)}}))
n_ok = int(base_ok) + int(ok_t) + int(ok_s)
print("F16: %d passed, %d failed" % (n_ok, 3 - n_ok))
sys.exit(0 if n_ok == 3 else 1)
