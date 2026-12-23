"""calendar_port_test.py · the connectors automations, carried into the Calendar package as they run today.

The running connectors automations were written by hand (stand-seed/connectors/automations/*.json) and share one identity, made
for account-start. The worker runs only an automation its identity lists, so one written later by hand (prep-from-event,
10 Dec) was refused on every run and no call was auto-prepped. Calendar adopts that identity: its install lists every automation it
carries, so they all run. Each compiled body must be its JSON, step for step, except:
  - the name (the class's docstring) and the interval (health), which the JSON has none of;
  - CalendarChanged's ping fact names its event (event_id), as the core's checker now asks of a write_fact;
  - WatchFromCalendar's grant stands alone (WatchSeenByPerson), as the core's checker now asks of a grant, after a require that
    the Watch is there;
  - watch-sync's on_fail blanks the token only when it can't be read from again (Calendar 1.0.2), not on every failure;
  - the connectors identity is named by its key (@seed:automation-identity:9130220f-...), never by its id;
  - prep-from-event's job how (Calendar 1.1.0): it points at Calls' practice "Prep this call" (MakeAgentJob), then says only what is
    auto-prep's own (nobody asked yet; the Meeting by cal_meeting:<about_row>; already prepped: stop). The how is that practice's base.
Not carried: account-start (the identity's own automation, run as it is), bots-join and bots-join-forced (Meetings' CalendarBotJoin
and CalendarBotJoinOn). Run from core/brain/: python3 pkg/tests/calendar_port_test.py"""
import copy, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import PACKAGES
from pkg import disk
from pkg.corepath import seed_root
from pkg.compiler import compile_package

fails = []


def check(name, ok, got=None):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else "  got %r" % (got,)))
    if not ok: fails.append(name)


def text(v): return v.decode("utf-8") if isinstance(v, bytes) else v


HERE = os.path.dirname(os.path.abspath(__file__))
OLD = os.path.join(seed_root(), "connectors", "automations")
IDENT = "@seed:automation-identity:9130220f-6dc6-84c2-bc75-d249611a76e2"
CARRIED = {"events-ping": "calendar-changed", "watch-from-calendar": "watch-from-calendar", "watch-subscribe": "watch-subscribe",
           "watch-sync": "watch-sync", "watch-sync-first": "watch-sync-first", "watch-renew": "watch-renew", "watch-retire": "watch-retire",
           "watch-stop": "watch-stop", "meeting-from-event-meet": "meeting-from-event-meet",
           "meeting-from-event-location": "meeting-from-event-location", "meeting-from-event-description": "meeting-from-event-description",
           "meeting-cancelled": "meeting-cancelled", "prep-from-event": "prep-from-event"}

cal = compile_package(disk.from_disk(PACKAGES), "calendar")   # the core's own check_automation runs here
autos = {k[len("automations/"):-len(".json")]: json.loads(text(v)) for k, v in cal.items()
         if k.startswith("automations/") and not k.endswith(".seed.json")}
ident = json.loads(text(cal.get("identity.json") or "{}"))
seed = json.loads(text(cal.get("identity.json.seed.json") or "{}"))
check("Calendar adopts the connectors identity in place (every person's calendar Grant names it)",
      seed.get("key") == "automation-identity:9130220f-6dc6-84c2-bc75-d249611a76e2" and ident.get("automation") == "9130220f-6dc6-84c2-bc75-d249611a76e2",
      (seed.get("key"), ident.get("automation")))
check("the identity lists every automation Calendar carries, so the worker runs each",
      sorted(ident.get("shared") or []) == sorted("@seed:automation:calendar/%s" % k for k in autos), ident.get("shared"))
check("each runs as that identity", all(a.get("run_as") == "@seed:" + seed.get("key", "") for a in autos.values()),
      {k: a.get("run_as") for k, a in autos.items()})


def norm(b):
    b = json.loads(json.dumps(b).replace('"b529d34c-5208-8267-9b19-49c558a28b49"', json.dumps(IDENT)))
    return {k: b.get(k) for k in ("scope", "trigger", "when", "steps", "on_fail")}


for old, new in CARRIED.items():
    want = norm(json.load(open(os.path.join(OLD, old + ".json"))))
    got = norm(autos.get(new) or {})
    if old == "events-ping":
        want["steps"][0]["body"]["event_id"] = {"copy": "fact.event_id"}
    if old == "watch-sync":   # Calendar 1.0.2: the token is blanked only when it can't be read from again (2_calendar/tests)
        want["on_fail"] = [{"when": {"any": [{"path": "failure.reason", "op": "in", "value": ["provider_refused", "resync_required"]},
                                             {"path": "failure.step", "op": "ge", "value": 1}]}, "step": want["on_fail"][0]}]
    if old == "watch-from-calendar":
        grant = [s for s in want["steps"] if s.get("action") == "grant"]
        want["steps"] = [s for s in want["steps"] if s.get("action") != "grant"]
        seen = norm(autos.get("watch-seen-by-person") or {})
        check("watch-from-calendar's grant stands alone, on the same row, once the Watch is there",
              seen["scope"] == want["scope"] and seen["trigger"] == want["trigger"] and seen["when"] == want["when"]
              and [s.get("action") for s in seen["steps"]] == ["require", "grant"] and seen["steps"][1] == grant[0], seen["steps"])
    if old == "prep-from-event":
        how = got["steps"][0]["body"].get("how", "") if got.get("steps") else ""
        check("prep-from-event's job follows the practice «Prep this call», and says what is auto-prep's own",
              how.startswith("Follow your practice: find kind JobPractice whose job is Prep this call ")
              and "This is auto-prep: nobody asked yet." in how and "cal_meeting:<about_row>" in how and "already prepped, and stop" in how, how)
        want["steps"][0]["body"]["how"] = how
    check("%s carried step for step (as %s)" % (old, new), got == want, [k for k in want if want[k] != got.get(k)])

check("nothing else is carried", sorted(autos) == sorted(list(CARRIED.values()) + ["watch-seen-by-person"]), sorted(autos))
prep = autos.get("prep-from-event") or {}
mk = [s for s in prep.get("steps") or [] if s.get("action") == "create"]
check("auto-prep files its job in the person's own Meetings under their calendar Grant (rule 23, the row the identity mapped)",
      bool(mk) and mk[0]["in"] == {"account": "meetings", "of": {"copy": "fact.fields.person"}, "grant": "google-calendar"}, mk[:1])

print("calendar port: %d failed" % len(fails) if fails else "calendar port: all ok")
sys.exit(1 if fails else 0)
