"""The write rules that packages declare, where the database's rules table would answer otherwise than the core does: counted by
(class, kind, op, the rules' answer, the actual answer, who gave it) and shown in /readyz ("write_rules"), with one line on stderr the
first time this process sees each. The database alone decides; it raises a notice for each such link (link_rights), read here from every
pooled connection (heard). A rule that failed counts too, its answer "error:<SQLSTATE>". It never fails the write.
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


def seen():
    """for /readyz: each disagreement and how often, most often first"""
    with _lk: rows = sorted(SEEN.items(), key=lambda x: (-x[1], x[0]))
    return [dict(zip(("class", "kind", "op", "rules", "actual", "by"), k, strict=True), n=n) for k, n in rows]
