"""calendar_bot_join_test.py · a calendar call's bot is sent by the Meetings package, under Meetings' own identity.
The running brain's "Send a bot to a calendar meeting about to start…" was written by hand (1 Dec, run_as Meetings' identity) and
is no package's: since Meetings' installs list only Meetings' automations in that identity, every run is refused ("run_as is not
the identity created with this automation"), so no calendar bot has joined. Meetings' CalendarBotJoin carries the same steps,
and its install lists it in the identity. Run from core/brain/ after bin/materialise: PYTHONPATH=.:core/api python3 pkg/tests/calendar_bot_join_test.py"""
import json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import PACKAGES
from pkg import disk
from pkg.compiler import compile_package

fails = []


def check(name, ok, got=None):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else "  got %r" % (got,)))
    if not ok: fails.append(name)


def text(v): return v.decode("utf-8") if isinstance(v, bytes) else v


G = "@seed:connectors:group"
meet = compile_package(disk.from_disk(PACKAGES), "meetings")   # the core's own check_automation runs here
auto = json.loads(text(meet.get("automations/calendar-bot-join.json") or "{}"))
check("Meetings compiles CalendarBotJoin, the core's own checks passing", bool(auto), sorted(meet)[:5])
check("runs as Meetings' identity (the one every person's vexa-meetings Grant names)",
      auto.get("run_as") == "@seed:automation-identity:acb15b69-53f5-87d7-a00e-577dbd9a9474", auto.get("run_as"))
ident = json.loads(text(meet.get("identity.json") or "{}"))
check("the identity lists it, so the worker runs it", "@seed:automation:meetings/calendar-bot-join" in (ident.get("shared") or []), ident.get("shared"))
fe = (auto.get("trigger") or {}).get("for_each") or {}
check("every minute, over the planned joins in the Connectors group's key space (Meetings' identity is a member: no new grant)",
      (auto.get("trigger") or {}).get("every") == 60 and fe.get("kind") == "PlannedJoin" and fe.get("space") == G, auto.get("trigger"))
check("only a planned join, not yet over, of a calendar row; two minutes before its start",
      fe.get("when") == {"all": [{"path": "record.state", "op": "eq", "value": "planned"}, {"path": "record.end", "op": "future"},
                                 {"path": "record.row", "op": "exists"}]} and fe.get("due") == {"field": "at", "lead": 120}, fe)
st = auto.get("steps") or []
check("steps: three switches, planned -> joining, the bot as the person, joined",
      [s.get("action") for s in st] == ["require", "require", "require", "set_field", "request", "set_field"], st)
check("the call's own switch follows the account (bots_join «calendar» on cal_meeting:<row>)",
      st[0] == {"action": "require", "on": {"key": {"copy": "record.row"}, "space": G, "prefix": "cal_meeting"}, "field": "bots_join", "value": "calendar"}, st[:1])
check("the person's own account switch is on (bots_join true on account:<account>): the person's setting, never the package's",
      st[1] == {"action": "require", "on": {"key": {"copy": "record.account"}, "space": G, "prefix": "account"}, "field": "bots_join", "value": True}, st[1:2])
check("the calendar watch is active", st[2] == {"action": "require", "on": {"copy": "record.watch"}, "field": "state", "value": "active"}, st[2:3])
check("sent once: joining only from planned, before the request",
      st[3] == {"action": "set_field", "on": "record", "field": "state", "value": "joining", "from": "planned"}, st[3:4])
check("the bot is started as the person, through their own Grant, at the call's link",
      st[4] == {"action": "request", "connection": "vexa-meetings", "call": "bot.start", "args": {"meeting_url": {"copy": "record.meeting_url"}},
                "as": {"copy": "record.person"}}, st[4:5])
check("a refused start is marked failed, only from joining",
      auto.get("on_fail") == [{"action": "require", "on": "record", "field": "state", "value": "joining"},
                              {"action": "set_field", "on": "record", "field": "state", "value": "failed"}], auto.get("on_fail"))
on = json.loads(text(meet.get("automations/calendar-bot-join-on.json") or "{}"))
check("CalendarBotJoinOn compiles too, under the same identity, listed in it",
      bool(on) and on.get("run_as") == auto.get("run_as") and "@seed:automation:meetings/calendar-bot-join-on" in (ident.get("shared") or []), ident.get("shared"))
check("the same planned joins, the same lead", on.get("trigger") == auto.get("trigger"), on.get("trigger"))
so = on.get("steps") or []
check("a call switched on by hand (bots_join «on») gets its bot whatever the account says: no account switch",
      [s.get("action") for s in so] == ["require", "require", "set_field", "request", "set_field"]
      and so[0] == {"action": "require", "on": {"key": {"copy": "record.row"}, "space": G, "prefix": "cal_meeting"}, "field": "bots_join", "value": "on"}
      and so[1:] == st[2:], so)
check("the same on_fail", on.get("on_fail") == auto.get("on_fail"), on.get("on_fail"))
check("one rule (any_of): the «On» set is named after the class", on.get("name", "").endswith(" · On") and len(on["name"]) <= 120, on.get("name"))

# any_of, the switch rule as data: each set is guards only, "" is the class itself, the others a CamelCase suffix
import ast
from pkg.load import Refused
from pkg.automations import read_automation, alternatives


def sets(src):
    return alternatives(read_automation(ast.parse(src).body[0], "test"))


BASE = 'class J(Automation):\n    """j"""\n    scope = S\n    trigger = every(60)\n    steps = [do.set_field(on="record", field="a", value=1)]\n    interval = 60\n    any_of = %s\n'
got = sets(BASE % '{"": [do.require(on="record", field="x", value=1)], "On": [do.require(on="record", field="y", value=2)]}')
check("any_of: one spec per set, at the class and at the class with the suffix", sorted(got) == ["J", "JOn"], sorted(got))
check("any_of: a set's guards come first, then the rule's steps", [len(s.lines["steps"].elts) for s in got.values()] == [2, 2])
for bad, why in (('{"On": [do.require(on="record", field="x", value=1)]}', "no set at the class itself"),
                 ('{"": [do.set_field(on="record", field="x", value=1)]}', "a set that writes"),
                 ('{"": [do.require(on="record", field="x", value=1)], "on": [do.require(on="record", field="y", value=2)]}', "a suffix not CamelCase")):
    try:
        sets(BASE % bad); check("any_of refuses " + why, False)
    except Refused:
        check("any_of refuses " + why, True)
conn = [json.loads(text(v)) for k, v in meet.items() if k.endswith(".json") and not k.endswith("seed.json") and '"bot.start"' in text(v)]
check("Meetings' own Connection declares bot.start", bool(conn), None)

print("calendar bot join: %d failed" % len(fails) if fails else "calendar bot join: all ok")
sys.exit(1 if fails else 0)
