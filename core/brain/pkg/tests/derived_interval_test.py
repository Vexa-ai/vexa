"""An Automation's interval (the seconds it is expected to run in, kept on the Installed record for health) derives from its
trigger when it sets none: every(N, ...) -> N. An explicit `interval = <seconds>` still wins; a create, change or fact trigger
says nothing of how often it runs, so one without an interval is refused, as before."""
import ast, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [os.path.dirname(os.path.dirname(HERE)), HERE]
from pkg import automations as A
from pkg.load import Refused

failed = 0
def check(name, ok, *why):
    global failed; failed += not ok; print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else "  " + repr(why)[:300]))

STEPS = 'steps = [do.create(in_=SupportRecords, key={"copy": "node"}, body={"kind": "Seen"})]'

def classdef(trigger, interval=None):
    src = 'class Auto(Automation):\n    """a test automation"""\n    scope = SupportRecords\n    trigger = %s\n    %s\n' % (trigger, STEPS)
    if interval is not None:
        src += "    interval = %s\n" % interval
    return ast.parse(src).body[0]

def compiled(trigger, interval=None):
    spec = A.read_automation(classdef(trigger, interval), "Test.Auto")
    name = lambda w: "@seed:collection:support/support-records" if w == "SupportRecords" else None
    return A.automation_body(spec, name, "@identity:automations:support")

def refused(trigger, interval=None):
    try:
        A.read_automation(classdef(trigger, interval), "Test.Auto")
    except Refused as e:
        return str(e)
    return None

body, interval = compiled('every(3600, for_each={"kind": "Item"})')
check("1 every(N) with no interval: the interval is N", interval == 3600, interval)
check("1b the body carries no interval (automation.v1 has no field for it)", "interval" not in body, body)
_, interval = compiled('every(900, for_each={"kind": "Item"})')
check("2 every(N, for_each=...) with no interval: N", interval == 900, interval)
_, interval = compiled('every(86400, for_each={"kind": "Item"})', 172800)
check("3 an explicit interval wins over the trigger's seconds", interval == 172800, interval)
_, interval = compiled('every(3600, for_each={"kind": "Item"})', 3600)
check("4 an explicit interval equal to N compiles the same as none", interval == 3600, interval)
for trigger in ('create_on(kind="Ticket")', 'change_on(kind="Ticket")', 'fact_on(kind="Ticket", fact_kind="hook")'):
    why = refused(trigger)
    check("5 %s with no interval is refused: it says nothing of how often" % trigger.split("(")[0],
          why is not None and "interval = <seconds>" in why, why)
    _, interval = compiled(trigger, 86400)
    check("5b %s with an interval keeps it" % trigger.split("(")[0], interval == 86400, interval)
check("6 a derived interval is held to the same bounds (60 seconds to 366 days)", "60 to 366 days" in (refused("every(30)") or ""))
check("6b an explicit one too", "60 to 366 days" in (refused("every(3600)", 30) or ""))

sys.exit(1 if failed else 0)
