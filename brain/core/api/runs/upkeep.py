"""What time brings on: grants that lapse, records that end with their owner, runs kept long enough, and the
rights connections declare."""

import time

import psycopg

from core.api.limits import limit_rules
from core.api.connections import calls
from core.api.connections import declared_accounts
from core.api.connections import broker_sight
from core.api.records import keys as records_keys

from core.api.request import transaction
from core.api.runs import figures
from core.api.runs import loading
from core.api.runs import outcomes
from core.api.runs import rows
from core.api.runs import state as runs_state

END_BATCH = 500   # rows each term lets go in one pass
CLOCK_S = 10.0   # a write somewhere may be a grant that ends soon: the clock looks again no sooner than this after its last look


def tick(w):
    """One turn of the upkeep loop: what time ended, what ended with it, and, while automations run, the rights connections declare. One
    that fails is counted and the next is done."""
    figures.phase("clock", w.clock)
    with w.lk: named, w.ends_named = w.ends_named, False
    figures.phase("lifetime", lambda: w.lifetime(named))
    if time.monotonic() >= runs_state.NEXT_RUNS[0]:
        wid = w.worker_id()
        did = {"terms": 0, "runs": 0}
        figures.phase("terms", lambda: did.update(terms=end(wid, END_BATCH)))
        figures.phase("runs_end", lambda: did.update(runs=rows.let_go(wid, END_BATCH)))
        full = max(did.values()) >= END_BATCH
        runs_state.NEXT_RUNS[0] = time.monotonic() + (0 if full else runs_state.RUNS_END_S)   # more is due: the next turn goes on
    if w.active and calls.CFG and time.monotonic() >= runs_state.NEXT_DECLARED[0]:
        runs_state.NEXT_DECLARED[0] = time.monotonic() + runs_state.CLAIM_S
        figures.phase("connections", w.connections_pass)


def said(what, e):
    """a pass that failed, said by the error's kind and sqlstate, never its text"""
    runs_state.bump("errors")
    print("worker: %s failed: %s %s; tried again at the next turn" % (what, type(e).__name__, getattr(e, "sqlstate", "") or ""), flush=True)


class Upkeep:

    def worker_id(s):
        """the worker's identity, its seed key core:worker: on() sets s.wid only while automations are on, and time ends things either way"""
        return s.wid or records_keys.key_id(s.op, "core:worker")

    def lifetime(s, ch):
        """Dependents of ended owners end (core_end_cascade), as the worker: life_batch nodes a transaction, at most life_batches in one
        turn."""
        lims = loading.LIMS if s.limits() else limit_rules.LIFE_UNSET   # the ends hold without a Limits record too
        wid, now = s.worker_id(), time.monotonic()
        if ch or now >= runs_state.NEXT_LIFE[0]:
            runs_state.NEXT_LIFE[0] = now + runs_state.CLAIM_S
            for _ in range(lims["life_batches"]):
                with transaction.tx(wid) as c: k = c.execute("SELECT core_end_cascade(%s)", (lims["life_batch"],)).fetchone()[0]
                if k < lims["life_batch"]: break
            else: runs_state.NEXT_LIFE[0] = now   # more is due: the next turn goes on

    def clock(s):
        """Grants past their end time get their lapse record (core_lapse_due, at most LIM a call). After a full batch the next turn calls
        again. A known end is met at its time; a write that was named waits until CLOCK_S after the last look."""
        t = time.time()
        with s.lk:
            if t < s.next_lapse and not (s.clock_named and t >= s.clock_at + CLOCK_S): return
            s.clock_named, s.clock_at = False, t
        wid = s.worker_id()
        with transaction.tx(wid) as c: n, nxt = c.execute("SELECT lapsed, next_due FROM core_lapse_due(%s)", (runs_state.LIM,)).fetchone()
        s.next_lapse = t if n >= runs_state.LIM else min(t + runs_state.CLAIM_S, nxt.timestamp() if nxt else t + runs_state.CLAIM_S)

    def connections_pass(s):
        """The worker's passes over the connections: the declared rights, and broker_sight.withdraw_pass, which takes back the
        broker's sight that a failed connect left. A failure is said by its kind alone (a database error's text may quote a row), and a
        later turn tries again."""
        try:
            r = declared_accounts.declared_pass()   # rights newly declared reach every Person
            s.again_due = s.again_due or bool(r and r.get("added"))
            if s.again_due: s.again(outcomes.RIGHTS_WORD); s.again_due = False   # one that failed halfway is done again on the next turn
        except Exception as e: said("the declared rights", e)
        try: broker_sight.withdraw_pass()
        except Exception as e: said("the broker's sight taken back", e)


ENDS = "core_receipts_end", "core_meters_end", "core_events_end", "core_tool_sessions_end", "core_consents_end"


def end(wid, lim):
    """one turn: at most lim of each kind past its term let go, each in its own transaction -> the most any one let go; a full batch
    means more is due. One that fails holds up none of the others; the first failure is raised after all have run."""
    most, failed = 0, None
    for name in ENDS:
        try:
            with transaction.tx(wid) as c: most = max(most, c.execute("SELECT %s(%%s)" % name, (lim,)).fetchone()[0])
        except psycopg.Error as e: failed = failed or e
    if failed: raise failed
    return most
