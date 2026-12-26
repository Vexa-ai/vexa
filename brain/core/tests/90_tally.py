"""tally (core/sql/reading/count.sql) through the door's own code: core/api/reads.py's tally and find, loaded by path (as
55_find.py loads them) and run against core_tally and core_find as core_app, with the server's few helpers stood in by S below.
1. Sight: tally counts exactly the rows find answers, for each caller: a row the caller may not see, one whose grant expired and an
   ended row are never counted; the same where, every row read to the end by find, gives the same count.
2. Buckets: hour, day, week (each bucket a Monday) and month (each the 1st), UTC; every bucket of the window, empty ones with n 0,
   one bucket apart; each row in the bucket of its own time; rows outside the window (before=, within=) not counted; no time: one bucket.
3. split: each condition counted on its own: a row that passes two counts for both, and n is the bucket's total whatever the split.
4. Bounds: more than 400 buckets is 400 bucket_ceiling (400 answer); more than 8 split conditions is refused; past find_sort_nodes rows read
   the answer is partial: true with scanned the rows read, never a silent cut; below it partial is false and every row counted.
5. A bad where is refused as find refuses it (the same status and words); a bad part names its place.
6. No app words: shared/checks/gates/coremin passes on the tree (the core names no package, kind or product).
7. of + agg (count, sum, least, most, latest) answer v beside n and split_v beside split, exact (a whole sum an int, any
   other a string), a missing, null or non-number value skipped and counted in skipped; latest by the newest time (ties: greater id),
   with no time newest in find's order; by groups per bucket, the 50 largest kept (ties by value) and the rest folded into other;
   a hidden node is neither counted nor valued nor grouped; with none of of, agg and by the answer is byte for byte the same as
   the plain tally's (and the ten-argument SQL call answers it too); refusals: agg without of, a bad agg, a bad of or by path, more than the cell ceiling.
8. group_by: 1 or 2 fields a landed Kind declares, groups {values, n, hits?} by n; count_where hits per group in where's
   grammar; where filters first; a hidden node is not counted; past TALLY_GROUP_BY groups 400 group_ceiling; an undeclared field,
   a hidden declaration, three fields, a path, or group_by beside time, by, split or of refused; the SQL calls with fewer arguments
   answer the same.
9. One pass: the rights of the records core_find answered are judged once; a whole count reads no record a second time. Only a split over
   facts asks again who may change a record, and a fact kept for those counts for them alone."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import find
from core.api.records import search
from core.api.records import tally as records_tally
from core.tests.api.stand_in import stand_in
import datetime, importlib.util, json, os, subprocess, sys, time, types, uuid
from lib import *


su, app = fresh_db("core_tally"); w = World("core_tally", su, app); C = Checks()


class Fail(Exception):
    def __init__(s, status, msg, **extra): s.status, s.msg, s.extra = status, msg, extra


LIM = {"list_nodes": 1000, "find_scan": 50, "find_sort_nodes": 5000, "get_bytes": 16777216}
def _int(q, k, lo, hi, default):
    v = (q.get(k) or [None])[0]
    return default if v in (None, "") else int(v)
stand_in(types.SimpleNamespace(Fail=Fail, U=lambda x, what="id": str(x), SEE="SELECT core_may_see(%s)", tx=lambda caller: As(app, caller),
                            limit=LIM.__getitem__, _int=_int, kind_of=int, KIND_NAMES={},
                            fit_items=lambda p, v, nxt, room, after, nkey=None: (v, nxt, 0, None), entry_bytes=lambda k, v: 0, _flag=lambda q, k: (q.get(k) or [None])[0] == "1",
                            seedkeys=types.SimpleNamespace(sid=lambda key: str(uuid.uuid5(uuid.NAMESPACE_URL, key))), vouches=lambda by: False, op_wrote=lambda by: False))
search.list_orders = lambda name: []
def q_(**q): return {k: [v if isinstance(v, str) else json.dumps(v)] for k, v in q.items()}
def tally(caller, **q): return records_tally.tally(caller, q_(**q))
def find_all(caller, **q):
    out, cur = [], None
    while True:
        a = find.find(caller, q_(lim="500", **q, **({"cursor": cur} if cur else {}))); out += [r["id"] for r in a["results"]]; cur = a.get("cursor")
        if not cur: return out
def refused(fn):
    try: fn(); return None
    except Fail as e: return (e.status, e.msg, e.extra.get("reason"))
mk = lambda who, body: w.run(who, "SELECT core_node_new(%s)::text", (json.dumps(body),))[0][0]
UTC = datetime.timezone.utc
NOW = datetime.datetime.now(UTC).replace(microsecond=0)
iso = lambda d: d.strftime("%Y-%m-%dT%H:%M:%SZ")
ago = lambda **kw: NOW - datetime.timedelta(**kw)

P = w.person(9001, "owner"); B = w.person(9002, "reader"); X = w.person(9003, "outsider")

# ---- 1. sight -----------------------------------------------------------------------------------------------------------------
rows = [mk(P, {"kind": "Row", "t": iso(ago(hours=i)), "a": i % 2, "b": i % 3 == 0}) for i in range(1, 21)]
for n in rows[:12]: w.link(P, B, n, SEE)
gone = rows[11]; ended = rows[10]
w.must(P, "UPDATE link SET until = now() + interval '1 second' WHERE src = %s AND dst = %s AND kind = 2", (B, gone)); time.sleep(1.2)
w.run(P, "SELECT core_end(%s, 'person')", (ended,))
seen_b = set(find_all(B, kind="Row"))
one = lambda who, **q: tally(who, kind="Row", **q)["buckets"][0]["n"]
C.add("1. the owner's tally is every row it may see (19: one ended), the same as find read to the end", one(P) == len(find_all(P, kind="Row")) == 19,
      (one(P), len(find_all(P, kind="Row"))))
C.add("...the reader counts only the rows granted to it, not the one whose grant expired nor the ended one: as find (10)",
      one(B) == len(seen_b) == 10 and gone not in seen_b and ended not in seen_b, (one(B), len(seen_b)))
C.add("...an outsider who may see none counts 0 and scans 0", tally(X, kind="Row") == {"buckets": [{"at": None, "n": 0, "split": []}], "scanned": 0, "partial": False},
      tally(X, kind="Row"))
wh = {"all": [{"path": "record.a", "op": "eq", "value": 1}]}
C.add("...with a where, each caller's count is find's with the same where", all(one(p, where=wh) == len(find_all(p, kind="Row", where=wh)) for p in (P, B, X)),
      [(one(p, where=wh), len(find_all(p, kind="Row", where=wh))) for p in (P, B, X)])
hid = mk(P, {"kind": "Row", "t": iso(ago(minutes=5))})                         # made after the grants: the reader may not see it
C.add("...a new row the reader may not see moves the owner's count, never the reader's", one(P) == 20 and one(B) == 10)
C.add("...a window counts only what find answers too (past_within 30 h on record.t)",
      tally(B, kind="Row", time="record.t", bucket="day", within="30")["scanned"] == len(find_all(B, kind="Row", where={"all": [{"path": "record.t", "op": "past_within", "value": 108000}]})))

# ---- 2. buckets -----------------------------------------------------------------------------------------------------------------
STEP = {"hour": datetime.timedelta(hours=1), "day": datetime.timedelta(days=1), "week": datetime.timedelta(weeks=1)}
def trunc(d, u):
    d = d.astimezone(UTC).replace(tzinfo=None)
    if u == "hour": return d.replace(minute=0, second=0, microsecond=0)
    d = d.replace(hour=0, minute=0, second=0, microsecond=0)
    if u == "day": return d
    if u == "week": return d - datetime.timedelta(days=d.weekday())
    return d.replace(day=1)
def nxt(d, u): return (d.replace(year=d.year + d.month // 12, month=d.month % 12 + 1) if u == "month" else d + STEP[u])
def parse(s): return datetime.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ")
def at_one_hour(ask):
    """(the answer, the database's time it was asked at): asked again when the hour turned meanwhile, so the window's ends are known"""
    while True:
        before = su.execute("SELECT clock_timestamp()").fetchone()[0]; a = ask(); after = su.execute("SELECT clock_timestamp()").fetchone()[0]
        if trunc(before, "hour") == trunc(after, "hour"): return a, before
T3 = ago(days=3); T3_NEAR = T3 + datetime.timedelta(hours=1 if T3.hour == 0 else -1)   # two times an hour apart on one UTC day, at any time of day
times = {"hour": [ago(minutes=10), ago(hours=2), ago(hours=2, minutes=20), ago(hours=7)],
         "day": [ago(hours=1), T3, T3_NEAR, ago(days=9)],
         "week": [ago(days=1), ago(days=15), ago(days=16), ago(days=40)],
         "month": [ago(days=2), ago(days=70), ago(days=71), ago(days=200)]}
within = {"hour": 10, "day": 24 * 12, "week": 24 * 7 * 8, "month": 24 * 260}
for u, ts in times.items():
    kind = "B" + u.capitalize()
    for d in ts: mk(P, {"kind": kind, "t": iso(d)})
    mk(P, {"kind": kind, "t": iso(NOW + datetime.timedelta(hours=3))})        # a time ahead of now: outside the window
    mk(P, {"kind": kind, "t": "not a time"}); mk(P, {"kind": kind})               # no time: never in a bucket
    a, asked = at_one_hour(lambda: tally(P, kind=kind, time="record.t", bucket=u, within=str(within[u])))
    at = [parse(b["at"]) for b in a["buckets"]]
    want = {}
    for d in ts: want[trunc(d, u)] = want.get(trunc(d, u), 0) + 1
    got = {parse(b["at"]): b["n"] for b in a["buckets"] if b["n"]}
    C.add("2. %s: every row in the bucket of its own time (UTC), a future time and a non-time in none" % u, got == want, (got, want))
    C.add("...%s: every bucket of the window one %s apart, empty ones with n 0, the first holding now - within and the last now" % (u, u),
          all(nxt(at[i], u) == at[i + 1] for i in range(len(at) - 1)) and at[0] == trunc(asked - datetime.timedelta(hours=within[u]), u)
          and at[-1] == trunc(asked, u) and sum(1 for b in a["buckets"] if b["n"] == 0) > 0, [b["at"] for b in a["buckets"]][:4])
    if u == "week": C.add("...a week starts Monday", all(d.weekday() == 0 for d in at), [d.weekday() for d in at])
    if u == "month": C.add("...a month starts on its 1st", all(d.day == 1 and d.hour == 0 for d in at))
b = tally(P, kind="BDay", time="record.t", bucket="day", within="40", before="24")
C.add("2. before: the window ends before hours ago (the row of 1 h ago and the two of 3 days ago are out of [now-64h, now-24h])",
      sum(x["n"] for x in b["buckets"]) == 0 and len(b["buckets"]) in (2, 3), b)
b = tally(P, kind="BDay", time="record.t", bucket="day", within="40", before="48")
C.add("...the two rows of 3 days ago are in [now-88h, now-48h], in one day", [x["n"] for x in b["buckets"] if x["n"]] == [2], b)
b = tally(P, kind="BDay", time="record.t", bucket="day", within="100")
C.add("...within: the window starts within hours before (the row of 9 days ago is out)", sum(x["n"] for x in b["buckets"]) == 3, b)
C.add("...no time: one bucket, at null, every row the where takes", tally(P, kind="BDay")["buckets"] == [{"at": None, "n": 7, "split": []}],
      tally(P, kind="BDay"))

# ---- 3. split -------------------------------------------------------------------------------------------------------------------
for i in range(6): mk(P, {"kind": "Pt", "t": iso(ago(hours=1)), "x": i >= 2, "y": i >= 4})   # x: 4 rows, y: 2 rows, both: 2 rows
pa = [{"all": [{"path": "record.x", "op": "eq", "value": True}]}, {"all": [{"path": "record.y", "op": "eq", "value": True}]},
      {"all": [{"path": "record.z", "op": "exists"}]}]
a = tally(P, kind="Pt", split=pa)
C.add("3. split conditions counted on their own: x 4, y 2 (both of y's rows also in x), none 0; n the total 6", a["buckets"] == [{"at": None, "n": 6, "split": [4, 2, 0]}], a)
a = tally(P, kind="Pt", time="record.t", bucket="hour", within="3", split=pa)
C.add("...and so in each time bucket", [b for b in a["buckets"] if b["n"]] == [{"at": iso(trunc(ago(hours=1), "hour")), "n": 6, "split": [4, 2, 0]}]
      and all(b["split"] == [0, 0, 0] for b in a["buckets"] if not b["n"]), a)
C.add("...the split is judged on the row as find reads it: the reader, who may see none of them, counts 0 for every condition",
      tally(B, kind="Pt", split=pa)["buckets"] == [{"at": None, "n": 0, "split": [0, 0, 0]}])

# ---- 4. bounds -------------------------------------------------------------------------------------------------------------------
C.add("4. 400 hour buckets answer (within 398 h)", len(tally(P, kind="BHour", time="record.t", bucket="hour", within="398")["buckets"]) <= 400)
r = refused(lambda: tally(P, kind="BHour", time="record.t", bucket="hour", within="500"))
C.add("...more than 400 buckets: 400 bucket_ceiling, nothing cut", r and r[0] == 400 and r[2] == "bucket_ceiling", r)
r = refused(lambda: tally(P, kind="Pt", split=pa * 3))
C.add("...more than 8 split conditions: 400", r and r[0] == 400, r)
r = refused(lambda: tally(P, kind="Pt", time="record.t", bucket="hour", within="9000"))
C.add("...a window past 8784 h: 400", r and r[0] == 400, r)
C.add("...bucket, within or before without time: 400", refused(lambda: tally(P, kind="Pt", within="3")) is not None
      and refused(lambda: tally(P, kind="Pt", bucket="day")) is not None)
C.add("...time is record.<field>; bucket one of four", refused(lambda: tally(P, kind="Pt", time="t", bucket="day", within="3")) is not None
      and refused(lambda: tally(P, kind="Pt", time="record.t", bucket="year", within="3")) is not None)
for i in range(260): mk(P, {"kind": "Many", "i": i})
LIM["find_sort_nodes"] = 120
a = tally(P, kind="Many")
C.add("4. past find_sort_nodes (120) of 260 rows read: partial true, scanned the rows read, n no more than scanned",
      a["partial"] is True and 0 < a["scanned"] <= 120 and a["buckets"][0]["n"] == a["scanned"], a)
LIM["find_sort_nodes"] = 5000
a = tally(P, kind="Many")
C.add("...within it: partial false and every row counted", a == {"buckets": [{"at": None, "n": 260, "split": []}], "scanned": 260, "partial": False}, a)
LIM["find_scan"] = 7
C.add("...read 7 index entries a call, the count is the same", tally(P, kind="Many")["buckets"][0]["n"] == 260)
LIM["find_scan"] = 50

# ---- 5. a bad where ------------------------------------------------------------------------------------------------------------
BAD = ['{"all": [{"path": "body.x", "op": "eq", "value": 1}]}', '{"all": [{"path": "record.x", "op": "near", "value": 1}]}', 'not json',
       '{"all": [{"path": "record.x", "op": "eq", "value": NaN}]}', '{"all": [{"path": "record.x", "op": "past_within", "value": 0}]}']
same = [(refused(lambda: find.find(P, {"kind": ["Pt"], "where": [x]})), refused(lambda: records_tally.tally(P, {"kind": ["Pt"], "where": [x]}))) for x in BAD]
C.add("5. a bad where is refused by tally as by find: the same status, words and reason, for each of %d" % len(BAD),
      all(f is not None and f == t for f, t in same), same)
r = refused(lambda: records_tally.tally(P, {"kind": ["Pt"], "split": ['[{"all": [{"path": "record.x", "op": "exists"}]}, {"all": [{"path": "body.x", "op": "exists"}]}]']}))
C.add("...a bad part is refused, naming its place", r and r[0] == 400 and r[1].startswith("split[1]:"), r)

# ---- 7. of, agg, by ------------------------------------------------------------------------------------------------------------
VALS = [3, 4.25, "7", None, 10, -2, 0.75]                                         # "7" and null are skipped by sum/least/most; null by count
vrows = []
for i, x in enumerate(VALS):
    body = {"kind": "Val", "t": iso(ago(hours=1, minutes=i)), "c": "even" if i % 2 == 0 else "odd", "big": i >= 4}
    if x is not None or i == 3: body["x"] = x
    vrows.append(mk(P, body))
mk(P, {"kind": "Val", "t": iso(ago(hours=1, minutes=30)), "c": "even", "big": False})   # no x at all: missing
w.link(P, B, vrows[0], SEE)                                                     # the reader may see only the first (x 3)
nums = [x for x in VALS if isinstance(x, (int, float)) and not isinstance(x, bool)]
a = tally(P, kind="Val", of="record.x", agg="sum")
C.add("7. sum: exact over the JSON numbers (3 + 4.25 + 10 - 2 + 0.75 = 16), a whole sum an int; skipped the string, the null, the missing (3)",
      a["buckets"][0]["v"] == 16 and a["skipped"] == 3 and a["buckets"][0]["n"] == 8, a)
a = tally(P, kind="Val", of="record.x", agg="least"); b2 = tally(P, kind="Val", of="record.x", agg="most")
C.add("...least -2 and most 10, as ints; skipped 3 for both", a["buckets"][0]["v"] == -2 and b2["buckets"][0]["v"] == 10 and a["skipped"] == b2["skipped"] == 3, (a, b2))
a = tally(P, kind="Val", of="record.x", agg="sum", where={"all": [{"path": "record.c", "op": "eq", "value": "odd"}]})
C.add("...a sum that is not whole is a string of its exact digits (4.25 - 2 = 2.25... odd rows: 4.25, null, -2 -> 2.25)", a["buckets"][0]["v"] == "2.25", a)
a = tally(P, kind="Val", of="record.x", agg="count")
C.add("...count with of: the nodes whose value is there (6 of 8: not the null, not the missing); skipped 2", a["buckets"][0]["v"] == 6 and a["skipped"] == 2, a)
a = tally(P, kind="Val", of="record.x")
C.add("...agg absent with of is count", a["buckets"][0]["v"] == 6, a)
a = tally(P, kind="Val", of="record.x", agg="latest", time="record.t", bucket="day", within="48")
C.add("...latest with time: the value on the node of the newest t (the first made, x 3)", [b["v"] for b in a["buckets"] if b["n"]][-1] == 3, a)
a = tally(P, kind="Val", of="record.x", agg="latest")
C.add("...latest with no time: the newest in find's order (the last made with a value: 0.75)", a["buckets"][0]["v"] == 0.75, a)
twin_t = iso(ago(minutes=3))
tw = [mk(P, {"kind": "Twin", "t": twin_t, "x": k}) for k in ("a", "b")]
a = tally(P, kind="Twin", of="record.x", agg="latest", time="record.t", bucket="hour", within="2")
C.add("...latest ties on time go to the greater node id", [b["v"] for b in a["buckets"] if b["n"]] == [("a", "b")[tw.index(max(tw))]], (a, tw))
sp = [{"all": [{"path": "record.big", "op": "eq", "value": True}]}]
a = tally(P, kind="Val", of="record.x", agg="sum", split=sp)
C.add("...split_v: the sum over each split condition's nodes (big: 10 - 2 + 0.75 = 8.75)", a["buckets"][0]["split"] == [3] and a["buckets"][0]["split_v"] == ["8.75"], a)
a = tally(B, kind="Val", of="record.x", agg="sum", by="record.c")
C.add("...a hidden node is not counted, valued or grouped: the reader sees one node, x 3, group even",
      a["buckets"][0]["n"] == 1 and a["buckets"][0]["v"] == 3 and a["skipped"] == 0
      and a["buckets"][0]["groups"] == [{"value": "even", "n": 1, "v": 3}] and "other" not in a["buckets"][0], a)
C.add("...an outsider: n 0, v 0 (sum of none), skipped 0, no groups", tally(X, kind="Val", of="record.x", agg="sum", by="record.c")
      == {"buckets": [{"at": None, "n": 0, "split": [], "v": 0, "split_v": [], "groups": []}], "scanned": 0, "partial": False, "skipped": 0})
a = tally(P, kind="Val", by="record.c", split=sp)
C.add("...by: groups by value, n desc; split per group with split; no v without of",
      a["buckets"][0]["groups"] == [{"value": "even", "n": 5, "split": [2]}, {"value": "odd", "n": 3, "split": [1]}] and "skipped" not in a, a)
a = tally(P, kind="Val", by="record.nope")
C.add("...a missing by value is the group null", a["buckets"][0]["groups"] == [{"value": None, "n": 8}], a)
for g in range(60):                                                             # 60 groups: g0..g9 hold 3 nodes, the rest 1 (ties by value)
    for k in range(3 if g < 10 else 1): mk(P, {"kind": "Grp", "t": iso(ago(hours=2)), "g": "g%02d" % g, "x": 1})
a = tally(P, kind="Grp", by="record.g", of="record.x", agg="sum")
gs = a["buckets"][0]["groups"]; ot = a["buckets"][0].get("other")
C.add("...by with 60 groups: 50 kept (the ten of 3 first, then by value), the other 10 folded into other",
      len(gs) == 50 and [x["value"] for x in gs] == ["g%02d" % i for i in range(50)] and gs[0] == {"value": "g00", "n": 3, "v": 3}
      and ot == {"groups": 10, "n": 10, "v": 10} and a["buckets"][0]["n"] == 80, (len(gs), ot))
a = tally(P, kind="Grp", by="record.g", time="record.t", bucket="hour", within="5")
C.add("...by inside time buckets: the groups in the bucket of their time, empty buckets with groups []",
      [len(b["groups"]) for b in a["buckets"] if b["n"]] == [50] and all(b["groups"] == [] and "other" not in b for b in a["buckets"] if not b["n"]), a["buckets"][0])
for v_, k_ in (("a", 1), ("z", 3)):                                             # sizes against name order: z (3) before a (1)
    for _ in range(k_): mk(P, {"kind": "Size", "g": v_})
a = tally(P, kind="Size", by="record.g")
C.add("...groups ranked by n, not by name: z (3) before a (1)", a["buckets"][0]["groups"] == [{"value": "z", "n": 3}, {"value": "a", "n": 1}], a)
for g in range(55): mk(P, {"kind": "Late", "g": "g%02d" % g, "x": 1})             # 55 one-node groups named early
for g in range(1, 4):
    for _ in range(5): mk(P, {"kind": "Late", "g": "zz%d" % g, "x": 1})          # 3 groups of 5, named late
a = tally(P, kind="Late", by="record.g", of="record.x", agg="sum")
gs, ot = a["buckets"][0]["groups"], a["buckets"][0].get("other")
C.add("...past 50 groups the big ones are kept though named late: zz1..zz3 (5 each) first, then g00..g46; g47..g54 folded into other",
      len(gs) == 50 and [x["value"] for x in gs[:3]] == ["zz1", "zz2", "zz3"] and all(x["n"] == 5 for x in gs[:3])
      and [x["value"] for x in gs[3:]] == ["g%02d" % i for i in range(47)] and ot == {"groups": 8, "n": 8, "v": 8}
      and a["buckets"][0]["n"] == 70, ([x["value"] for x in gs[:5]], ot))
records_tally.TALLY_CELLS = 30
r = refused(lambda: tally(P, kind="Grp", by="record.g"))
C.add("...more cells than the ceiling (51 > 30): 400 cell_ceiling", r and r[0] == 400 and r[2] == "cell_ceiling", r)
records_tally.TALLY_CELLS = 2000
# the answer with no of, agg, by: the same call with ten arguments and with all fifteen named as NULL
old = w.run(B, "SELECT core_tally('Row', NULL, ARRAY['t'], 'hour', 30, 0, %s::jsonb, 50, 5000, 400)::text", (json.dumps(pa),))[0][0]
new = w.run(B, "SELECT core_tally('Row', NULL, ARRAY['t'], 'hour', 30, 0, %s::jsonb, 50, 5000, 400, NULL, NULL, NULL, NULL, NULL)::text", (json.dumps(pa),))[0][0]
C.add("...the ten-argument call answers, the same text as the fifteen-argument call with no of, agg, by", old == new and '"split"' in old, (old[:200], new[:200]))
# the function as upgrade step 68 makes it (core/sql/steps/68.sql, renamed) beside the installed one: the same text for the same calls, each caller
s68 = open(os.path.join(REPO, "core", "sql", "steps", "68.sql")).read().replace("core_tally(", "core_tally_s68(")
w.su.execute(s68); w.su.execute("RESET ROLE")
CALLS = [("Row", None, None, None, None, None, None), ("Row", json.dumps(wh), "{t}", "hour", 30, 0, json.dumps(pa)),
         ("BDay", None, "{t}", "day", 100, 0, None), ("BWeek", None, "{t}", "week", 24 * 7 * 8, 24, json.dumps(pa[:1])),
         ("Pt", None, None, None, None, None, json.dumps(pa)), ("Many", None, None, None, None, None, None), ("Val", None, None, None, None, None, json.dumps(sp))]
diff = []
for who in (P, B, X):
    for cl in CALLS:
        q = "(%s, %s::jsonb, %s::text[], %s, %s, %s, %s::jsonb, 50, 5000, 400)::text"
        o, n = (w.run(who, "SELECT " + f + q, cl)[0][0] for f in ("core_tally_s68", "core_tally"))
        if o != n: diff.append((cl, o[:120], n[:120]))
C.add("...the function of upgrade step 68 and the installed one answer the same text for %d calls by three callers" % (3 * len(CALLS)), not diff, diff[:2])
a = tally(B, kind="Row", time="record.t", bucket="hour", within="30", split=pa)
C.add("...and the door's answer with none of of, agg, by has only buckets, scanned, partial (each bucket at, n, split)", set(a) == {"buckets", "scanned", "partial"}
      and all(set(b) == {"at", "n", "split"} for b in a["buckets"]), a["buckets"][0])
for q, why in ((dict(agg="sum"), "agg without of"), (dict(agg="avg", of="record.x"), "a bad agg"), (dict(of="x"), "of not record.<field>"),
               (dict(of="record." + ".".join("a" * 7)), "of past 6 names"), (dict(by="record.a-b"), "by not a field name"), (dict(by="t"), "by not record.<field>")):
    r = refused(lambda: tally(P, kind="Val", **q))
    C.add("...refused 400: %s" % why, r is not None and r[0] == 400, r)
r = w.run(P, "SELECT core_tally('Val', NULL, NULL, NULL, NULL, NULL, NULL, 50, 5000, 400, ARRAY['x'], 'avg', NULL, NULL, NULL) IS NULL")[0][0]
C.add("...and in SQL: a bad agg answers NULL (refused)", r is True)
r = w.run(P, "SELECT core_tally('Val', NULL, NULL, NULL, NULL, NULL, NULL, 50, 5000, 400, NULL, NULL, ARRAY['c'], NULL, NULL) IS NULL")[0][0]
C.add("...by without its group and cell bounds answers NULL", r is True)

# ---- 8. group_by and count_where ----------------------------------------------------------------------------------------------
def land(scope, kname, fields):
    w.su.execute("INSERT INTO landed_kind (scope, kname, fields, frozen, setup, spec, mode) VALUES (%s, %s, %s, false, %s, NULL, 'refuse')",
                 (scope, kname, fields, str(uuid.uuid4())))
land(ALL, "Item", ["state", "owner", "size"])
TASKS = [("open", "ann", 1), ("open", "ann", 2), ("open", "ann", 3), ("open", "bob", 5), ("open", "bob", 7),
         ("done", "ann", 4), ("done", None, 1), ("done", None, None)]
tk = []
for st_, ow, sz in TASKS:
    body = {"kind": "Item", "state": st_}
    if ow is not None: body["owner"] = ow
    if sz is not None: body["size"] = sz
    tk.append(mk(P, body))
for n in tk[:3] + tk[6:7]: w.link(P, B, n, SEE)                                   # the reader may see open/ann x3 and one done/no owner
gb = lambda who, **q: tally(who, kind="Item", **q)
big = {"all": [{"path": "record.size", "op": "gt", "value": 2}]}
a = gb(P, group_by="record.state")
C.add("8. group_by one field: one bucket, groups {values, n} greatest n first; no hits without count_where",
      a == {"buckets": [{"at": None, "n": 8, "groups": [{"values": ["open"], "n": 5}, {"values": ["done"], "n": 3}]}], "scanned": 8, "partial": False}, a)
a = gb(P, group_by="record.state,record.owner")
C.add("...two fields: a group is the pair, a missing value null; ties on n by the first value, then the second",
      a["buckets"][0]["groups"] == [{"values": ["open", "ann"], "n": 3}, {"values": ["done", None], "n": 2},
                                    {"values": ["open", "bob"], "n": 2}, {"values": ["done", "ann"], "n": 1}], a)
a = gb(P, group_by="record.state,record.owner", count_where=big)
C.add("...count_where: hits per group and in all, the nodes passing it (size > 2: ann 1, none, bob 2, ann 1); n unchanged",
      a["buckets"][0] == {"at": None, "n": 8, "hits": 4, "groups": [{"values": ["open", "ann"], "n": 3, "hits": 1}, {"values": ["done", None], "n": 2, "hits": 0},
                                                                    {"values": ["open", "bob"], "n": 2, "hits": 2}, {"values": ["done", "ann"], "n": 1, "hits": 1}]}, a)
a = gb(P, group_by="record.state", where={"all": [{"path": "record.owner", "op": "missing"}]}, count_where={"all": [{"path": "record.size", "op": "missing"}]})
C.add("...where filters before grouping (owner missing: the two done ones), count_where in the same grammar (size missing: 1)",
      a["buckets"][0] == {"at": None, "n": 2, "hits": 1, "groups": [{"values": ["done"], "n": 2, "hits": 1}]}, a)
a = gb(B, group_by="record.state,record.owner", count_where=big)
C.add("...sight: the reader's groups hold only the 4 nodes granted to it (no group of bob, no ann done), hits likewise",
      a == {"buckets": [{"at": None, "n": 4, "hits": 1, "groups": [{"values": ["open", "ann"], "n": 3, "hits": 1}, {"values": ["done", None], "n": 1, "hits": 0}]}],
            "scanned": 4, "partial": False}, a)
C.add("...an outsider: n 0, no groups", gb(X, group_by="record.state", count_where=big)
      == {"buckets": [{"at": None, "n": 0, "hits": 0, "groups": []}], "scanned": 0, "partial": False})
records_tally.TALLY_GROUP_BY = 4
C.add("...exactly the group cap (4 groups, cap 4) answers", len(gb(P, group_by="record.state,record.owner")["buckets"][0]["groups"]) == 4)
records_tally.TALLY_GROUP_BY = 3
r = refused(lambda: gb(P, group_by="record.state,record.owner"))
C.add("...more groups than the cap (4 > 3): 400 group_ceiling, nothing folded", r and r[0] == 400 and r[2] == "group_ceiling", r)
records_tally.TALLY_GROUP_BY = 200
C.add("...the cap is a named constant of 200 groups and 2 fields", (records_tally.TALLY_GROUP_BY, records_tally.TALLY_GROUP_FIELDS) == (200, 2))
for q, why, reason in ((dict(group_by="record.nope"), "a field the kind does not declare", "unknown_field"),
                       (dict(group_by="record.state,record.nope"), "the second field undeclared", "unknown_field"),
                       (dict(group_by="record.state,record.owner,record.size"), "three fields", "invalid"),
                       (dict(group_by="record.state,record.state"), "the same field twice", "invalid"),
                       (dict(group_by="record.state.x"), "a path, not one stored field", "invalid"),
                       (dict(group_by="state"), "not record.<field>", "invalid"),
                       (dict(group_by="record.state", time="record.t", bucket="day", within="3"), "with time", None),
                       (dict(group_by="record.state", by="record.owner"), "with by", None),
                       (dict(group_by="record.state", split=[big]), "with split", None),
                       (dict(group_by="record.state", of="record.size", agg="sum"), "with of", None),
                       (dict(count_where=big), "count_where without group_by", None),
                       (dict(group_by="record.state", count_where={"all": [{"path": "body.size", "op": "exists"}]}), "a bad count_where", "invalid")):
    r = refused(lambda: gb(P, **q))
    C.add("...refused 400: %s" % why, r is not None and r[0] == 400 and (reason is None or r[2] == reason), r)
r = refused(lambda: gb(P, group_by="record.state", count_where={"all": [{"path": "body.size", "op": "exists"}]}))
C.add("...a bad count_where names count_where", r and r[1].startswith("count_where:"), r)
r = refused(lambda: tally(P, kind="Row", group_by="record.a"))
C.add("...a kind no Kind declares has no stored field: unknown_field", r and r[2] == "unknown_field", r)
r = refused(lambda: tally(P, group_by="record.state"))
C.add("...group_by without kind: 400", r and r[0] == 400, r)
hid_scope = mk(P, {"kind": "Room"})                                              # a scope only the owner may see
land(hid_scope, "Note", ["topic"])
for tp_ in ("a", "a", "b"): mk(P, {"kind": "Note", "topic": tp_})
a = tally(P, kind="Note", group_by="record.topic")
C.add("...a Kind landed on a scope the caller may see declares its fields: the owner groups Note by topic",
      a["buckets"][0]["groups"] == [{"values": ["a"], "n": 2}, {"values": ["b"], "n": 1}], a)
r = refused(lambda: tally(X, kind="Note", group_by="record.topic"))
C.add("...one landed on a scope the caller may not see declares nothing to it: unknown_field", r and r[2] == "unknown_field", r)
o15 = w.run(P, "SELECT core_tally('Item', NULL, NULL, NULL, NULL, NULL, NULL, 50, 5000, 400, NULL, NULL, ARRAY['state'], 50, 2000)::text")[0][0]
o16 = w.run(P, "SELECT core_tally('Item', NULL, NULL, NULL, NULL, NULL, NULL, 50, 5000, 400, NULL, NULL, ARRAY['state'], 50, 2000, NULL)::text")[0][0]
C.add("...the fifteen-argument call answers the same text as the sixteen-argument call with no byp2, value only", o15 == o16 and "value2" not in o15, o15[:160])
r = w.run(P, "SELECT core_tally('Item', NULL, NULL, NULL, NULL, NULL, NULL, 50, 5000, 400, NULL, NULL, NULL, 50, 2000, ARRAY['owner']) IS NULL")[0][0]
C.add("...and in SQL: byp2 without byp answers NULL (refused)", r is True)

# ---- 9. one pass ---------------------------------------------------------------------------------------------------------------
su.execute("SET track_functions = 'pl'")
def cost(who, sql):
    """(the answer, the calls of core_access, the rows read from node) of one statement asked as who"""
    with As(su, who) as c:
        calls = lambda: c.execute("SELECT coalesce(sum(calls), 0)::int FROM pg_stat_xact_user_functions WHERE funcname = 'core_access'").fetchone()[0]
        read = lambda: int(c.execute("SELECT coalesce(sum(coalesce(seq_tup_read, 0) + coalesce(idx_tup_fetch, 0)), 0) FROM pg_stat_xact_user_tables WHERE relname = 'node'").fetchone()[0])
        c0, r0 = calls(), read(); a = c.execute(sql).fetchall(); return a, calls() - c0, read() - r0
_, fc, fr = cost(P, "SELECT id FROM core_find('Many', NULL, NULL, NULL, NULL, NULL, false, NULL, false, 5000, 5000)")
a, tc, tr = cost(P, "SELECT core_tally('Many', NULL, NULL, NULL, NULL, NULL, NULL, 5000, 5000, 400)")
C.add("9. a whole count of 260 asks the rights and reads the records once, as the find in it does", a[0][0]["buckets"][0]["n"] == 260 and fc > 0 and tc == fc and tr < fr + 130, ((fc, fr), (tc, tr)))
a, tc, tr = cost(P, "SELECT core_tally('Many', NULL, NULL, NULL, NULL, NULL, NULL, 5000, 5000, 400, NULL, NULL, ARRAY['i'], 50, 2000)")
C.add("...a grouped one asks the rights once too", a[0][0]["buckets"][0]["n"] == 260 and tc == fc, (fc, tc))
o, n = (w.run(P, "SELECT %s('Many', NULL, NULL, NULL, NULL, NULL, NULL, 50, 120, 400)::text" % f)[0][0] for f in ("core_tally_s68", "core_tally"))
C.add("...and a whole count that stops early says so in the same text", o == n and '"partial": true' in n, (o, n))
kept = [mk(P, {"kind": "Kept", "i": i}) for i in range(3)]
for n in kept: w.link(P, B, n, SEE)
only_change = w.one("SELECT r.source FROM core_reserved_source r WHERE core_fact_change_only(r.source, '{\"kind\": \"mark\"}'::jsonb, ARRAY(SELECT x.source FROM core_reserved_source x)) ORDER BY 1 LIMIT 1")
for n, source in ((kept[0], "plain"), (kept[1], only_change)):
    with su.transaction():
        su.execute("SET LOCAL session_replication_role = replica")
        su.execute("INSERT INTO fact (node, body, source, by) VALUES (%s, '{\"kind\": \"mark\", \"x\": 1}', %s, %s)", (n, source, P))
marked = [{"all": [{"path": "record.facts.mark.x", "op": "eq", "value": 1}]}]
a, b = tally(P, kind="Kept", split=marked)["buckets"][0], tally(B, kind="Kept", split=marked)["buckets"][0]
C.add("...a split over facts: the owner counts both marks, the reader, who may change none of the three, only the one it may read",
      (a["n"], a["split"], b["n"], b["split"]) == (3, [2], 3, [1]), (a, b))

# ---- 6. no app words ---------------------------------------------------------------------------------------------------------
cm = subprocess.run([os.path.join(REPO, "shared", "checks", "gates", "coremin")], cwd=REPO, capture_output=True, text=True)
C.add("6. no app words: shared/checks/gates/coremin passes", cm.returncode == 0, (cm.stdout + cm.stderr)[-400:])

finish("90_tally", C, "tally: counts only what find answers, buckets hour/day/week/month with every empty bucket, split conditions each on its own, bounded and partial",
       {"rows_owner": one(P), "rows_reader": one(B)},
       "core/sql with reading/count.sql; reads.tally and reads.find loaded by path with server helpers stood in; find_scan 50 (7 once) and find_sort_nodes 5000 (120 once); core_app through the walls")
