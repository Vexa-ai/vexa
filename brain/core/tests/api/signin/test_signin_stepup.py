"""step 72.4b: the operator's own settings may name Person ids invited to step up (STEPUP, signin_config.cfg_stepup), beside the
invite list record; such a Person still steps up only while it holds the operator's role (role_holder). No database."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.signin import admit
from core.api.signin import config
from core.api.signin import step_up
import json
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above

V = config.PROVIDER.var
P1, P2 = "11111111-2222-4333-8444-555555555555", "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
bad = []


def check(name, ok, got=None):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else "  got: %r" % (got,)))
    if not ok: bad.append(name)


check("STEPUP set empty: an empty list", config.cfg_stepup({V("STEPUP"): ""}.get, V) == [])
persons = json.load(open(config.STEPUP_FILE))["persons"]
got = config.cfg_stepup({}.get, V)
check("no STEPUP: the image's sealed file, Person ids only", got == persons, got)
was_f = config.STEPUP_FILE
try:
    config.STEPUP_FILE = "/nonexistent/persons.json"
    check("no STEPUP, no file: an empty list", config.cfg_stepup({}.get, V) == [])
finally:
    config.STEPUP_FILE = was_f
got = config.cfg_stepup({V("STEPUP"): " %s , %s" % (P1.upper(), P2)}.get, V)
check("STEPUP: Person ids, lower-cased", got == [P1, P2], got)
for b in ("*", "someone@example.org", P1[:-1], P1 + "0", "not-a-uuid"):
    try:
        config.cfg_stepup({V("STEPUP"): b}.get, V); check("STEPUP refused: " + b, False)
    except SystemExit: check("STEPUP refused: " + b, True)

was, rh = config.CFG, step_up.role_holder
try:
    config.CFG = {"stepup": [P1]}
    check("named_stepup: a named Person", step_up.named_stepup(P1) is True)
    check("named_stepup: another Person, none, a non-string: no",
          step_up.named_stepup(P2) is False and step_up.named_stepup(None) is False and step_up.named_stepup(5) is False)
    step_up.role_holder = lambda p: False
    check("a named Person without the operator's role never steps up", step_up.open_may_step_up(P1, "a@example.org", "s") is False)
    step_up.role_holder = lambda p: True
    check("a named Person holding the role steps up", step_up.open_may_step_up(P1, "a@example.org", "s") is True)
    lt = admit.listed
    admit.listed = lambda a, s: False
    check("not a string person: no", step_up.open_may_step_up(None, "a@example.org", "s") is False)
    check("an unnamed Person not on the invite list never steps up", step_up.open_may_step_up(P2, "a@example.org", "s") is False)
    config.CFG = None
    check("sign-in off: named_stepup no", step_up.named_stepup(P1) is False)
finally:
    config.CFG, step_up.role_holder, admit.listed = was, rh, lt

print("signin_stepup: %d failed" % len(bad))
raise SystemExit(1 if bad else 0)
