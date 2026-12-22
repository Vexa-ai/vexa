"""writerules.py · the declared write rules beside today's answers (core/sql/76-write-rules.sql, write-rule-seat, 15 Dec 2026).

A shadow: nothing here allows or refuses anything. Where the rules table would answer otherwise than the core does, that is counted
by (class, kind, op, the rules' answer, the actual answer, who gave it) and shown in /readyz ("write_rules"), with one line on stderr
the first time this process sees each. Who gave it:
  link_rights  the database's own answer for a link it judged: it raises a notice, read here from every pooled connection (heard);
  open_guard   brain-api's refusal before the database sees the link: asked here (beside), so a rule that would let through what the
               open fence refuses is seen too;
Beside the open fence, the rules' answers are counted when they agree too (coverage(), /readyz "write_rules_coverage"): the lifts'
rows are enforced only once each was asked often enough on both sides.
A rule that failed counts too, its answer "error:<SQLSTATE>": from the database (by "rules", the actual answer not known there) or from the
question asked here (by "open_guard"). It never fails the write.
A write judged and then rolled back (a dry run, a later refusal in its batch) counts: it was judged. Memory only, this process's own,
no id and no body. The counts are bounded by the rules: without a rule for (class, kind, op) there is no answer and nothing to count.
"""
import json, re, sys, threading

NOTICE = re.compile(r"write-rule class=([a-z]{1,20}) kind=(-?[0-9]{1,6}) op=(add|end) rules=(allow|refuse) core=(allow|refuse)")
BROKEN = re.compile(r"write-rule class=([a-z]{1,20}) kind=(-?[0-9]{1,6}) op=(add|end) error=([0-9A-Z]{5})")
_lk = threading.Lock()
SEEN: dict = {}              # (class, kind, op, rules, actual, by) -> times
COVER: dict = {}             # lifts-rows: (class, kind, rules, actual) -> times the rules were asked beside the open fence (agreeing too)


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


def ask(c, cls, kind, src, dst, actual, by, errors):
    """the rules' answer for one link open_guard judged (actual: allow or refuse), counted for coverage and, where it differs, as a
    disagreement. A database error (errors: psycopg's, a database without the function) is only counted; the answer stands. In a
    savepoint, so a failed question never spoils the transaction a lift lets on"""
    try:
        with c.transaction(): r = c.execute("SELECT core_write_rule_says(%s, %s, %s, true)", (kind, src, dst)).fetchone()
    except errors as e: return count(cls, kind, "add", "error:%s" % (getattr(e, "sqlstate", None) or "none"), actual, by)
    if not r or r[0] is None: return
    rules = "allow" if r[0] else "refuse"
    with _lk: COVER[(cls, int(kind), rules, actual)] = COVER.get((cls, int(kind), rules, actual), 0) + 1
    if rules != actual: count(cls, kind, "add", rules, actual, by)


def beside(c, cls, kind, src, dst, errors):
    """open_guard is about to refuse this link: the rules' answer beside it. The whole write is rolled back by that refusal"""
    ask(c, cls, kind, src, dst, "refuse", "open_guard", errors)


def says(c, kind, src, dst):
    """open_guard's fence exception for adding this link (lifts-delete: for every fenced class): the lift rows only
    (core_write_rule_lift, rules-lifts: holder connections, or dst own_record or unheld_by_connections; a gate row never skips the
    fence), with own_record's row lock. True lets it through the fence, anything else (a refusal, no rule, an error) does not. In a
    savepoint, so a failed question spoils nothing; a lock it took stays to the end of the transaction"""
    try:
        with c.transaction(): r = c.execute("SELECT core_write_rule_lift(%s, %s, %s)", (kind, src, dst)).fetchone()
    except Exception: return False      # noqa: BLE001 — fail closed: an enforced class with no answer is refused
    return bool(r and r[0] is True)


def coverage():
    """for /readyz: each (class, kind, rules' answer, actual answer) the rules were asked beside the open fence, and how often. The
    enforcing change waits until each row was asked on both sides (24 h, and at least 10 a side)"""
    with _lk: rows = sorted(COVER.items(), key=lambda x: x[0])
    return [dict(zip(("class", "kind", "rules", "actual"), k, strict=True), n=n) for k, n in rows]


def seen():
    """for /readyz: each disagreement and how often, most often first"""
    with _lk: rows = sorted(SEEN.items(), key=lambda x: (-x[1], x[0]))
    return [dict(zip(("class", "kind", "op", "rules", "actual", "by"), k, strict=True), n=n) for k, n in rows]
