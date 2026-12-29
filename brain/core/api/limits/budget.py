"""How much a caller may write: an open person's day, and what a fenced session may not touch."""

import json
import psycopg
import time

from core.api.records import needs_above
from core.api.records import keys
from core.api.records import kinds
from core.api.limits import limits
from core.api.limits import write_rules
from core.api.request import context
from core.api.request import errors
from core.api.request import transaction

def own_id(me): return keys.key_id(keys.OPERATOR, "node-budget:" + me)   # the person's node of limits, in the operator's keys


def connector_record(c, me, filed):
    """every filing connector_files let through leaves a fact (source "connector") on the person's Budget node, written as the
    operator in this same transaction, as budget's meter is: what was filed into what, and that it came by a connector token
    (the core's own link record says who and when, not by what). The caller is set back"""
    if not filed: return
    bid = own_id(me)
    transaction.act_as(c, keys.OPERATOR)
    for s, d in filed:
        c.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, 'connector')", (bid, json.dumps({"filed": s, "into": d, "by": me, "via": "connector"})))
    transaction.act_as(c, me)
NODE_BUDGET = "nodes"  # a person's node budget: the gate's meter on the operator's node keyed node-budget:<person> (signin/new_account.py budget_nodes)
COUNT_ONLY = (1 << 63) - 1   # counted, never limited: the limit the meters declare in count mode (BRAIN_OPEN_BUDGET=count), bigint's ceiling,
                             # so the gate's used + a <= lim always holds and every use is still counted on the meter


def budget(c, caller, ops, out):
    """every node the caller makes in this write counts on its node budget, and an open session writing as itself (AGENT.limited) also
    spends its write budget: every op counts on the day's counter (writes_day) and against writes_minute in this process
    (signin/admit.py writes_ok). The database judges and counts (core_budget_spend, work/limits.sql): past a limit 429, the whole write
    rolled back. An open session with no budget writes nothing (403, fail closed); anyone else with no budget is untouched.
    Count mode (BRAIN_OPEN_BUDGET=count, the default): nobody is refused for count, both limits are COUNT_ONLY. Limit mode (the operator's
    flag) refuses, and puts a lifted limit back."""
    n = sum(1 for a, r in zip(ops, out, strict=False) if a.get("op") == "node" and isinstance(r, dict) and not r.get("existing"))
    cfg = needs_above.config.CFG
    opn = bool(context.fenced(str(caller)) and cfg)
    if not n and not opn: return
    cnt = bool((cfg or {}).get("count_only"))
    if opn and not needs_above.admit.writes_ok(cfg, str(caller), len(ops), cnt): raise errors.Fail(429, "too many writes this minute", reason="limit")
    lims = (COUNT_ONLY, COUNT_ONLY) if cnt else (cfg["open_nodes"], cfg["writes_day"]) if cfg else (None, None)
    spend = "SELECT core_budget_spend(%s, %s, %s, %s, %s)"
    has = c.execute(spend, (n, len(ops), opn) + lims).fetchone()[0]
    if not has and opn and counter_again(c, str(caller), cfg, spend): has = c.execute(spend, (n, len(ops), opn) + lims).fetchone()[0]
    if not has and opn: raise errors.Fail(403, "no node budget for this account; sign in again", reason="not_allowed")


# The node limit a person's Budget node declares: its newest declaration by time, then number.
DECLARED_NODES = ("SELECT f.body->'limit' FROM fact f WHERE f.node = %s AND f.body->>'meter' = 'nodes' AND f.body ? 'limit' "
                  "ORDER BY f.at DESC, f.id DESC LIMIT 1")


def counter_again(c, me, cfg, spend):
    """an open person whose counter "nodes" (the key spend reads) is missing while its node is there (a base filled without them) gets the counter made again,
    in this write's own transaction, so the write goes on: by the operator, from the newest "nodes" limit fact on the node, else the
    limit sign-in gives (cfg open_nodes), written as sign-in writes it (work/limits.sql fact_meter turns it into the counter). Once: one
    person at a time (a lock in this transaction), and the counter is looked for again under the lock (spend with nothing to spend), so
    one that is there is left as it is. No such node: nothing written, False. The caller is set back"""
    bid = own_id(me)
    c.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ("meter-again:" + bid,))
    if c.execute(spend, (0, 0, False, None, None)).fetchone()[0]: return True
    transaction.act_as(c, keys.OPERATOR)
    try:
        if not c.execute("SELECT 1 FROM node WHERE id = %s", (bid,)).fetchone(): return False
        got = c.execute(DECLARED_NODES, (bid,)).fetchone()
        lim = got[0] if got and isinstance(got[0], int) and not isinstance(got[0], bool) and got[0] >= 0 else cfg["open_nodes"]
        c.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, 'signin')",
                  (bid, json.dumps({"meter": "nodes", "limit": lim, "again": "counter missing"})))
        return True
    finally: transaction.act_as(c, me)


