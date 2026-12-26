"""The code agrees with the sealed contracts: every golden of automation.v1, mapping.v1 and broker.v1 gets
the same verdict from automations.check as it names (and as shared/checks/gates/contractgoldens gets from the schema). Plus the evaluators:
when, copies, converters, mapping; the Limits record. Run: python3 core/tests/api/language/test_check.py <the seeded Limits record> (shared/checks/check runs it)."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.language import check
from core.api.language import bounds
from core.api.language import clock as language_clock
from core.api.language import convert
from core.api.language import forms
from core.api.language import mapping
from core.api.language import paths
from core.api.language import steps
from core.api.language import totals
from core.api.language import values
from core.api.language import when
from core.api.records import limits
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
cases = [
 ({"all": [{"path": "record.stage", "op": "eq", "value": "Queued"}]}, True),
 ({"all": [{"path": "record.n", "op": "eq", "value": "3"}]}, False),          # mismatched types compare false
 ({"all": [{"path": "record.n", "op": "gt", "value": 2}, {"path": "prev.stage", "op": "ne", "value": "Queued"}]}, True),
 ({"any": [{"path": "record.none", "op": "eq", "value": 1}, {"path": "record.tags", "op": "contains", "value": "a"}]}, True),
 ({"all": [{"path": "record.none", "op": "missing"}, {"path": "fact.x", "op": "missing"}]}, True),
 ({"all": [{"path": "record.none", "op": "ne", "value": 1}]}, False),         # a missing path compares false except for missing
 ({"all": [{"path": "record.who.name", "op": "starts_with", "value": "An"}, {"any": [{"path": "record.n", "op": "in", "value": [1, 3]}]}]}, True),
]
for w, want in cases:
    n += 1
    if when.holds(w, ctx) != want: bad += 1; print("  RED when %s: want %s" % (json.dumps(w), want))
for v, want in (({"copy": "record.who.name"}, (True, "Ana")), ({"copy": "record.nope"}, (False, None)), ("lit", (True, "lit")),
                ({"copy": "cursor"}, (False, None))):
    n += 1
    if values.value(v, ctx) != want: bad += 1; print("  RED value %s -> %s" % (v, values.value(v, ctx)))
m = {"kind": "Mapping", "each": "data.items[*]", "key": "id", "cursor": "next", "node": {"in": "@seed:x", "kind": "E", "match": "eid"},
     "fields": {"t": "start", "n": "count", "ok": "flag", "gone": "absent", "s": "title"}, "as": {"t": "time", "n": "int", "ok": "bool"}}
ans = {"next": "c2", "data": {"items": [{"id": "e1", "start": "2026-11-25T10:00:00+01:00", "count": "12", "flag": True, "title": "x"},
                                         {"id": 7, "start": "soon", "count": 1.5, "flag": "yes"}, {"title": "no id"}]}}
n += 1
got = mapping.apply_mapping(m, ans, 500)
want = ("c2", [("e1", {"t": "2026-11-25T09:00:00Z", "n": 12, "ok": True, "s": "x"}, []), ("7", {}, ["t", "n", "ok"])], 0)
if got != want: bad += 1; print("  RED mapping: %s" % (got,))
# a bare [*] reads an answer whose root is the array (many REST lists answer a bare JSON array)
MR = {"kind": "Mapping", "each": "[*]", "key": "id", "node": {"in": "@seed:x", "kind": "E", "match": "eid"}, "fields": {"n": "user.name"}}
for e, want in (("[*]", None), ("data[*]", None), ("[*].x", "bad"), ("[*][*]", "bad"), ("x.[*]", "bad"), ("[*]\n", "bad"), ("a[*]\n", "bad")):
    n += 1
    if (check.check("mapping.schema.json#", dict(MR, each=e)) is None) != (want is None): bad += 1; print("  RED each %r" % e)
n += 1
if mapping.apply_mapping(MR, [{"id": "1", "user": {"name": "a"}}, {"id": 2}, {"user": {}}], 500) != (None, [("1", {"n": "a"}, []), ("2", {}, [])], 0):
    bad += 1; print("  RED root each: %s" % (mapping.apply_mapping(MR, [{"id": "1", "user": {"name": "a"}}], 500),))
n += 1
if mapping.apply_mapping(MR, {"id": "1"}, 500)[1] != [] or mapping.apply_mapping(dict(MR, each="data[*]"), [{"id": "1"}], 500)[1] != []:
    bad += 1; print("  RED root each: an object answer has no root list, and a path does not walk into a list")
# tally: the table node's data decides; the code uses whole minutes (a duration rounded up once) and multiplies, exactly.
TB = {"unit": "u", "factors": [{"what": "base", "per_minute": 5000}, {"what": "extra", "per_minute": 3333}, {"what": "window", "per_minute": 2000}],
      "choose": {"inputs": {"phase": {"p1": "count"}, "mode": {"metered": "count", "inclusive": "zero"},
                            "result": {"ok": "count", "failed": "count", "absent": "none"}},
                 "uses": [{"factor": "base"}, {"factor": "extra", "when": {"source": ["own"], "outcome": ["ok"]}}],
                 "window": {"uses": [{"factor": "window"}]}}}
T0, T1 = "2026-07-28T09:55:00.000Z", "2026-07-28T10:05:30.000Z"                                  # 10.5 min -> 11 whole minutes
IN = {"result": "ok", "source": "none", "outcome": "off", "mode": "metered", "phase": "p1"}
M = lambda start=T0, end=T1, only=None, table=TB, variant=None, minutes=None, **kw: totals.tally(table, start, end, {k: v for k, v in dict(IN, **kw).items() if v is not paths.MISSING}, only, variant, minutes)
MM = lambda q, variant="window", minutes=None, start=None, end=None, **kw: totals.tally(TB, start, end, dict(IN, **kw), None, variant, minutes, q)
okm = lambda q, r, a: {"state": "tallied", "microminutes": q, "u_per_minute": r, "total_u": a}
ok_ = lambda m, r, a: {"state": "tallied", "minutes": m, "u_per_minute": r, "total_u": a}
recon = lambda why: {"state": "needs reconciliation", "reason": why, "total_u": 0}
nothing = lambda why: {"state": "nothing", "reason": why, "minutes": 0, "total_u": 0}
X = dict(source="own", outcome="ok")
for got, want, what in (
    (M(), ok_(11, 5000, 55000), "11 min, base only -> 55000"),
    (M(**X), ok_(11, 8333, 91663), "11 min with the extra -> 91663"),
    (M(end="2026-07-28T10:32:10Z", **X), ok_(38, 8333, 316654), "37 min 10 s -> 38 min x 8333"),
    (M(only=["base"], **X), ok_(11, 5000, 55000), "only base"),
    (M(only=["extra"], **X), ok_(11, 3333, 36663), "only the extra"),
    (M(source="own", outcome="failed"), ok_(11, 5000, 55000), "extra's when not met: base only"),
    (M(end="2026-07-28T09:55:00.001Z"), ok_(1, 5000, 5000), "1 ms rounds up to 1 minute"),
    (M(end="2026-07-28T10:01:00Z"), ok_(6, 5000, 30000), "exactly 6 minutes stays 6"),
    (M(mode="inclusive"), ok_(11, 0, 0), "zero: tallied at 0"),
    (M(end=T0), nothing("zero minutes"), "0 s: nothing, 0"),
    (M(start=None, end=None, result="absent"), nothing("result absent"), "none: nothing, 0"),
    (M(start=None, end=None, minutes=120, variant="window"), ok_(120, 2000, 240000), "a variant: 120 min x 2000"),
    (M(start=None, end=None, minutes=0, variant="window"), nothing("zero minutes"), "a variant: 0 min"),
    (M(start=None, end=None, minutes=2 ** 50, variant="window"), recon("the total is over 2^53"), "a total over 2^53 -> needs reconciliation"),
    (M(minutes=5, variant="window"), recon("minutes and times both given"), "minutes and times"),
    (M(start=None, end=None, minutes=2.5, variant="window"), recon("minutes is not a whole number"), "fractional minutes"),
    (M(variant="nope"), recon("the table has no choose"), "an unknown variant"),
    (M(mode="other"), recon("unknown mode"), "a value the table does not list"),
    (M(mode=paths.MISSING), recon("unknown mode"), "an input missing"),
    (M(phase="p2"), recon("unknown phase"), "another phase"),
    (M(end=None), recon("missing times"), "end missing"),
    (M(start="yesterday"), recon("missing times"), "start not a time"),
    (M(start="2026-07-28T09:55:00"), recon("missing times"), "a time without a zone"),
    (M(end="2026-07-28T09:54:00Z"), recon("conflicting times"), "end before start"),
    (M(result="absent"), recon("conflicting times"), "none but has times"),
    (M(table={"unit": "u", "factors": TB["factors"]}), recon("the table has no choose"), "a table without choose"),
    (M(table=dict(TB, factors=[{"what": "base", "per_minute": 5000.5}])), recon("no factor base"), "a fractional factor"),
    (M(table=dict(TB, factors=[{"what": "base", "per_minute": "5000"}])), recon("no factor base"), "a factor that is text"),
    (M(table=dict(TB, factors=[{"what": "base", "per_minute": True}])), recon("no factor base"), "a boolean factor"),
    (M(table=dict(TB, unit="U!")), {"state": "needs reconciliation", "reason": "the table names no plain unit"}, "a unit that is not a plain name"),
    # each time cut to its whole ms first (as a JavaScript Date keeps it), then up to whole minutes once
    (M(start="2026-07-28T09:55:00.000000Z", end="2026-07-28T09:56:00.000500Z"), ok_(1, 5000, 5000), "60 000.5 ms: 1 minute (K2)"),
    (M(start="2026-07-28T09:55:00.000900Z", end="2026-07-28T09:56:00.000100Z"), ok_(1, 5000, 5000), "both truncated: exactly 60 000 ms, 1 minute"),
    (M(start="2026-07-28T09:55:00.000900Z", end="2026-07-28T09:56:00.001000Z"), ok_(2, 5000, 10000), "60 001 ms after truncation: 2 minutes"),
    (M(start="2026-07-28T09:55:00.000100Z", end="2026-07-28T09:55:00.000900Z"), nothing("zero minutes"), "under one ms apart in the same ms: 0"),
    # microminutes, a fractional count: x factors / 10^6, half-up once
    (MM(249), okm(249, 2000, 0), "249 microminutes x 2000: 0.498 -> 0"),
    (MM(250), okm(250, 2000, 1), "250: 0.5 -> 1 (half-up)"),
    (MM(749), okm(749, 2000, 1), "749: 1.498 -> 1"),
    (MM(750), okm(750, 2000, 2), "750: 1.5 -> 2"),
    (MM(1000000), okm(1000000, 2000, 2000), "one minute: 2000"),
    (MM(1000250), okm(1000250, 2000, 2001), "1 000 250: 2000.5 -> 2001"),
    (MM(0), {"state": "nothing", "reason": "zero microminutes", "microminutes": 0, "total_u": 0}, "0 microminutes: nothing"),
    (MM(2.5), recon("microminutes is not a whole number"), "fractional microminutes"),
    (MM(-1), recon("microminutes is not a whole number"), "negative microminutes"),
    (MM(7, minutes=1), recon("microminutes and minutes or times both given"), "microminutes and minutes"),
    (MM(7, start=T0, end=T1), recon("microminutes and minutes or times both given"), "microminutes and times"),
    (MM(1, variant=None, **X), recon("the total is not whole in thousandths of the unit"), "1 x 8333 is not whole in thousandths"),
    (MM(1000, variant=None, **X), okm(1000, 8333, 8), "1000 x 8333 / 10^6 = 8.333 -> 8"),
    (MM(2 ** 50), recon("the total is over 2^53"), "over 2^53"),
):
    n += 1
    if got != want: bad += 1; print("  RED tally %s: %s" % (what, got))
# a multiplied copy, past / future against a clock, only-when-newer, keyed targets with a hop, keyed creates.
ctx = {"fact": {"body": {"whole": 1000, "digits": "250", "neg": "-5", "frac": 12.5, "text": "12a", "exp": 1700000000, "iso": "2026-11-25T10:00:00Z", "bad": "soon"}}}
for got, want, what in (
    (values.value({"copy": "fact.body.whole", "times": 10000}, ctx), (True, 10000000), "1000 x 10000 = 10000000, exactly"),
    (values.value({"copy": "fact.body.digits", "times": 10000}, ctx), (True, 2500000), "a string of digits is a whole number"),
    (values.value({"copy": "fact.body.neg", "times": 10}, ctx), (False, None), "below zero is refused"),
    (values.value({"copy": "fact.body.big", "times": 1000000000}, dict(ctx, fact={"body": {"big": 9007199}})), (True, 9007199000000000), "at most 2^53: kept"),
    (values.value({"copy": "fact.body.big", "times": 1000000000}, dict(ctx, fact={"body": {"big": 9007200}})), (False, None), "over 2^53: refused"),
    (values.value({"copy": "fact.body.frac", "times": 100}, ctx), (False, None), "a fraction is not a whole number"),
    (values.value({"copy": "fact.body.text", "times": 100}, ctx), (False, None), "text is not a whole number"),
    (values.value({"copy": "fact.body.none", "times": 100}, ctx), (False, None), "missing"),
    (language_clock.epoch("2026-11-25T10:00:00"), None, "a time without a zone is not a time"),
    (language_clock.epoch(True), None, "a boolean is not a time"),
):
    n += 1
    if got != want: bad += 1; print("  RED addition %s: %s" % (what, got))
for path, op, clock, want, what in (
    ("exp", "past", 1700000000, True, "past: at the clock counts as past"),
    ("exp", "past", 1699999999, False, "past: one second before is not"),
    ("iso", "future", 1764064799, True, "future: an RFC 3339 time one second ahead"),
    ("bad", "past", 2e9, False, "past: not a time is false"),
    ("gone", "future", 0, False, "future: missing is false"),
):
    n += 1
    if when.holds({"all": [{"path": "fact.body." + path, "op": op}]}, ctx, lambda c=clock: c) != want: bad += 1; print("  RED clock %s" % what)
U1 = "11111111-1111-4111-8111-111111111111"
def step_ok(st):
    try: check._step(st, "step"); return True
    except forms.Bad: return False
K = {"key": {"copy": "fact.body.id"}, "space": U1, "prefix": "entry"}
for st, want, what in (
    ({"action": "create", "in": U1, "key": K, "body": {"kind": "Entry", "v": {"copy": "fact.body.whole", "times": 10000}}}, True, "a keyed create with a multiplied copy"),
    ({"action": "create", "in": U1, "key": dict(K, via="node"), "body": {"kind": "Entry"}}, False, "a keyed create with a hop"),
    ({"action": "link", "src": K, "dst": dict(K, prefix="outside", via="node"), "kind": 109}, True, "a link to the node a key's node points at"),
    ({"action": "write_fact", "on": U1, "body": {"x": {"copy": "fact.body.whole", "times": 3}}}, False, "times that is not a power of ten"),
    ({"action": "write_fact", "on": U1, "body": {"x": {"copy": "fact.body.whole", "times": 10, "as": "int"}}}, False, "a multiplied copy with another key"),
    ({"action": "set_field", "on": K, "field": "status", "value": {"copy": "fact.body.status"}, "newer": {"field": "status_at", "value": {"copy": "fact.body.created"}}}, True, "set only when newer"),
    ({"action": "set_field", "on": K, "field": "status", "value": "x", "newer": {"field": "status", "value": 1}}, False, "newer guarding the field it sets"),
    ({"action": "set_field", "on": K, "field": "status", "value": "x", "newer": {"field": "kind", "value": 1}}, False, "newer on kind"),
    ({"action": "set_field", "on": K, "field": "status", "value": "x", "newer": {"field": "at"}}, False, "newer without a value"),
    ({"action": "set_field", "on": "record", "field": "synced_at", "value": {"now": "time"}}, True, "the time the step runs"),
    ({"action": "set_field", "on": "record", "field": "synced_at", "value": {"now": "date"}}, False, "now that is not time"),
    ({"action": "set_field", "on": "record", "field": "synced_at", "value": {"now": "time", "name": "x"}}, False, "now with another key"),
    ({"action": "write_fact", "on": U1, "body": {"seen": {"now": "time"}}}, True, "the time in a fact body"),
    ({"action": "require", "on": "record", "field": "state", "value": {"now": "time"}}, False, "now where a literal is required"),
    ({"action": "require", "on": "record", "fact": "result", "value": None}, True, "require no fact of a kind"),
    ({"action": "require", "on": "record", "fact": "result", "value": "exists"}, True, "require a fact of a kind"),
    ({"action": "require", "on": "record", "fact": "result", "value": "missing"}, False, "a fact require with another value"),
    ({"action": "require", "on": "record", "fact": "result", "value": False}, False, "a fact require with a literal"),
    ({"action": "require", "on": "record", "fact": "result", "field": "state", "value": None}, False, "a require of a fact and a field"),
    ({"action": "require", "on": "record", "fact": "a.b", "value": None}, False, "a fact kind that is a path"),
    ({"action": "require", "on": "record", "field": "state", "value": None}, True, "a field require is as before"),
):
    n += 1
    if step_ok(st) != want: bad += 1; print("  RED step %s" % what)
for leaf, want, what in (({"path": "fact.body.exp", "op": "past"}, True, "past without a value"), ({"path": "fact.body.exp", "op": "past", "value": 1}, False, "past with a value")):
    n += 1
    try: check._leaf(leaf, "leaf"); ok = True
    except forms.Bad: ok = False
    if ok != want: bad += 1; print("  RED leaf %s" % what)
import datetime, re as _re
n += 1; _ok, _v = values.value({"now": "time"}, {})
_t = datetime.datetime.strptime(_v, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc) if _ok and _re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", str(_v)) else None
if not (_t and abs((datetime.datetime.now(datetime.timezone.utc) - _t).total_seconds()) < 5): bad += 1; print("  RED value now: %r" % (_v,))
# ---- cal.2: self_status, page tokens, a see grant on a mapped fact ----------------------------------------
ATT = [{"email": "x@a", "responseStatus": "accepted"}, {"self": True, "responseStatus": "declined"}]
for x, want, what in ((ATT, (True, "declined"), "self entry"), ([{"responseStatus": "accepted"}], (False, None), "no self entry"),
                      ([{"self": True, "responseStatus": "maybe"}], (False, None), "unknown answer"), ("text", (False, None), "not a list"),
                      ([{"self": True, "responseStatus": "accepted"}, {"self": True, "responseStatus": "declined"}], (False, None), "two self entries")):
    n += 1
    if convert.convert("self_status", x) != want: bad += 1; print("  RED self_status %s: %r" % (what, convert.convert("self_status", x)))
MB = {"kind": "Mapping", "each": "items[*]", "key": "id", "node": {"in": "@seed:connectors:events", "kind": "EventRow", "match": "event_id"},
      "fields": {"event_id": "id", "me": "attendees"}, "as": {"me": "self_status"}, "per_person": True}
for nx, want, what in (({"token": "nextPageToken", "arg": "pageToken"}, True, "token form"), ({"more": "more", "offset": "offset"}, True, "offset form"),
                       ({"token": "nextPageToken", "offset": "x"}, False, "mixed forms"), ({"token": "nextPageToken", "arg": "session_cookie"}, False, "cookie arg")):
    n += 1
    if (check.check_mapping(dict(MB, next=nx)) is None) != want: bad += 1; print("  RED next %s: %s" % (what, check.check_mapping(dict(MB, next=nx))))
mt = dict(MB, next={"token": "nextPageToken", "arg": "pageToken"})
for ans, want in (({"items": [1, 2], "nextPageToken": "abc"}, ((True, 2), "abc")), ({"items": [1], "nextPageToken": ""}, ((False, 1), None)), ({"items": []}, ((False, 0), None))):
    n += 1
    if (mapping.more_of(mt, ans), mapping.next_token(mt, ans)) != want: bad += 1; print("  RED more_of token %r" % ans)
# keyset (last form): the next piece goes on from the last item's value; `more` optional
for nx, want, what in (({"last": "timestamp", "arg": "after"}, True, "last form"), ({"last": "timestamp", "arg": "after", "more": "next", "limit": 3, "resume": True}, True, "last form, all keys"),
                       ({"last": "timestamp", "arg": "after", "offset": "o"}, False, "last mixed with offset"),
                       ({"last": "timestamp"}, False, "last without arg"), ({"last": "items[0]", "arg": "after"}, False, "an index in last"),
                       ({"last": "timestamp", "arg": "session_cookie"}, False, "cookie arg"), ({"last": "timestamp", "arg": "after", "more": 1}, False, "more not a path")):
    n += 1
    if (check.check_mapping(dict(MB, next=nx)) is None) != want: bad += 1; print("  RED next %s: %s" % (what, check.check_mapping(dict(MB, next=nx))))
ml = dict(MB, next={"last": "timestamp", "arg": "after", "more": "next"}); mn = dict(MB, next={"last": "seq", "arg": "after"})
for m, ans, want in ((ml, {"items": [{"timestamp": "t1"}, {"timestamp": "t2"}], "next": "https://x/?after=t2"}, ((True, 2), "t2")),
                     (ml, {"items": [{"timestamp": "t1"}], "next": None}, ((False, 1), None)),
                     (ml, {"items": [{"timestamp": "t1"}]}, ((False, 1), None)),
                     (ml, {"items": [], "next": "u"}, ((False, 0), None)),
                     (ml, {"items": [{"timestamp": "t1"}, {"other": 1}], "next": "u"}, ((False, 2), None)),
                     (ml, {"items": [{"timestamp": ""}], "next": "u"}, ((False, 1), None)),
                     (mn, {"items": [{"seq": 5}, {"seq": 9}]}, ((True, 2), "9")),
                     (mn, {"items": [{"seq": True}]}, ((False, 1), None)),
                     (mn, {"items": []}, ((False, 0), None)),
                     (dict(mn, each="[*]"), [{"seq": 5}, {"seq": 9}], ((True, 2), "9")),
                     (dict(mn, each="[*]"), [], ((False, 0), None))):
    n += 1
    if (mapping.more_of(m, ans), mapping.next_token(m, ans)) != want: bad += 1; print("  RED more_of last %r: %r" % (ans, (mapping.more_of(m, ans), mapping.next_token(m, ans))))
n += 1
if mapping.apply_mapping(MB, {"items": [{"id": "e1", "attendees": ATT}]}, 500)[1] != [("e1", {"event_id": "e1", "me": "declined"}, [])]: bad += 1; print("  RED apply self_status")
GA = {"kind": "Automation", "name": "g", "run_as": "11111111-1111-4111-8111-111111111111", "scope": "@seed:connectors:scope",
      "trigger": {"on": "fact", "kind": "CalendarRow", "fact_kind": "mapped"},
      "steps": [{"action": "grant", "on": "record", "to": {"account_group": {"copy": "fact.fields.person"}}, "kind": "see"}]}
for b, want, what in ((GA, True, "mapped, to fact.fields.person"),
                      (dict(GA, steps=[dict(GA["steps"][0], to={"account_group": {"copy": "fact.fields.title"}})]), False, "mapped, to an answer field"),
                      (dict(GA, trigger={"on": "fact", "kind": "CalendarRow", "fact_kind": "edited"}), False, "another fact kind"),
                      (dict(GA, trigger={"on": "fact", "kind": "Connection", "fact_kind": "hook"}, steps=[dict(GA["steps"][0], to={"account_group": {"copy": "fact.body.person"}})]), True, "hook, as before")):
    n += 1
    if (check.check_automation(b) is None) != want: bad += 1; print("  RED grant %s: %s" % (what, check.check_automation(b)))
# ---- link and link_word, by the mapping's own links (host, path prefix, word) -----------------------------------------
LK = [{"host": "a.example", "path": "/j/", "word": "alpha"}, {"host": "b.example", "path": "/m/", "word": "beta", "sub": True},
      {"host": "c.example", "path": "/", "word": "gamma"}]
EPS = [{"entryPointType": "phone", "uri": "tel:+1-555"}, {"entryPointType": "more", "uri": "https://x.example/info"},
       {"entryPointType": "video", "uri": "https://eu2.b.example/m/77?k=v"}]
for c, x, want, what in (("link", "see https://x.example/a then https://a.example/j/123?p=9.", (True, "https://a.example/j/123?p=9"), "the first named link in a text, not the first link"),
                         ("link_word", "see https://x.example/a then https://a.example/j/123?p=9.", (True, "alpha"), "its word"),
                         ("link", EPS, (True, "https://eu2.b.example/m/77?k=v"), "in a list of objects, by sub"),
                         ("link_word", EPS, (True, "beta"), "the word of a sub host"),
                         ("link", "https://b.example.evil.example/m/1", (False, None), "a host that only starts like one"),
                         ("link", "https://xa.example/j/1", (False, None), "one more label in front, without sub"),
                         ("link", "https://a.example/u/1", (False, None), "another path"),
                         ("link", "http://a.example/j/1", (False, None), "not https"),
                         ("link", "https://A.EXAMPLE:443/j/5", (True, "https://A.EXAMPLE:443/j/5"), "host case and a port"),
                         ("link", 42, (False, None), "not a text"),
                         ("link", "https://c.example/ and https://c.example", (False, None), "nothing after the path: a bare host, not a link"),
                         ("link", {"a": ["https://x.example/", {"b": "https://c.example/room"}]}, (True, "https://c.example/room"), "nested")):
    n += 1
    if convert.convert(c, x, LK) != want: bad += 1; print("  RED %s %s: %r" % (c, what, convert.convert(c, x, LK)))
n += 1
if convert.convert("link", "https://a.example/j/1", None) != (False, None): bad += 1; print("  RED link without links")
ML = {"kind": "Mapping", "each": "items[*]", "key": "id", "node": {"in": "@seed:t:items", "kind": "Item", "match": "item_id"},
      "fields": {"item_id": "id", "u": "conf.points", "w": "conf.points", "d": "text"}, "as": {"u": "link", "w": "link_word", "d": "link"}, "links": LK}
for m, want, what in ((ML, True, "links and both converters"), ({k: v for k, v in ML.items() if k != "links"}, False, "link without links"),
                      (dict(ML, links=[]), False, "no entry"), (dict(ML, links=[dict(LK[0], host="a.*")]), False, "a pattern as a host"),
                      (dict(ML, links=[dict(LK[0], path="j/")]), False, "a path without /"), (dict(ML, links=[dict(LK[0], find="x")]), False, "an unknown key"),
                      (dict(ML, links=[dict(LK[0], sub="yes")]), False, "sub not a boolean"), (dict(ML, links=[dict(LK[0], word="two words")]), False, "a word with a space")):
    n += 1
    got_s = check.check_mapping(m) is None
    try: check._mapping(m); got_w = True
    except forms.Bad: got_w = False
    if got_s != want or got_w != want: bad += 1; print("  RED links %s: schema %s worker %s" % (what, check.check_mapping(m), got_w))
n += 1
r = mapping.apply_mapping(ML, {"items": [{"id": "e1", "conf": {"points": EPS}, "text": "no link here https://x.example/"}]}, 500)[1]
if r != [("e1", {"item_id": "e1", "u": "https://eu2.b.example/m/77?k=v", "w": "beta"}, ["d"])]: bad += 1; print("  RED apply link: %r" % (r,))
# ---- a step's link copy (hosts, path_prefix) and the mapping's int_list ------------------------------------------------
AN = {"answer": {"anchors": [{"href": "https://www.linkedin.com/in/someone", "text": "me"}, {"href": "https://x.com/vexa_ai"},
                             {"href": "https://www.linkedin.com/company/vexa-ai/", "text": "us"}, {"href": "https://github.com/Vexa-ai"},
                             {"href": "https://github.com.evil.example/a"}], "t": "no link"}}
for v, want, what in (({"copy": "answer.anchors", "as": "link", "hosts": ["linkedin.com"], "path_prefix": "/company/"}, (True, "https://www.linkedin.com/company/vexa-ai/"), "a subdomain, past the prefix, not the /in/ link before it"),
                      ({"copy": "answer.anchors", "as": "link", "hosts": ["linkedin.com"]}, (True, "https://www.linkedin.com/in/someone"), "no prefix: the first"),
                      ({"copy": "answer.anchors", "as": "link", "hosts": ["github.com", "x.com"]}, (True, "https://x.com/vexa_ai"), "the first in order, of either host"),
                      ({"copy": "answer.anchors", "as": "link", "hosts": ["gitlab.com"]}, (False, None), "none on the host: absent"),
                      ({"copy": "answer.t", "as": "link", "hosts": ["github.com"]}, (False, None), "no link in the text: absent"),
                      ({"copy": "answer.none", "as": "link", "hosts": ["github.com"]}, (False, None), "a missing path: absent")):
    n += 1
    if values.value(v, AN) != want: bad += 1; print("  RED link copy %s: %r" % (what, values.value(v, AN)))
# ---- a step's at_host copy: the host after a text's one @, lowercased, or absent ------------------------------------------------
EM = {"record": {"a": "Ana.Lee@Example.COM", "b": "x@sub.Example.co.uk", "c": "  ana@b.example ", "d": "no-at.example", "e": "a@b@c.example",
                 "f": "@b.example", "g": "a@", "h": "a@localhost", "i": "a b@c.example", "j": 7, "k": "a@-b.example", "l": "a@b.example/x"}}
for path, want, what in (("record.a", (True, "example.com"), "lowercased"), ("record.b", (True, "sub.example.co.uk"), "a subdomain, as it is"),
                         ("record.c", (True, "b.example"), "spaces round it"), ("record.d", (False, None), "no @: absent"),
                         ("record.e", (False, None), "two @: absent"), ("record.f", (False, None), "nothing before the @: absent"),
                         ("record.g", (False, None), "nothing after the @: absent"), ("record.h", (False, None), "one label: absent"),
                         ("record.i", (False, None), "a space before the @: absent"), ("record.j", (False, None), "not a text: absent"),
                         ("record.k", (False, None), "not a host name: absent"), ("record.l", (False, None), "a path after it: absent"),
                         ("record.none", (False, None), "a missing path: absent")):
    n += 1
    got = values.value({"copy": path, "as": "at_host"}, EM)
    if got != want: bad += 1; print("  RED at_host %s: %r" % (what, got))
for step, ok, what in (({"action": "set_field", "on": "record", "field": "host", "value": {"copy": "record.t", "as": "at_host"}}, True, "a set_field"),
                       ({"action": "set_field", "on": "record", "field": "host", "value": {"copy": "record.t", "as": "at_host", "hosts": ["a.example"]}}, False, "with hosts")):
    n += 1
    body = {"kind": "Automation", "name": "keep it", "run_as": "11111111-1111-4111-8111-111111111111", "scope": "33333333-3333-4333-8333-333333333333",
            "trigger": {"on": "create", "kind": "Thing"}, "steps": [step]}
    got = check.check_automation(body) is None
    if got != ok: bad += 1; print("  RED at_host check %s: %r" % (what, check.check_automation(body)))
for x, want, what in (([3, 0, "7", 2.0], (True, [3, 0, 7, 2]), "whole numbers as int reads them"), ([], (True, []), "empty"),
                      ([1, True], (False, None), "a boolean is no number"), ([1, 1.5], (False, None), "a fraction"),
                      (list(range(65)), (False, None), "65: more than 64"), (list(range(64)), (True, list(range(64))), "64"),
                      ("1,2", (False, None), "a text"), ([[1]], (False, None), "a list in the list")):
    n += 1
    if convert.convert("int_list", x) != want: bad += 1; print("  RED int_list %s: %r" % (what, convert.convert("int_list", x)))
MW = {"kind": "Mapping", "each": "users[*]", "key": "id", "node": {"in": "@seed:t:items", "kind": "Item", "match": "item_id"},
      "fields": {"item_id": "id", "weeks": "weeks"}, "as": {"weeks": "int_list"}}
n += 1
r = mapping.apply_mapping(MW, {"users": [{"id": "1", "weeks": [2, 1, 0]}, {"id": "2", "weeks": "x"}]}, 500)[1]
if r != [("1", {"item_id": "1", "weeks": [2, 1, 0]}, []), ("2", {"item_id": "2"}, ["weeks"])]: bad += 1; print("  RED apply int_list: %r" % (r,))
# ---- the Limits record: the numbers live in the operator's record, never here --------------------------------------------
SEEDED = json.loads(open(os.path.join(BRAIN, "core", "bootstrap.sql")).read().split("$limits$")[1])   # the record a fresh install writes
LIM, CEIL, why = limits.check(SEEDED)
n += 1
if why: bad += 1; print("  RED the seeded Limits record does not fit limits.check: %s" % why)
for g in sorted(glob.glob(ROOT + "/automation.v1/limits/*.json")):   # once the shape's refusals; now the record's
    d = json.load(open(g)); n += 1
    shape, within = check.check(d["schema"], d["value"]), bounds.within(d["value"], LIM, CEIL) if check.check(d["schema"], d["value"]) is None else None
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
    shape = check.check_automation(b); got = shape is None and bounds.within(b, lim, ceil) is None
    if got != want: bad += 1; print("  RED limits %s: shape %s, within %s" % (what, shape, bounds.within(b, lim, ceil)))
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
    if (check.check("automation.schema.json#", b) is None) != want or steps.own_person_slot(b) != want:
        bad += 1; print("  RED R23: in.grant %s against for_each.grant svc-x: want %s" % (g, "accept" if want else "refuse"))
print("automations: %d checked, %d wrong" % (n, bad))
sys.exit(1 if bad else 0)
