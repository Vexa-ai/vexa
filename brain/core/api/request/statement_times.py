"""How long each statement took, kept for the counters page."""

import re
import time

from core.api.request import context

# Each statement's time on the request's thread, by a name that is not a value: the first core_* function the SQL text calls, else its
# leading verb and table ("insert_into_node"). The SQL text is the code's own (values go as parameters), and the name keeps only
# identifier characters. Kept per request in AGENT.stmts and answered in Server-Timing only to a signed-in caller whose request asks for it
# (Prefer: timing=statements, RFC 7240) and was not refused: a finer timing than app;dur goes to no one else.
STMT_FN = re.compile(r"\b(core_[a-z0-9_]{1,60})\s*\(", re.I)
STMT_HEAD = re.compile(r"\s*(select|insert\s+into|update|delete\s+from|with|lock\s+table)\b\s*([a-z_][a-z0-9_]{0,59})?", re.I)
TIMING_PREF = "timing=statements"    # the Prefer value for the statements' times
TIMING_SHOWN = 8                     # the slowest statement names answered, by total time


def stmt_name(query):
    text = query if isinstance(query, str) else ""
    m = STMT_FN.search(text)
    if m: return m.group(1).lower()
    h = STMT_HEAD.match(text)
    if not h: return "sql"
    return re.sub(r"\s+", "_", ("%s %s" % (h.group(1), h.group(2) or "")).strip().lower())


def stmt_time(name, t):
    d = getattr(context.AGENT, "stmts", None)
    if d is None: return
    e = d.setdefault(name, [0, 0.0]); e[0] += 1; e[1] += (time.monotonic() - t) * 1000


def timing_wanted(headers):
    """True when one of the request's Prefer headers (RFC 7240: comma-separated preferences, each name[=value][;params]) is
    timing=statements"""
    prefs = (headers.get_all("Prefer") or []) if hasattr(headers, "get_all") else [headers.get("Prefer") or ""]
    return any(p.split(";")[0].strip().lower().replace(" ", "") == TIMING_PREF for line in prefs for p in line.split(","))


def stmt_timing():
    """the Server-Timing entries of this request's statements: the slowest TIMING_SHOWN names by total time, each with its count"""
    d = getattr(context.AGENT, "stmts", None) or {}
    top = sorted(d.items(), key=lambda kv: -kv[1][1])[:TIMING_SHOWN]
    out = ""
    for n, (c, ms) in top: out += ('%ssql;desc="%s x%d";dur=%.1f' % (", " if out else "", n, c, ms))
    return out


# The database's own timing: inside a transaction of such a request core.timing is 'on', and the database adds named times (each trigger on
# a new link, and any step a function times with core_timing_add) to core.timing_acc, "name:ms:calls;" entries, read back before the
# commit. Names and times only: a name is [A-Za-z0-9_.-], at most 64.
DB_TIMED = re.compile(r"([A-Za-z0-9_.-]{1,64}):([0-9]{1,12}(?:\.[0-9]{1,6})?):([0-9]{1,9})")
DB_TIMED_SHOWN = 25                  # the slowest database-timed names answered, by total time


def db_timed(acc):
    """adds a transaction's core.timing_acc to the request's AGENT.timed (name -> [calls, ms])"""
    d = getattr(context.AGENT, "timed", None)
    if d is None or not isinstance(acc, str): return
    for x in acc.split(";")[:400]:
        m = DB_TIMED.fullmatch(x)
        if not m or m.group(1) in ("app", "sql"): continue
        e = d.setdefault(m.group(1), [0, 0.0]); e[0] += int(m.group(3)); e[1] += float(m.group(2))


def db_timing():
    """the Server-Timing entries the core timed by name: "<name>;dur=<ms>;desc="<calls>"", the slowest DB_TIMED_SHOWN by total time"""
    d = getattr(context.AGENT, "timed", None) or {}
    top = sorted(d.items(), key=lambda kv: -kv[1][1])[:DB_TIMED_SHOWN]
    out = ""
    for n, (c, ms) in top: out += ('%s%s;dur=%.2f;desc="%d"' % (", " if out else "", n, ms, c))
    return out