FILED = object()   # refs: the filings open_guard let through for connector_files, read by connector_record
OPEN_OUT = "an open person shares, joins and files only within its own (itself and its own group)"


def open_guard(c, me, a, refs):
    """Open sign-in: an open session writing as itself puts nothing of its own in anyone else's sight.
    A see or change grant (added or renewed) and a member link take as their holder (src) only the person or its own group (the Group
    sign-in writes at the person's key, signin/new_account.py own_nodes). Filing (in) goes only into a collection whose live see or
    change holders, on it and on every collection it is in, are all the person or that group, each judged with change (so every grant on
    it is readable here; one it may not change refuses). A node in a key space goes only in that group's. Ending a link is untouched.
    The database holds the same fence as rows of its rules (the classes open and connector) and decides again as it writes. This one answers
    first: 403, the whole write rolled back; where the two differ is counted (limits/write_rules.py).
    The fence's exceptions are the lift rows alone (core_write_rule_lift, through write_rules.says), for the caller's class: a lift of
    a member, see or change link must name its holder, and a node in a key space is never lifted. A connector
    holding the operator's role (class "connector", request/context.py session_class) files (kind 5) where the rows let it, the filing
    kept in refs (FILED) for connector_record."""
    op = a.get("op")
    if op not in ("link", "node"): return
    own = {me, keys.key_id(me, "account-group:" + me)}
    if op == "node":
        if a.get("space") is not None and transaction.R(refs, a["space"], "space") not in own: raise fence_out(c, me, "make", 0, None, transaction.R(refs, a["space"], "space"))
        return
    k = kinds.kind_of(a.get("kind"))
    s, d = transaction.R(refs, a.get("src"), "src"), transaction.R(refs, a.get("dst"), "dst")
    if write_rules.says(c, k, s, d):  # the lift rows alone decide (no rule, no lift)
        if k == 5: refs.setdefault(FILED, []).append((s, d))
        return
    if k in (1, 2, 3) and s not in own: raise fence_out(c, me, "add", k, s, d)
    if k == 5:
        ts = [d] + [str(x[0]) for x in c.execute("SELECT anc FROM closure WHERE node = %s AND kind = 5", (d,)).fetchall()]
        if not all(c.execute("SELECT core_may_change(%s)", (t,)).fetchone()[0] for t in ts): raise fence_out(c, me, "add", k, s, d)
        hs = {str(x[0]) for x in c.execute("SELECT DISTINCT src FROM link WHERE dst = ANY (%s::uuid[]) AND kind IN (2, 3) "
                                             "AND (until IS NULL OR until > now())", (ts,)).fetchall()}
        if hs - own: raise fence_out(c, me, "add", k, s, d)


def fence_out(c, me, op, k, s, d):
    """open_guard's refusal, with the database's own decision put beside it (write_rules.ask: counted, never used)"""
    write_rules.ask(c, context.class_now(me), op, k, s, d, psycopg.Error)
    return errors.Fail(403, OPEN_OUT, reason="not_allowed")


def new_filings(ops, account_folders):
    """Match only a link from an earlier create alias to a resolved account collection.
    The actual ids and creation results are checked again before commit."""
    made, filings = {}, {}
    for i, op in enumerate(ops):
        if op.get("op") == "node" and isinstance(op.get("as"), str) and not any(
                k in op for k in ("space", "id")):
            made[op["as"].lstrip("$")] = i
        if (op.get("op") == "link" and op.get("dst") in account_folders
                and kinds.kind_of(op.get("kind")) == 5 and isinstance(op.get("src"), str)):
            j = made.get(op["src"].lstrip("$"))
            if j is not None:
                filings[i] = j
    return filings


def limit(name):
    """one number from the operator's Limits record (limits/limits.py); missing or invalid: 503, as every reader of it answers.
    A 503 met on the way keeps its reason (busy, deadlock, lock_wait, bound), so the caller still knows why and to retry"""
    try: return limits.get(name)
    except (limits.Missing, errors.Fail) as e:
        if isinstance(e, errors.Fail) and e.status == 503 and e.extra.get("reason"): raise
        raise errors.Fail(503, "refused while the operator's limits are unreadable (%s)" % (e,)) from e


def no_limited(what):
    """claim and done write through a transaction of their own, outside write()'s budget: never an open person's.
    One refusal for both doors: the routes (server/doors.py v_claim, v_done) and the generic tools claim and done"""
    if getattr(context.AGENT, "limited", None): raise errors.Fail(403, "an open person account may not %s queue items" % what)
