"""Counts and sums over linked records, grouped by a field or by time."""

import json
import psycopg
import re

from core.api.language import when
from core.api.records import budget
from core.api.records import find
from core.api.records import kinds
from core.api.request import errors
from core.api.request import transaction

TALLY_BUCKETS, TALLY_SPLIT, TALLY_HOURS = 400, 8, 8784   # buckets one tally answers; conditions in its split; hours its window spans (past_within's most)
TALLY_UNITS = ("hour", "day", "week", "month")
TALLY_AGGS = ("count", "sum", "least", "most", "latest")   # agg's values (of names the field)
TALLY_GROUPS, TALLY_CELLS = 50, 2000                     # groups answered in a bucket (the rest in other); cells (each bucket's groups + other, at least 1) in all
TALLY_GROUP_BY, TALLY_GROUP_FIELDS = 200, 2              # group_by: groups in one answer (more: 400 group_ceiling, nothing folded); fields it names


def tally_path(raw, name):
    """record.<field> (1 to 6 names) as tally reads time, of and by: the names after record; else 400"""
    path = raw.split(".")
    if path[0] != "record" or not 2 <= len(path) <= 7 or not all(find.FIELD.match(x) for x in path[1:]):
        raise errors.Fail(400, "%s is record.<field> (1 to 6 names)" % name)
    return path[1:]


def tally_number(v):
    """a numeric v as core_tally answers it (exact, as text): a whole one is an int, any other stays exact as text (as /v1/sum answers)"""
    if not isinstance(v, str): return v
    t = v.rstrip("0").rstrip(".") if "." in v and "e" not in v.lower() else v
    return int(t) if re.fullmatch(r"-?\d+", t) else t


def _tally_split(raw):
    split = find.json_of(raw, "split is a JSON list of predicate.v1 conditions")
    if not isinstance(split, list) or not 1 <= len(split) <= TALLY_SPLIT:
        raise errors.Fail(400, "split is a list of 1..%d predicate.v1 conditions" % TALLY_SPLIT, reason="invalid")
    for i, c in enumerate(split):
        why = when.check_where(c)
        if why: raise errors.Fail(400, "split[%d]: %s" % (i, why), reason="invalid")
    return split


def _tally_time(g):
    path = unit = within = before = None
    if g("time") is None:
        if any(g(k) is not None for k in ("bucket", "within", "before")): raise errors.Fail(400, "bucket, within and before go with time")
    else:
        path, unit = tally_path(g("time"), "time"), g("bucket")
        if unit not in TALLY_UNITS: raise errors.Fail(400, "bucket is hour, day, week or month")
        try: within, before = int(g("within", "")), int(g("before", "0"))
        except ValueError as exc: raise errors.Fail(400, "within and before are whole hours") from exc
        if within < 1 or before < 0 or within + before > TALLY_HOURS: raise errors.Fail(400, "within 1.. and before 0.. hours, within + before at most %d" % TALLY_HOURS)
    return path, unit, within, before


def _tally_agg(g):
    agg = g("agg")
    if agg is not None and agg not in TALLY_AGGS: raise errors.Fail(400, "agg is one of %s, %s, %s, %s or %s" % TALLY_AGGS)
    of = tally_path(g("of"), "of") if g("of") is not None else None
    if of is None and agg not in (None, "count"): raise errors.Fail(400, "agg %s goes with of=record.<field>" % agg)
    agg = (agg or "count") if of is not None else None
    by = tally_path(g("by"), "by") if g("by") is not None else None
    return agg, of, by


def _tally_numbers(ans):
    for b in ans["buckets"]:
        for o in [b] + b.get("groups", []) + ([b["other"]] if "other" in b else []):
            if "v" in o: o["v"] = tally_number(o["v"])
            if "split_v" in o: o["split_v"] = [tally_number(x) for x in o["split_v"]]


