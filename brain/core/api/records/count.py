"""How many links of a kind a record has, in or out, counting only those whose other end the caller may see (GET /v1/count)."""

from core.api.records import kinds as records_kinds
from core.api.request import errors
from core.api.request import context
from core.api.request import transaction


def count(caller, q):
    n = transaction.U(q.get("node", [None])[0], "node"); k = records_kinds.kind_of(q.get("kind", [None])[0]); d = q.get("dir", ["in"])[0]
    if d not in ("in", "out"): raise errors.Fail(400, "dir is in or out")
    gone = context.flag(q, "ended")                                           # ended=1: links to ended nodes counted too
    with transaction.tx(caller) as c:
        if not c.execute(transaction.SEE, (n,)).fetchone()[0]: raise errors.Fail(404, "not found", id=n)
        # the other sides are checked in one core_may_see_any call (core_may_see's condition on each id, the caller side worked out once),
        # not in core_may_see once per link (tx() has JIT off)
        return {"node": n, "kind": records_kinds.KIND_NAMES.get(k, k), "dir": d, "count": c.execute(count_sql(d), {"n": n, "k": k, "gone": gone}).fetchone()[0]}


# /v1/count's statement. dir=out of a see/change grant held by the caller's own side (the caller, a group it is in, "all"): a live such
# link IS core_may_see's witness for its other end, so it counts with no further check, straight from link_pkey; only the other links
# (ended ones, other kinds, dir=in, where the other end is a holder) get core_may_see_any, once for all of them. The count is the same as
# checking every link.
COUNT_SQL = ("SELECT count(*) FROM link l WHERE l.{b} = %(n)s AND l.kind = %(k)s AND (%(gone)s OR core_ended_at(l.{a}) IS NULL)"
             " AND ({fast} OR l.{a} = ANY ((SELECT core_may_see_any(ARRAY("
             "SELECT x.{a} FROM link x WHERE x.{b} = %(n)s AND x.kind = %(k)s AND NOT {fastx})))::uuid[]))")
COUNT_FAST = "({t}.kind BETWEEN 2 AND 3 AND ({t}.until IS NULL OR {t}.until > now()) AND {t}.src = ANY ((SELECT core_groups())::uuid[]))"


def count_sql(d):
    if d == "in": return COUNT_SQL.format(a="src", b="dst", fast="false", fastx="false")
    return COUNT_SQL.format(a="dst", b="src", fast=COUNT_FAST.format(t="l"), fastx=COUNT_FAST.format(t="x"))
