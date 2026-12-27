"""A record's present beside its history: whether it is live or ended, and what people set on it (PUT /v1/node/<id>/now).

Each field is a door of its own in the database (core/sql/records/life.sql), and each asks the right to change the record before it
writes: pinned, checked (now), holds_until, replaced_by. A record's answer carries `now`, read by now_of for the records the caller
may see, in one statement whatever their number."""

import psycopg

from core.api.request import errors
from core.api.request import transaction

DOORS = {"pinned": "SELECT core_pin(%(n)s, %(v)s)", "checked": "SELECT core_checked(%(n)s)",
         "holds_until": "SELECT core_holds_until(%(n)s, %(v)s::timestamptz)", "replaced_by": "SELECT core_replaced_by(%(n)s, %(v)s::uuid)"}
FIELDS = tuple(f + "?" for f in DOORS)
STATES = {1: "live", 2: "stale", 3: "archived", 4: "ended"}
NOW_OF = "SELECT node, state, checked_at, holds_until, replaced_by, pinned FROM core_now_of(%s::uuid[])"


def set_now(caller, nid, b):
    """the fields named in b, each through its door, in one transaction; then the record's present as now_of reads it"""
    if not b or set(b) - set(DOORS): raise errors.Fail(400, "name one or more of: " + ", ".join(DOORS))
    if "pinned" in b and not isinstance(b["pinned"], bool): raise errors.Fail(400, "pinned is true or false")
    if "checked" in b and b["checked"] is not True: raise errors.Fail(400, "checked is true: the record was checked now")
    for f in ("holds_until", "replaced_by"):
        if b.get(f) is not None and not isinstance(b[f], str): raise errors.Fail(400, f + " is a string, or null to take it away")
    if b.get("replaced_by") is not None: b["replaced_by"] = str(transaction.U(b["replaced_by"], "replaced_by"))
    try:
        with transaction.tx(caller) as c:
            for f, v in b.items(): c.execute(DOORS[f], {"n": str(nid), "v": v})
            now = now_of(c, [nid]).get(str(nid))
    except psycopg.Error as e: raise errors.db_fail(e, caller, hide=(str(nid),)) from e   # 42501 -> 403, or 404 to one who may not see it; 22023 and a bad time -> 400, as for an edit
    return {"id": str(nid), "now": now}


def now_of(c, ids):
    """{id: its present} for the ids the caller may see, inside the caller's transaction c; an id it may not see is left out"""
    out = {}
    for n, state, checked, until, by, pinned in c.execute(NOW_OF, ([str(i) for i in ids],)).fetchall():
        d = {"state": STATES.get(state, state)}
        if checked: d["checked_at"] = checked.isoformat()
        if until: d["holds_until"] = until.isoformat()
        if by: d["replaced_by"] = str(by)
        if pinned: d["pinned"] = True
        out[str(n)] = d
    return out
