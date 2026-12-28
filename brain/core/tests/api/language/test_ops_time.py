"""Seam A's time and aggregate ops (core/api/language/times.py), through automations.value as a
package's tree runs them: each op, its edges (absent, never a guess), the year-3000 bound, the SQL reading of null, and that none of them
reads the clock."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.language import check as language_check
from core.api.language import op_size
from core.api.language import ops as core
from core.api.language import times
from core.api.language import values
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import json, os, sys
HERE = os.path.join(BRAIN, "core", "tests"); 

failed = 0
def check(name, ok):
    global failed
    print(("ok   " if ok else "FAIL ") + name); failed += 0 if ok else 1

op = lambda name, *args: {"op": name, "args": list(args)}
g = lambda p: op("get", p)
items = [{"n": 3, "who": "a", "at": "2026-12-16T10:00:00Z", "deep": {"v": 1}}, {"n": None, "who": "b", "at": 1797357600},
         {"who": "a", "at": "soon"}, {"n": 4, "who": None, "at": "2026-12-16T12:00:00+03:00"}, {"n": 5, "who": 1, "at": "2026-12-16T09:00:00Z"},
         "not an item", {"n": 6, "who": 1.0}]
ctx = {"record": {"items": items, "t": "2026-01-31T13:45:59Z", "e": 1769867159}, "prev": {}, "fact": None, "node": None}
V = lambda x: values.value(x, ctx)
NO = (False, None)
for x, want in (
    # time
    (op("time_add", "2026-12-31T23:59:59Z", 1), "2027-01-01T00:00:00Z"), (op("time_add", 0, -1), None), (op("time_add", 1, 1.5), None),
    (op("time_add", g("record.e"), 60), "2026-01-31T13:46:59Z"), (op("time_add", "2999-12-31T23:59:59Z", 1), None), (op("time_add", "soon", 1), None),
    (op("time_add", "2026-12-16T12:00:00+03:00", 0), "2026-12-16T09:00:00Z"), (op("time_add", True, 1), None),
    (op("time_add_months", g("record.t"), 1), "2026-02-28T13:45:59Z"), (op("time_add_months", "2028-01-31T00:00:00Z", 1), "2028-02-29T00:00:00Z"),
    (op("time_add_months", "2026-03-31T00:00:00Z", -1), "2026-02-28T00:00:00Z"), (op("time_add_months", "2026-12-15T08:00:00Z", 1), "2027-01-15T08:00:00Z"),
    (op("time_add_months", "2026-01-15T08:00:00Z", -13), "2024-12-15T08:00:00Z"), (op("time_add_months", 0, -1), None),
    (op("time_add_months", 0, 12001), None), (op("time_add_months", "2999-12-01T00:00:00Z", 1), None),
    (op("time_diff", "2026-12-16T10:00:00Z", "2026-12-16T09:00:00Z"), 3600), (op("time_diff", 0, 60), -60), (op("time_diff", 0, "x"), None),
    (op("time_trunc", g("record.t"), "minute"), "2026-01-31T13:45:00Z"), (op("time_trunc", g("record.t"), "hour"), "2026-01-31T13:00:00Z"),
    (op("time_trunc", g("record.t"), "day"), "2026-01-31T00:00:00Z"), (op("time_trunc", g("record.t"), "week"), "2026-01-26T00:00:00Z"),
    (op("time_trunc", "2026-02-01T05:00:00Z", "week"), "2026-01-26T00:00:00Z"), (op("time_trunc", g("record.t"), "month"), "2026-01-01T00:00:00Z"),
    (op("time_trunc", g("record.t"), "year"), "2026-01-01T00:00:00Z"), (op("time_trunc", g("record.t"), "second"), None),
    (op("time_trunc", "1970-01-01T00:00:00Z", "week"), None),
    (op("time_part", g("record.t"), "year"), 2026), (op("time_part", g("record.t"), "month"), 1), (op("time_part", g("record.t"), "day"), 31),
    (op("time_part", g("record.t"), "hour"), 13), (op("time_part", g("record.t"), "minute"), 45), (op("time_part", g("record.t"), "second"), 59),
    (op("time_part", g("record.t"), "weekday"), 6), (op("time_part", "2026-12-20T00:00:00Z", "weekday"), 7),
    (op("time_part", g("record.t"), "yearday"), 31), (op("time_part", "2027-01-01T00:00:00Z", "isoweek"), 53),
    (op("time_part", g("record.t"), "tzinfo"), None), (op("time_part", g("record.t"), "Year"), None),
    # aggregates
    (op("count_by", g("record.items"), "n"), 4), (op("count_by", g("record.items"), "who"), 5), (op("count_by", [], "n"), 0),
    (op("count_by", g("record.items"), "deep.v"), 1), (op("count_by", "x", "n"), None), (op("count_by", g("record.items"), "bad path!"), None),
    (op("count_by", g("record.items"), "n\n"), None),
    (op("sum_by", g("record.items"), "n"), 18), (op("sum_by", [], "n"), 0), (op("sum_by", [{"n": "2"}], "n"), None),
    (op("sum_by", [{"n": 2 ** 53}, {"n": 1}], "n"), None), (op("sum_by", [{"n": True}], "n"), None),
    (op("max_by", g("record.items"), "n"), 6), (op("min_by", g("record.items"), "n"), 3), (op("max_by", [{"w": "b"}, {"w": "a"}], "w"), "b"),
    (op("max_by", [{"w": "b"}, {"w": 1}], "w"), None), (op("min_by", [], "w"), None), (op("min_by", [{"w": None}], "w"), None),
    (op("latest_by", g("record.items"), "at"), items[0]), (op("latest_by", items[:1] + items[3:5], "at"), items[0]),
    (op("latest_by", [{"at": "soon"}, {"at": True}], "at"), None), (op("latest_by", [{"at": 5}, {"at": 5, "x": 1}], "at"), {"at": 5}),
    (op("group_count", g("record.items"), "who"), [{"key": "a", "count": 2}, {"key": "b", "count": 1}, {"key": None, "count": 2}, {"key": 1, "count": 2}]),
    (op("group_count", [{"k": True}, {"k": 1}], "k"), [{"key": True, "count": 1}, {"key": 1, "count": 1}]),
    (op("group_count", [{"k": [1]}], "k"), None), (op("group_count", [], "k"), []),
    # nesting with the rest of the set
    (op("time_diff", op("time_trunc", g("record.t"), "day"), op("time_add_months", op("time_trunc", g("record.t"), "day"), -1)), 31 * 86400),
    (op("sum_by", op("slice", g("record.items"), 0, 2), "n"), 3),
):
    got = V(x)
    check("%s %s -> %s" % (x["op"], json.dumps(x["args"])[:70], json.dumps(want)[:60]), got == ((True, want) if want is not None else NO))

# a result the op makes is the type it names
check("time_part answers a whole number", type(V(op("time_part", g("record.t"), "year"))[1]) is int)
check("sum of a group_count's counts is every item that is an object", V(op("sum_by", op("group_count", g("record.items"), "who"), "count")) == (True, 7))

# one fixed set: these ops are in it, once, and none reads the clock
for n in times.ARITY:
    check("%s is in the one fixed set with its arity" % n, core.ARITY.get(n) == times.ARITY[n] and n in core.OPS)
    check("%s reads no clock" % n, not core.uses_clock(op(n, g("record.t"), "day")))
check("every op here has a run", set(times.OPS) == set(times.ARITY))
check("every literal arg names an op here", set(times.LITERAL_ARGS) <= set(times.ARITY))
check("the checker takes each op in an automation's value", all(
    (lambda: (language_check._value(op(n, g("record.items"), "n" if times.LITERAL_ARGS.get(n, {}).get(1) == "path" else times.LITERAL_ARGS.get(n, {}).get(1, (1,))[0], *(["UTC"] * (times.ARITY[n][0] - 2))), "v"), True)[1])()
    for n in times.ARITY))

# local time: the day and clock of a moment in a named zone, and back; the skipped and the repeated hour
Z = "Europe/Lisbon"
for x, want in (
    (op("local_day", "2026-07-01T23:30:00Z", Z), "2026-07-02"), (op("local_clock", "2026-07-01T23:30:00Z", Z), "00:30"),
    (op("local_day", "2026-07-01T03:00:00Z", "America/New_York"), "2026-06-30"),
    (op("local_time", "2026-07-02", "00:30", Z), "2026-07-01T23:30:00Z"),
    (op("local_time", "2026-03-29", "01:30", Z), "2026-03-29T01:30:00Z"),      # skipped: 01:00 to 02:00 is not there, so 02:30 by the clock
    (op("local_clock", op("local_time", "2026-03-29", "01:30", Z), Z), "02:30"),
    (op("local_time", "2026-10-25", "01:30", Z), "2026-10-25T00:30:00Z"),      # repeated: the first of the two
    (op("local_clock", "2026-10-25T01:30:00Z", Z), "01:30"),                   # the second reads the same clock
    (op("local_day", "soon", Z), None), (op("local_day", "2026-07-01T00:00:00Z", "Europe/Nowhere"), None),
    (op("local_day", "2026-07-01T00:00:00Z", "../etc/passwd"), None), (op("local_time", "2026-02-30", "09:00", Z), None),
    (op("local_time", "2026-02-20", "9:00", Z), None),
):
    got = V(x)
    check("%s %s -> %s" % (x["op"], json.dumps(x["args"])[:70], want), got == ((True, want) if want is not None else NO))
check("an over-large list is absent", V(op("count_by", [{}] * (op_size.LIST_TOP + 1), "n")) == NO)

print("%s: %d failed" % ("FAIL" if failed else "ok", failed)); sys.exit(1 if failed else 0)
