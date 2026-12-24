"""The write rules that packages declare: what they let through the open fence, and where they differ from the core's own answer.
Letting through: says() reads the lift rows alone, and a True lets one link past open_guard's fence. Everything else here is a shadow and
decides nothing: where the rules table would answer otherwise than the core does, that is counted by (class, kind, op, the rules'
answer, the actual answer, who gave it) and shown in /readyz ("write_rules"), with one line on stderr the first time this process sees
each. Who gave it:
  link_rights  the database's own answer for a link it judged: it raises a notice, read here from every pooled connection (heard);
  open_guard   brain-api's own fence for open sessions, which refuses before the database sees the write: the database's decision is asked
               beside each refusal (ask), and a refusal of the database for the same reason, after the fence let the write through, is
               counted too (stricter). While neither differs, the database alone would answer the same.
Beside the open fence, the answers are counted when they agree too (coverage(), /readyz "write_rules_coverage").
A rule that failed counts too, its answer "error:<SQLSTATE>": from the database (by "rules", the actual answer not known there) or from the
question asked here (by "open_guard"). It never fails the write.
A write judged and then rolled back (a dry run, a later refusal in its batch) counts: it was judged. Memory only, this process's own,
no id and no body. The counts are bounded by the classes, link kinds and operations there are.
"""

import json
import re
import sys
import threading

NOTICE = re.compile(r"write-rule class=([a-z]{1,20}) kind=(-?[0-9]{1,6}) op=(add|end) rules=(allow|refuse) core=(allow|refuse)")
BROKEN = re.compile(r"write-rule class=([a-z]{1,20}) kind=(-?[0-9]{1,6}) op=(add|end) error=([0-9A-Z]{5})")
_lk = threading.Lock()
SEEN: dict = {}              # (class, kind, op, rules, actual, by) -> times
COVER: dict = {}  # (class, kind, rules, actual) -> times the rules were asked beside the open fence (agreeing too)


def count(cls, kind, op, rules, actual, by):
    k = (cls, int(kind), op, rules, actual, by)
    with _lk:
        n = SEEN[k] = SEEN.get(k, 0) + 1
    if n == 1: print(json.dumps({"write_rule": dict(zip(("class", "kind", "op", "rules", "actual", "by"), k, strict=True))}), file=sys.stderr, flush=True)


def heard(diag):
    """a pooled connection's notice handler: the shadow's notices are counted, any other is left alone"""
    said = getattr(diag, "message_primary", None) or ""
    m = NOTICE.fullmatch(said)
    if m: return count(*m.groups(), "link_rights")
    m = BROKEN.fullmatch(said)
    if m: count(m[1], m[2], m[3], "error:" + m[4], "unknown", "rules")


def listen(conn):
    """the pool's configure: every connection's notices go to heard()"""
    conn.add_notice_handler(heard)


def ask(c, cls, op, kind, src, dst, errors):
    """open_guard is about to refuse this link (add) or this record in dst's names (make): the database's own decision (core_may), counted
    for coverage and, where it would allow, as a disagreement. The refusal stands, and the whole write is rolled back by it. A database
    error (errors: psycopg's, a check that failed) is only counted"""
    try:
        with c.transaction(): r = c.execute("SELECT (core_may(%s, %s, %s, %s)).allowed", (op, src, dst, kind)).fetchone()
    except errors as e: return count(cls, kind, op, "error:%s" % (getattr(e, "sqlstate", None) or "none"), "refuse", "open_guard")
    rules = "allow" if r and r[0] is True else "refuse"
    with _lk: COVER[(cls, int(kind), rules, "refuse")] = COVER.get((cls, int(kind), rules, "refuse"), 0) + 1
    if rules != "refuse": count(cls, kind, op, rules, "refuse", "open_guard")


def stricter(cls, e, text):
    """the database refused, for the open fence's own reason (text), a write that open_guard let through: the other way the two can
    differ. Counted without its link (kind -1), which the refusal does not say"""
    if getattr(e, "sqlstate", None) == "42501" and getattr(getattr(e, "diag", None), "message_detail", None) == text:
        count(cls, -1, "add", "refuse", "allow", "open_guard")


def says(c, kind, src, dst):
    """open_guard's fence exception for adding this link, for every fenced class: the lift rows only (core_write_rule_lift: holder
    connections, or dst own_record or unheld_by_connections; a gate row never skips the fence), with own_record's row lock. True lets it
    through the fence, anything else (a refusal, no rule, an error) does not. In a savepoint, so a failed question spoils nothing; a lock
    it took stays to the end of the transaction"""
    try:
        with c.transaction(): r = c.execute("SELECT core_write_rule_lift(%s, %s, %s)", (kind, src, dst)).fetchone()
    except Exception: return False      # fail closed: an enforced class with no answer is refused
    return bool(r and r[0] is True)


def coverage():
    """for /readyz: each (class, kind, rules' answer, actual answer) the rules were asked beside the open fence, and how often: what to
    read before a class is enforced"""
    with _lk: rows = sorted(COVER.items(), key=lambda x: x[0])
    return [dict(zip(("class", "kind", "rules", "actual"), k, strict=True), n=n) for k, n in rows]


def seen():
    """for /readyz: each disagreement and how often, most often first"""
    with _lk: rows = sorted(SEEN.items(), key=lambda x: (-x[1], x[0]))
    return [dict(zip(("class", "kind", "op", "rules", "actual", "by"), k, strict=True), n=n) for k, n in rows]