def _tally_group_by(c, g, kind, q_all):
    """group_by (1..TALLY_GROUP_FIELDS record.<field>, one name each, comma-separated or repeated) -> the field names; each must be a
    field the kind declares (a Kind landed on "all" or on a scope the caller may see: landed_kind, read behind its own walls), else 400"""
    given = [y.strip() for x in q_all for y in str(x).split(",")]
    names = [x[len("record."):] for x in given]
    if not all(x.startswith("record.") for x in given) or not all(find.FIELD.match(f) for f in names) \
       or not 1 <= len(names) <= TALLY_GROUP_FIELDS or len(set(names)) != len(names):
        raise errors.Fail(400, "group_by is 1 to %d different record.<field>" % TALLY_GROUP_FIELDS, reason="invalid")
    if kind is None: raise errors.Fail(400, "group_by goes with kind (its fields are the kind's)")
    for k in ("time", "bucket", "within", "before", "split", "of", "agg", "by"):
        if g(k) is not None: raise errors.Fail(400, "group_by goes with kind, where and count_where only, not %s" % k)
    known = {r[0] for r in c.execute("SELECT DISTINCT unnest(fields) FROM landed_kind WHERE kname = %s AND NOT frozen", (kind,)).fetchall()}
    for f in names:
        if f not in known: raise errors.Fail(400, "group_by: %s is not a field Kind %s declares" % (f, kind), reason="unknown_field", field=f)
    return names


def _tally_grouped(ans, names, hits):
    """core_tally's one bucket, grouped by byp (and byp2), as group_by answers it; any group past TALLY_GROUP_BY (other): 400"""
    b = ans["buckets"][0]
    if "other" in b:
        raise errors.Fail(400, "tally: more than %d groups; name a narrower where or fewer group_by fields" % TALLY_GROUP_BY,
                     reason="group_ceiling", ceiling=TALLY_GROUP_BY)
    def one(head, x):
        o = dict(head, n=x["n"])
        if hits: o["hits"] = x["split"][0]
        return o
    out = dict(one({"at": None}, b), groups=[one({"values": [x["value"]] + ([x["value2"]] if len(names) > 1 else [])}, x) for x in b["groups"]])
    return {"buckets": [out], "scanned": ans["scanned"], "partial": ans["partial"]}


def _tally_fields(caller, q, g, kind, where):
    """tally's group_by and count_where: core_tally grouped by byp (and byp2), count_where its one split condition"""
    hits = find.where_of(g("count_where"), "count_where")
    if g("group_by") is None: raise errors.Fail(400, "count_where goes with group_by (split counts without it)")
    step, most_read = budget.limit("find_scan"), budget.limit("find_sort_nodes")                 # find's own bounds, before the transaction
    with transaction.tx(caller) as c:
        names = _tally_group_by(c, g, kind, q.get("group_by"))
        ans = c.execute("SELECT core_tally(%s, %s::jsonb, NULL, NULL, NULL, NULL, %s::jsonb, %s, %s, %s, NULL, NULL, %s::text[], %s, %s, %s::text[])",
                        (kind, json.dumps(where) if where is not None else None, json.dumps([hits]) if hits is not None else None,
                         step, most_read, TALLY_BUCKETS, names[:1], TALLY_GROUP_BY, TALLY_CELLS, names[1:] or None)).fetchone()[0]
    if ans is None: raise errors.Fail(400, "tally: refused")
    return _tally_grouped(ans, names, hits is not None)


