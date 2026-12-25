"""The op epoch, and one clock per run. epoch(x): a time as whole Unix seconds, through
automations.epoch, absent for anything that is no time. A run (worker.run) reads the clock once, after the record is read and before
the when: the when, every {now}, now_plus and epoch({now}) and reduce's age_over use it; a step tried again keeps it; the item claimed
again reads its own. Outside a run each evaluation reads this process's clock once."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.language import check as language_check
from core.api.language import clock
from core.api.language import forms
from core.api.language import mapping
from core.api.language.ops import core
from core.api.language import values
from core.api.language import when
from core.api.records import nodes
from core.api.request import errors
from core.api.runs import steps as runs_steps
from core.api.runs import step_values
from core.api.runs import worker
from core.tests.api.stand_in import stand_in, library
import contextlib, datetime, io, json, os, sys
HERE = os.path.join(BRAIN, "core", "tests"); 

failed = 0
def check(name, ok):
    global failed
    print(("ok   " if ok else "FAIL ") + name); failed += 0 if ok else 1

op = lambda name, *args: {"op": name, "args": list(args)}
g = lambda p: op("get", p)
NO = (False, None)

# ---- epoch ----
TIMES = ["2026-12-15T18:00:00Z", "2026-12-15T18:00:00.999999Z", "2026-12-15T21:00:00+03:00", "1969-12-31T23:59:59.5Z", "1970-01-01T00:00:00Z",
         "2026-12-15T18:00:00", "2026-12-15", "2026-12-15T18:00:00.1234567Z", "2026-13-01T00:00:00Z", "", "soon", "1765821600",
         0, 1765821600, -5, 2 ** 53, 2 ** 53 + 1, 10 ** 400, 1.5, 1.0, True, False, None, [], {}, ["2026-12-15T18:00:00Z"]]
import math
def want(x):
    if isinstance(x, int) and not isinstance(x, bool): return (True, x) if abs(x) <= 2 ** 53 else NO
    e = clock.epoch(x) if isinstance(x, str) else None
    return NO if e is None else (True, math.floor(e))
for x in TIMES:
    got = values.value(op("epoch", g("record.x")), {"record": {"x": x}})
    check("epoch %s is automations.epoch, whole" % (repr(x)[:40]), got == want(x) and type(got[1]) is type(want(x)[1]))
check("epoch: an absent field is absent", values.value(op("epoch", g("record.x")), {"record": {}}) == NO)
check("epoch: a half second before 1970 rounds down", values.value(op("epoch", "1969-12-31T23:59:59.5Z"), {}) == (True, -1))
check("epoch: two zones, one time", values.value(op("epoch", TIMES[0]), {}) == values.value(op("epoch", TIMES[2]), {}) == (True, 1797357600))
check("epoch(time_of(n)) == n", values.value(op("epoch", op("time_of", 1765700000)), {}) == (True, 1765700000))
check("epoch takes one arg", language_check.check_automation is not None and core.ARITY["epoch"] == (1, 1))
t = json.load(open(os.path.join(HERE, "..", "..", "shared", "contracts", "language.v2", "words.schema.json")))["$defs"]["op_call"]
names = {n for b in t["anyOf"] for n in b["properties"]["op"].get("enum", [b["properties"]["op"].get("const")])}
check("language.v2 names exactly the code's ops", names == set(core.ARITY))

older = {"all": [op("lt", op("epoch", g("record.at")), op("sub", op("epoch", {"now": "time"}), 86400))]}
when._when(older, 1, "when")
iso = lambda t: datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
T0 = 1797357600.75
check("older than a day: met, not met, and never on a missing or bad time",
      [when.holds(older, {"record": r}, lambda: T0) for r in ({"at": iso(T0 - 86402)}, {"at": iso(T0 - 86400)}, {}, {"at": "soon"}, {"at": None})] == [True, False, False, False, False])
check("epoch({now}) reads the clock: a fingerprint keeps its template", core.uses_clock(op("epoch", {"now": "time"})) and not core.uses_clock(op("epoch", g("record.at"))))

# ---- one clock: value and holds read the ctx's ----
real = datetime
def clocks(m):
    for folder in ("language", "runs"): library(folder, "datetime", m)
class Moving(datetime.datetime):              # a process clock that moves an hour at every read
    reads = 0
    @classmethod
    def now(cls, tz=None):
        cls.reads += 1
        return datetime.datetime.fromtimestamp(T0 + 3600 * cls.reads, tz)
import types
Mod = types.SimpleNamespace(datetime=Moving, timedelta=datetime.timedelta, timezone=datetime.timezone)
@contextlib.contextmanager
def moving():
    Moving.reads = 0; clocks(Mod)
    try: yield
    finally: clocks(real)

FORMS = [{"now": "time"}, op("now_plus", 0), op("time_of", op("epoch", {"now": "time"})), op("time_of", op("epoch", op("now_plus", 0)))]
with moving():
    got = {values.value(f, {"_clock": T0}) for f in FORMS}
    check("{now}, now_plus(0) and epoch of each: the run's one time, the process clock never read", got == {(True, iso(T0))} and Moving.reads == 0)
    check("{now, plus_*} count from it", values.value({"now": "time", "plus_minutes": 5}, {"_clock": T0}) == (True, iso(T0 + 300))
          and values.value({"now": "time", "plus_days": 2}, {"_clock": T0}) == (True, iso(T0 + 2 * 86400)))
    w = {"all": [{"path": "record.x", "op": "past"}, op("eq", {"now": "time"}, op("now_plus", 0)), op("eq", {"now": "time"}, iso(T0))]}
    check("a when in a run: the run's clock, never the process's", when.holds(w, {"record": {"x": iso(T0)}, "_clock": T0}) and Moving.reads == 0)
    ctx = {"record": {"x": iso(T0)}}
    w2 = {"all": [op("eq", {"now": "time"}, op("now_plus", 0)), op("eq", {"now": "time"}, op("time_of", op("epoch", {"now": "time"})))]}
    check("a when outside a run: its own clock, read once, and the ctx is not changed", when.holds(w2, ctx) and Moving.reads == 1 and "_clock" not in ctx)
    check("an explicit clock wins", when.holds({"all": [op("eq", {"now": "time"}, iso(T0 + 60))]}, {"_clock": T0}, lambda: T0 + 60))
    check("no path names the clock", values.value({"copy": "_clock"}, {}) == NO and not forms.PATH.match("_clock.x") and not forms.PATH.match("_clock"))

MAPS = {"kind": "Mapping", "each": "rows[*]", "key": "id", "node": {"in": "@seed:x", "kind": "E", "match": "eid"}, "fields": {"at": op("now_plus", 0)}}
two = {"rows": [{"id": 1}, {"id": 2}]}
with moving():
    run_at = clock.clock_of({"_clock": T0})
    for f in (mapping.apply_mapping, mapping.apply_fields):
        check("a mapping in a run: every item reads the run's clock", {r[1]["at"] for r in f(MAPS, two, 10, run_at)[1]} == {iso(T0)} and Moving.reads == 0)

# ---- the worker: one run, one time; a retry of the item, its own ----
with contextlib.redirect_stdout(io.StringIO()):
    pass
src = "\n".join(open(os.path.join(BRAIN, "core", "api", "runs", f)).read() for f in sorted(os.listdir(os.path.join(BRAIN, "core", "api", "runs"))) if f.endswith(".py"))
check("only run sets the clock", src.count('ctx["_clock"]') == 1 and src.count('"_clock"') == 1)

ME, NODE, AID, ITEM = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222", "33333333-3333-4333-8333-333333333333", "44444444-4444-4444-8444-444444444444"
seen, whens = [], []
steps = [{"action": "write_fact", "on": "record", "body": {"kind": "t", "at": {"now": "time"}, "e": op("epoch", {"now": "time"})}},
         {"action": "write_fact", "on": "record", "body": {"kind": "t", "at": op("now_plus", 0)}}]
auto = {"kind": "Automation", "name": "t", "run_as": ME, "trigger": {"on": "change"}, "when": {"all": [op("eq", op("now_plus", 0), {"now": "time"})]}, "steps": steps}
class Stop(Exception): pass
class Fake(worker.Worker):
    def __init__(s): s.autos = {AID: {"id": AID, "rev": 1, "body": auto}}; s.eff = {AID: {"x": 1}}; s.op = ME; s.wid = ME; s.run_failed = {}; s.begun = set()
    def fresh(s, *a): return {"id": "c", "by": ME, "seen": []}
    def last_run(s, *a, **k): pass
    def step(s, i, st, ctx, ab, aid, item, cause):
        seen.append((i, ctx["_clock"], step_values.fill(st["body"], ctx)))
        if s.trip: s.trip = False; raise errors.Fail(409, "stale edit", reason="stale_revision")
class Fail(Exception):
    def __init__(s, status, text="", reason=None): super().__init__(text); s.status, s.text, s.extra = status, text, {"reason": reason}
stand_in(types.SimpleNamespace(Fail=Fail, seedkeys=None))
keep = nodes.node_or_none, clock.now_text
nodes.node_or_none = lambda me, nid, *a: {"id": nid, "rev": 1, "body": {"kind": "X"}}
ib = {"automation": AID, "depth": 1, "input": {"node": NODE, "on": "each"}}
try:
    with moving():
        f = Fake(); f.trip = True
        r1 = f.run(ITEM, ib); one = list(seen); seen.clear(); n1 = Moving.reads
        f.trip = False; r2 = f.run(ITEM, ib); two = list(seen)
finally: nodes.node_or_none, clock.now_text = keep
check("the run ended ok", r1.get("ok") is True and r2.get("ok") is True)
check("the step tried again and both steps: one clock", [i for i, *_ in one] == [0, 0, 1] and len({c for _, c, _ in one}) == 1)
check("every time written in the run is that one", {b["at"] for *_, b in one} == {iso(one[0][1])} and one[0][2]["e"] == int(one[0][1] // 1))
check("the item run again reads a later time", two[0][1] > one[0][1] and {b["at"] for *_, b in two} == {iso(two[0][1])})

# ---- reduce's age_over reads the run's clock ----
st = {"action": "reduce", "where": {"age_over": {"time": "at", "span": "s"}}, "agg": "count", "unreadable": "skip", "default": 0, "write": "n", "link": 100}
class R(Fake):
    def linked_bodies(s, st, nid, me): return [{"at": iso(T0 - 100), "s": 60}, {"at": iso(T0 - 10), "s": 60}], {"rev": 1, "body": {"n": None}}
wrote = []; act = runs_steps.act; runs_steps.act = lambda me, ops, cause: wrote.append(ops[0]["body"]["n"])
try: R().reduce(st, NODE, ME, lambda: None, T0); R().reduce(st, NODE, ME, lambda: None, T0 + 100)
finally: runs_steps.act = act
check("age_over counts from the run's clock", wrote == [1, 2])

print("one clock: %s" % ("all ok" if not failed else "%d FAILED" % failed)); sys.exit(1 if failed else 0)
