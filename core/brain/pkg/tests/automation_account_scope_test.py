"""An automation may run on records filed in each person's own account collection: scope = {"account": "<key>"}. The core
cannot scope one to an account yet (G3), so such an automation is checked like any other, carried in the release, written
nowhere, and named in the install report until the core can; a collection scope is untouched."""
import ast, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [os.path.dirname(os.path.dirname(HERE)), HERE]
from pkg import automations as A
from pkg.load import Refused

failed = 0
def check(name, ok, *why):
    global failed; failed += not ok; print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else "  " + repr(why)[:300]))

class Spec:
    def __init__(s, scope):
        src = ('scope = %s\ntrigger = create_on(kind="Ticket")\nsteps = [do.create(in_=SupportRecords, key={"copy": "node"}, body={"kind": "Seen"})]\ninterval = 60' % scope)
        s.lines = {a.targets[0].id: a.value for a in ast.parse(src).body}; s.doc = "a test automation"; s.where = "Test.Auto"
name = lambda w: "@seed:collection:support/support-records" if w == "SupportRecords" else None
body, _ = A.automation_body(Spec('{"account": "tickets"}'), name, "@identity:automations:support")
check("1 an account scope compiles as written, and the rest of it passes the core's own checker", body["scope"] == {"account": "tickets"}, body)
from pkg import livecore as L
L.LIVE.update(origin=None, build=None)
L._TEXT["api/automations.py"] = "def check_automation("
check("2 held while the core scopes no automation to an account", any("G3" in w for w in A.held(body)), A.held(body))
L._TEXT["api/automations.py"] = "def check_automation(\ndef is_account_scope("
check("3 run once the core scopes automations to an account (no brain in use: the core text decides)", A.held(body) == [], A.held(body))
L._COMMIT[A.G3] = "f" * 40
L.LIVE.update(origin="https://b", build="c" * 12)
check("3b held while the brain installed on runs a build without it", any("G3" in w for w in A.held(body)), A.held(body))
L.LIVE.update(origin=None, build=None); L._TEXT.clear(); L._COMMIT.clear()
plain, _ = A.automation_body(Spec("SupportRecords"), name, "@identity:automations:support")
check("4 a collection scope is never held", plain["scope"] == "@seed:collection:support/support-records" and A.held(plain) == [])
def refused(scope):
    try: A.automation_body(Spec(scope), name, "@identity:automations:support"); return False
    except Refused: return True
check("5 an account scope names one account.new key, nothing else", refused('{"account": "Bad Key"}') and refused('{"account": "t", "x": 1}'))
sys.exit(failed > 0)