def tally(caller, q):
    """GET /v1/tally: how many nodes find answers for kind and where, grouped by a time bucket, in one call (core_tally).
    kind and where are find's (the same parser, check_where, ops and record.<field> paths); the nodes are core_find's, so a node find
    would hide is not counted. time=record.<field> (1 to 6 names), bucket=hour|day|week|month (UTC; a week starts Monday), within=<hours>
    and before=<hours> (default 0): the window [now - before - within, now - before], within + before at most TALLY_HOURS. Every bucket
    of the window is answered, empty ones with n 0; more than TALLY_BUCKETS: 400 bucket_ceiling. No time: one bucket (at null).
    split: a JSON list of 1..TALLY_SPLIT predicate.v1 conditions; each bucket counts, for each, the nodes that pass it, each on its own.
    The nodes are read find_scan index entries at a time, at most find_sort_nodes in all; past that the answer says partial: true.
    Answers {buckets: [{at, n, split}], scanned (the nodes find answered), partial}.
    of=record.<field> with agg (one of TALLY_AGGS, count when absent; any other needs of): each bucket gets v beside n and split_v (a v
    for each split condition) beside split, and the answer skipped (the counted nodes whose value does not serve agg: missing, JSON null,
    or for sum, least and most not a JSON number). sum, least and most are exact: a whole one an int, any other a string; latest is
    the value on the counted node of the newest time (ties: the greater id), with no time the newest in find's order.
    by=record.<field>: in each bucket, groups [{value (the field as text, null when missing), n, v?, split?, split_v?}] of the
    TALLY_GROUPS greatest n (ties by value), the rest folded into other {groups, n, v?, split?, split_v?}; more than TALLY_CELLS cells
    (each bucket's groups and other, at least 1): 400 cell_ceiling. None of of, agg and by: the answer has no v, groups or other.
    group_by=record.<a>[,record.<b>], with kind: 1 or 2 fields the kind declares (else 400 unknown_field), and count_where (one
    predicate.v1 condition, the grammar and evaluator of where and split). One bucket (at null) with n, hits and groups
    [{values: [a, b?] (each as text, null when missing), n, hits?}], greatest n first (ties by value, null last); hits: the nodes of the
    group that pass count_where, only with count_where. where filters before grouping. More than TALLY_GROUP_BY groups: 400
    group_ceiling, nothing folded. Not with time, split, of, agg or by."""
    g = lambda k, d=None: (q.get(k) or [d])[0]
    kind = g("kind")
    if kind is not None and not find.KIND.match(kind): raise errors.Fail(400, "kind is a Type name")
    where, split = find.where_of(g("where")), None
    if g("split"): split = _tally_split(g("split"))
    path, unit, within, before = _tally_time(g)
    agg, of, by = _tally_agg(g)
    if g("group_by") is not None or g("count_where") is not None: return _tally_fields(caller, q, g, kind, where)
    step, most_read = budget.limit("find_scan"), budget.limit("find_sort_nodes")                 # find's own bounds, before the transaction
    with transaction.tx(caller) as c:
        try:
            if of is None and by is None:  # core_tally's short form: no value and no groups
                ans = c.execute("SELECT core_tally(%s, %s::jsonb, %s::text[], %s, %s, %s, %s::jsonb, %s, %s, %s)",
                                (kind, json.dumps(where) if where is not None else None, path, unit, within, before,
                                 json.dumps(split) if split is not None else None, step, most_read, TALLY_BUCKETS)).fetchone()[0]
            else:
                ans = c.execute("SELECT core_tally(%s, %s::jsonb, %s::text[], %s, %s, %s, %s::jsonb, %s, %s, %s, %s::text[], %s, %s::text[], %s, %s)",
                                (kind, json.dumps(where) if where is not None else None, path, unit, within, before,
                                 json.dumps(split) if split is not None else None, step, most_read, TALLY_BUCKETS,
                                 of, agg, by, TALLY_GROUPS, TALLY_CELLS)).fetchone()[0]
        except psycopg.errors.ProgramLimitExceeded as exc:
            if "cells" in str(exc):
                raise errors.Fail(400, "tally: more than %d cells (each bucket's groups and other); name a narrower where, a shorter within or a longer bucket" % TALLY_CELLS,
                             reason="cell_ceiling", ceiling=TALLY_CELLS) from exc
            raise errors.Fail(400, "tally: more than %d buckets; name a shorter within or a longer bucket" % TALLY_BUCKETS,
                         reason="bucket_ceiling", ceiling=TALLY_BUCKETS) from exc
    if ans is None: raise errors.Fail(400, "tally: refused")
    if agg not in (None, "count", "latest"): _tally_numbers(ans)                      # exact numbers: int when whole, else the text
    return ans


def sum_(caller, q):
    g = lambda k, d=None: (q.get(k) or [d])[0]
    n = transaction.U(g("node"), "node"); k = kinds.kind_of(g("kind")); grp = transaction.U(g("group"), "group"); d = g("dir", "out"); f = g("field"); of = g("of")
    if k in (1, 2, 3): raise errors.Fail(400, "sum runs over links of kind same-as, in, owned_by, keeps (7) or >= 100; member, see and change are grants")
    if d not in ("in", "out"): raise errors.Fail(400, "dir is in or out")
    if not f or not find.FIELD.match(f): raise errors.Fail(400, "field is a field name")
    if of is not None and not find.KIND.match(of): raise errors.Fail(400, "of is a kind name")
    with transaction.tx(caller) as c:
        r = c.execute("SELECT total::text, counted, skipped FROM core_sum(%s, %s::smallint, %s, %s, %s, %s)", (n, k, d == "out", f, grp, of)).fetchone()
    if r is None: raise errors.Fail(404, "not found", id=n)
    t = r[0].rstrip("0").rstrip(".") if "." in r[0] else r[0]     # numeric as text: a whole sum is an int, any other stays exact as text
    ans = {"node": n, "kind": kinds.KIND_NAMES.get(k, k), "dir": d, "field": f, "group": grp, "sum": int(t) if re.fullmatch(r"-?\d+", t) else t,
           "counted": r[1], "skipped": r[2]}
    if of is not None: ans["of"] = of
    return ans
