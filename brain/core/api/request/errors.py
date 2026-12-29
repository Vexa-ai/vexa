"""A refusal with its status and reason, and the database's own errors said as refusals."""

import json
import re

import psycopg

from core.api.request import time_bound
from core.api.request import transaction

class Fail(Exception):
    def __init__(s, status, msg, **extra): s.status, s.msg, s.extra = status, msg, extra


def for_now(f):
    """a refusal that says nothing about the record itself: the database was busy, or the read was cut off at its bound"""
    return getattr(f, "status", None) == 503


def raise_busy(f):
    """in an except: raises f again when it is a refusal for now, which the lines after it would take for an answer about the record"""
    if for_now(f): raise f


HEXISH = re.compile(r"[0-9A-Fa-f-]+")


def cut_hint(x):
    """the hint for an id that looks truncated (hex, fewer than 32 hex digits): ids are full uuids; else empty"""
    if isinstance(x, str) and HEXISH.fullmatch(x) and 0 < len(x.replace("-", "")) < 32:
        return ": ids are full uuids (32 hex digits); this looks truncated (%d chars)" % len(x)
    return ""


STALE = re.compile(r"stale edit: it expects revision (-?\d+), the current one is (-?\d+)")


def stale(expected, current=None):
    """409 stale_revision with the current rev as a field: the trigger's text (node_edit, the SQL's own words) is read
    for its two numbers, or the two numbers are given"""
    if current is None:
        m = STALE.search(expected or "")
        if not m: return Fail(409, "stale edit: read the node again and pass its rev", reason="stale_revision")
        expected, current = int(m.group(1)), int(m.group(2))
    return Fail(409, "stale edit: it expects revision %d, the current one is %d: read it again and pass rev=%d" % (expected, current, current),
                reason="stale_revision", current_rev=current)


def log_fault(what, e):
    """an error nobody answered, in the log by its class and SQLSTATE only: its text may carry a value from the request"""
    print("%s failed: %s %s" % (what, type(e).__name__, getattr(e, "sqlstate", None) or ""), flush=True)


def passes(e):
    """whether a database error clears on retry: no connection or none free in the pool (an OperationalError with no SQLSTATE yet, or
    class 08), a conflict (40), no resources (53), a server going down (57P0x), a statement or lock bound reached. Any other error,
    one the client itself raised with no SQLSTATE included, says the same at every try."""
    st = getattr(e, "sqlstate", None)
    if not st: return isinstance(e, psycopg.OperationalError)
    return st[:2] in ("08", "40", "53") or st.startswith("57P0") or st in ("57014", "55P03", "25P03")


def _refusal(caller, n):
    """-> (the refusal of a write naming n, whether the caller may see n), asked in one transaction. Sight that cannot be read now is no
    missing node: 503; any other database error answers 404, as a node the caller may not see. An error of this code is raised."""
    try: asked = transaction.sight(caller, n)
    except psycopg.Error as x:
        return (Fail(503, "busy, retry") if passes(x) else Fail(404, "not found", id=n, reason="not_found")), False
    return transaction.refused(caller, n, asked), asked[1]


def db_fail(e, caller, hide=()):
    """SQLSTATE -> HTTP. hide: node ids the write named; if the caller may not see one, the answer is 404, like a missing node."""
    st = getattr(e, "sqlstate", None) or ""
    # No database text reaches a caller: a message passes through only when the core's own PL/pgSQL
    # raised it (rule refusals, "already done": written for callers); Postgres's own messages (constraint, table and column
    # names, data errors) are replaced by a fixed text for their status.
    diag = getattr(e, "diag", None)
    ours = getattr(diag, "source_function", None) == "exec_stmt_raise"
    first = (getattr(diag, "message_primary", None) or str(e).split("\n")[0])[:200] if ours else {
        "42501": "not allowed", "23503": "not found", "23514": "refused by a rule", "25001": "conflict",
        "23505": "already exists"}.get(st, "bad request" if st.startswith("22") else "server error")
    if ours and st == "42501" and getattr(diag, "message_detail", None): first = diag.message_detail[:200]   # a link's refusal: its reason, no id
    cname = getattr(getattr(e, "diag", None), "constraint_name", None) or ""
    if st == "23503" and cname.endswith("_by_fkey"): return Fail(403, "the caller is not a node (create your person node first)", reason="not_allowed")
    if st in ("42501", "23503"):
        fs = [_refusal(caller, n) for n in hide]               # one question per id the write named
        for f, sees in fs:                                     # one it may not see, or whose sight cannot be read now
            if not sees: return f
        if st == "23503": return Fail(404, first, reason="not_found")
        for f, _ in fs:                                        # a grant that ended is named, with its end
            if f.extra.get("reason") == "grant_ended": return f
        return Fail(403, first, reason="not_allowed")
    if st == "23514" and cname == "node_rev": return stale(first)
    if st in ("23514", "25001", "VX002"): return Fail(409, first, reason="refused")
    if st == "VX001": return Fail(429, first, reason="limit")
    if st == "VX006": return Fail(409, first, reason="which_place", places=json.loads(getattr(diag, "message_detail", None) or "[]"))
    if st == "VX005": return Fail(409, first, reason="key_ambiguous")
    if st == "23505": return Fail(409, "already exists", reason="exists")
    if st in ("40P01", "40001"): return Fail(503, "a conflicting write ran at the same time: retry", reason="deadlock")   # retryable, never 500
    if st == "55P03": return Fail(503, "waited for another write's lock until the bound (%gs): retry" % time_bound.most(), reason="lock_wait")
    if st in ("57014", "25P03"): return Fail(503, "the transaction ran past the bound (%gs): retry smaller" % time_bound.most(), reason="bound")
    if st.startswith("22"): return Fail(400, first)
    return Fail(500, first)


def _refuse(status, msg, reason): raise Fail(status, msg, reason=reason)
