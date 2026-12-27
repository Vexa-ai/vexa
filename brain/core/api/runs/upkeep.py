"""What time brings on: grants that lapse, records that end with their owner, records that go stale, runs kept long enough, and the
rights connections declare."""

import time

from core.api.connections import calls
from core.api.records import keys as records_keys
from core.api.records import kept
from core.api.records import used
from core.api.request import transaction
from core.api.runs import events_fill
from core.api.runs import figures
from core.api.runs import loading
from core.api.runs import rows
from core.api.runs import state as runs_state

STALE_BATCH, STALE_BATCHES = 200, 5   # records a call, calls a visit: at most 1,000 records marked stale a day
STALE_EVERY_S = 86400.0
_NEXT_STALE = [0.0]


def tick(w):
    """One turn of the upkeep loop: what time ended, what ended with it, and, while automations run, the rights connections declare. One
    that fails is counted and the next is done."""
    figures.phase("clock", w.clock)
    with w.lk: named, w.ends_named = w.ends_named, False
    figures.phase("lifetime", lambda: w.lifetime(named))
    if w.wid: figures.phase("events", lambda: events_fill.turn(w.wid, 200))
    figures.phase("stale", w.stale)
    if w.wid and time.monotonic() >= runs_state.NEXT_RUNS[0]:
        receipts, counters, copied = kept.upkeep(w.wid, runs_state.LIM, 200)
        full = rows.let_go(w.wid, runs_state.LIM) >= runs_state.LIM or max(receipts, counters) >= runs_state.LIM or copied
        runs_state.NEXT_RUNS[0] = time.monotonic() + (0 if full else runs_state.RUNS_END_S)   # more is due: the next turn goes on
    if w.active and calls.CFG and time.monotonic() >= runs_state.NEXT_DECLARED[0]:
        runs_state.NEXT_DECLARED[0] = time.monotonic() + runs_state.CLAIM_S
        figures.phase("connections", w.connections_pass)


class Upkeep:

    def lifetime(s, ch):
        """Dependents of ended owners end (core_end_cascade), as the worker: life_batch nodes a transaction, at most life_batches in one
        turn."""
        if runs_state.LIFE_ON[0] is None:
            with transaction.tx(transaction.ALL) as c: runs_state.LIFE_ON[0] = c.execute("SELECT to_regprocedure('core_end_cascade(integer)') IS NOT NULL").fetchone()[0]
        # on() reads the Limits record only when worker_on is true, and this runs either way
        if not runs_state.LIFE_ON[0] or not s.limits(): return
        wid, now = s.wid or records_keys.key_id(s.op, "core:worker"), time.monotonic()
        if ch or now >= runs_state.NEXT_LIFE[0]:
            runs_state.NEXT_LIFE[0] = now + runs_state.CLAIM_S
            for _ in range(loading.LIMS["life_batches"]):
                with transaction.tx(wid) as c: k = c.execute("SELECT core_end_cascade(%s)", (loading.LIMS["life_batch"],)).fetchone()[0]
                if k < loading.LIMS["life_batch"]: break
            else: runs_state.NEXT_LIFE[0] = now   # more is due: the next turn goes on

    def stale(s):
        """Records unused past their kind's term are marked stale (core_stale_mark), in one bounded visit a day; nothing while life_used
        is off"""
        if not used.on() or time.monotonic() < _NEXT_STALE[0]: return
        _NEXT_STALE[0] = time.monotonic() + STALE_EVERY_S
        wid = s.wid or records_keys.key_id(s.op, "core:worker")
        for _ in range(STALE_BATCHES):
            with transaction.tx(wid) as c: k = c.execute("SELECT core_stale_mark(%s)", (STALE_BATCH,)).fetchone()[0]
            if k < STALE_BATCH: break

    def clock(s):
        """Grants past their end time get their lapse record (core_lapse_due, at most LIM a call). After a full batch the next turn calls
        again."""
        t = time.time()
        with s.lk: named, s.clock_named = s.clock_named, False
        if not named and t < s.next_lapse: return
        wid = s.wid or records_keys.key_id(s.op, "core:worker")   # on() sets s.wid only while automations are on; this runs either way
        with transaction.tx(wid) as c: n, nxt = c.execute("SELECT lapsed, next_due FROM core_lapse_due(%s)", (runs_state.LIM,)).fetchone()
        s.next_lapse = t if n >= runs_state.LIM else min(t + runs_state.CLAIM_S, nxt.timestamp() if nxt else t + runs_state.CLAIM_S)
