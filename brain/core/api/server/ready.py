"""Whether this process may take requests, and what it says about itself.

Ready means: the change listener's own session is connected, its last tick answered within READY_STALE_S, and the base is of the finished
form at a step this code runs on (CODE_STEP: the newest step of this image's ledger, sql/steps/ledger). A base of another form is never served: the process stays not ready
and says why. Nothing here waits on the request pool, and nothing here asks the database: the answer comes from what the listener saw. A probe learns ok and why not; the figures
of the process are the operator's (figures(), in /ops/counters as `process`).
"""

import time

from core.api.stream import listener
from core.api.limits import write_rules
from core.api.request import postgres
from core.api.request import time_bound
from core.api.runs import figures as runs_figures

READY_STALE_S = 3.0   # the listener ticks 4 times a second; no answer for this long and the process is not ready
CODE_STEP = max(listener.ledger().values())   # this code's step: the newest of its own ledger
OLD_FORM = "the base is not of the finished form; this image serves only the finished schema: carry the base into it first (core/sql/carry)"


def why_not(L, want=CODE_STEP):
    """the reason this process is not ready, or None"""
    if not L.up: return "listener: not connected"
    if time.monotonic() - L.last_ok > READY_STALE_S: return "database: no answer for %.0f s" % (time.monotonic() - L.last_ok)
    if not L.finished: return OLD_FORM + " (its schema: %s)" % (L.name or "none named")
    seq, compat_min = L.schema
    # forward-only schema: this code runs on the base's step if that step is at least ours and still runs code of our step
    if not (seq >= want and (compat_min if compat_min is not None else seq) <= want):
        return "the base is at step %s (runs code from step %s); this code is of step %s" % (seq, compat_min, want)
    return None


def readyz():
    """(status, {ok, error, schema, compat_min, code_step}): what a probe and a roll need (the base's step, the oldest code it runs, this
    code's step), and nothing that maps the process for a caller nobody signed in. The listener starts
    with the first readiness probe or the first waiting stream, whichever comes first."""
    L = listener.ensure(listener.dsn())
    why = why_not(L)
    steps = {"schema": L.schema[0] if L.schema else None, "compat_min": L.schema[1] if L.schema else None,   # whole numbers: a roll reads them
             "code_step": CODE_STEP}
    return (503, dict(ok=False, error=why, **steps)) if why else (200, dict(ok=True, **steps))


def figures():
    """what this process says about itself, for the operator alone (/ops/counters)"""
    L = listener.ensure(listener.dsn())
    p = postgres.pool.get_stats() if postgres.pool else {}   # the pool is shown, never judged: judging it would take a loaded process out
    return {"pool": {"size": p.get("pool_size"), "free": p.get("pool_available"), "max": p.get("pool_max")},
            "busy_s": round(time.monotonic() - time_bound._busy[0], 1) if time_bound._busy[0] else None,
            "schema": L.schema[0] if L.schema else None, "compat_min": L.schema[1] if L.schema else None,
            "code_step": CODE_STEP,
            "leader": bool(L.leader),   # this process holds the leader lock; two "true" at once = a double leader
            "pooled": L.pooled,         # why the listener's session is pooled (then never leader), else None
            "keeping_failed": dict(L.keeping.failed),   # the leader's jobs whose last try failed, by job
            "wake_failed": L.failed,    # subscribers of the wake that raised (said on stderr once a minute)
            "worker_phase_errors": runs_figures.phase_errors(),
            "write_rules": write_rules.seen(),
            "write_rules_coverage": write_rules.coverage(),
            "worker": dict(runs_figures.seen(), leader=bool(L.leader))}
