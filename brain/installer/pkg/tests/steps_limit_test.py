"""check_limits (through the core's own automations.effective): an install refuses an automation the worker would refuse at load for its size (17 Dec 2026: Calendar 1.1.3's
12-step automations against automation_steps 10 passed install and made no planned call for 49 min)"""
import json
import where  # noqa: F401  (makes `import pkg` work)
from pkg.install import check_limits, Refused

LIMITS = {"kind": "Limits", "values": {"automation_steps": 10, "automation_on_fail": 3}, "ceilings": {"automation_steps": 14}}


class B:
    def __init__(self, limits):
        self.limits = limits

    def read(self, key):
        assert key == "operator:limits"
        return None if self.limits is None else {"id": "x", "rev": 1, "body": json.dumps(self.limits)}


def parts(steps, on_fail=0, needs=None):
    body = {"kind": "Automation", "name": "Planned meeting", "steps": [{"action": "set_field"}] * steps,
            "on_fail": [{"action": "set_field"}] * on_fail}
    if needs:
        body["needs"] = needs
    return {"automations/a.json": json.dumps(body), "automations/a.seed.json": "{}", "types/t.json": "{}"}


def refused(b, p):
    try:
        check_limits(b, p)
    except Refused as e:
        return str(e)
    return None


failed = 0
for what, b, p, want in [
        ("10 steps pass", B(LIMITS), parts(10), None),
        ("12 steps refuse (Calendar 1.1.3)", B(LIMITS), parts(12), "12 steps, more than automation_steps 10"),
        ("4 on_fail refuse", B(LIMITS), parts(5, 4), "4 on_fail, more than automation_on_fail 3"),
        ("needs 12 within ceiling 14 passes", B(LIMITS), parts(12, needs={"automation_steps": 12}), None),
        ("needs 16 over ceiling 14 refuses, in the core's words", B(LIMITS), parts(12, needs={"automation_steps": 16}), "needs.automation_steps 16 is above what the Limits record allows (14)"),
        ("no ceiling: needs cannot raise", B(dict(LIMITS, ceilings={})), parts(12, needs={"automation_steps": 12}), "(no raise)"),
        ("a need over the value with no ceiling refuses even under it in steps", B(LIMITS), parts(1, needs={"automation_on_fail": 5}), "(no raise)"),
        ("a needs name not in the record refuses", B(LIMITS), parts(1, needs={"nonsense": 1}), "needs.nonsense is not a name of the Limits record"),
        ("no readable record: not checked here", B(None), parts(40), None)]:
    got = refused(b, p)
    ok = (got is None) if want is None else (got is not None and want in got)
    failed += not ok
    print(("ok  " if ok else "FAIL") + " " + what + ("" if ok else " -> %r" % got))
print("steps_limit: %d failed" % failed)
raise SystemExit(1 if failed else 0)
