"""daily("HH:MM", zone=, days=, retry=, for_each=): a schedule at one time of the day, compiled to automation.v1's
{daily, zone, days?, retry?, for_each?} and checked by the core's own checker in this tree. Its interval is a day, or with days the
longest gap between two of them. Its first slot is the next one to come: the core's schedules loop does not run a time of day that
passed before the schedule took this form, while every() runs its present slot at once."""
import ast, datetime, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [os.path.dirname(os.path.dirname(HERE)), HERE]
from pkg.words import automation as A
from pkg.read import Refused
from pkg.read import core_automations

failed = 0
def check(name, ok, *why):
    global failed; failed += not ok; print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else "  " + repr(why)[:300]))

EACH = 'steps = [do.set_field(on="record", field="checked", value=now())]'
ASK = 'steps = [do.request(connection="open-meteo", call="forecast", as_="self", mapping=Forecast)]'

def compiled(trigger, steps=EACH):
    src = 'class Auto(Automation):\n    """a daily test automation"""\n    scope = SupportRecords\n    trigger = %s\n    %s\n' % (trigger, steps)
    spec = A.read_automation(ast.parse(src).body[0], "Test.Auto")
    names = {"SupportRecords": "@seed:collection:support/support-records", "Forecast": "@seed:mapping:support/forecast"}
    return A.automation_body(spec, names.get, "@identity:automations:support")

def refused(trigger, steps=EACH):
    try:
        compiled(trigger, steps)
    except Refused as e:
        return str(e)
    return None

body, interval = compiled('daily("04:20", for_each={"kind": "Item"})')
check("1 daily(time) is written with zone UTC", body["trigger"] == {"daily": "04:20", "zone": "UTC", "for_each": {"kind": "Item"}}, body["trigger"])
check("1b its interval is a day", interval == 86400, interval)
body, interval = compiled('daily("09:00", zone="Europe/Lisbon", days=[1, 2, 3, 4, 5], retry=3600)', ASK)
check("2 every word is carried as the core takes it", body["trigger"] == {"daily": "09:00", "zone": "Europe/Lisbon", "days": [1, 2, 3, 4, 5], "retry": 3600},
      body["trigger"])
check("2b on weekdays the longest gap is Friday to Monday", interval == 3 * 86400, interval)
for days, gap in (([4], 7), ([1, 3], 5), ([7, 1], 6), ([1, 2, 3, 4, 5, 6, 7], 1)):
    _, interval = compiled('daily("04:20", days=%r, for_each={"kind": "Item"})' % days)
    check("3 days %r: %d days between runs at most" % (days, gap), interval == gap * 86400, interval)

core = core_automations()
for trigger, words in (('daily("24:00", for_each={"kind": "Item"})', "daily (a local time, HH:MM)"),
                       ('daily("4:20", for_each={"kind": "Item"})', "daily (a local time, HH:MM)"),
                       ('daily("04:20", zone="Mars/Base", for_each={"kind": "Item"})', "zone is not a zone this server knows"),
                       ('daily("04:20", days=[4, 4], for_each={"kind": "Item"})', "days is 1 to 7 distinct weekdays"),
                       ('daily("04:20", days=[8], for_each={"kind": "Item"})', "days is 1 to 7 distinct weekdays")):
    why = refused(trigger)
    check("4 %s) is refused in the core's own words" % trigger.split(", for_each")[0], why is not None and "the core refuses" in why and words in why, why)

STEP = 'steps = [do.create(in_=SupportRecords, key=keyed("merge", period), body={"kind": "MergeRun"})]'
why = refused('daily("04:20")', STEP)
said = core.check_automation({"kind": "Automation", "name": "a", "run_as": "11111111-1111-4111-8111-111111111111", "scope": "@seed:s",
                              "trigger": {"daily": "04:20", "zone": "UTC"},
                              "steps": [{"action": "create", "in": "@seed:s", "key": {"period": True, "prefix": "merge"}, "body": {"kind": "MergeRun"}}]})
check("5 a create keyed by period under daily is refused with the core's own answer", why is not None and said is not None and said in why, why, said)
why = refused('daily("04:20")', 'steps = [do.set_field(on="record", field="a", value=1)]')
check("6 a daily with no for_each that writes is refused as every() is: a missed slot is lost", why is not None and "missed slot" in why, why)

sys.path.append(os.path.dirname(os.path.dirname(os.path.dirname(HERE))))
from core.api.language import when_written                                  # noqa: E402
day = lambda h, m, d=27: datetime.datetime(2026, 12, d, h, m, tzinfo=datetime.timezone.utc).timestamp()
installed = day(11, 0)
newest = when_written.slot({"daily": "04:20", "zone": "UTC"}, installed)
check("7 at 11:00 the newest daily slot is 04:20 of that day, before the install: the core skips it", newest[3] == day(4, 20) < installed, newest)
first = when_written.slot({"daily": "04:20", "zone": "UTC"}, day(4, 20, 28))
check("7b so the first run is the next 04:20", first[3] == day(4, 20, 28) and first[2] != newest[2], first)
back = when_written.slot({"every": 86400}, installed)
check("8 every(86400) back again: its present slot began at 00:00 and runs at once", back[3] == day(0, 0) and back[3] < installed, back)

sys.exit(1 if failed else 0)
