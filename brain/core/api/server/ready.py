"""Whether this process may take requests, and what it says about itself."""

import os
import time

from core.api.records import listener, pace
from core.api.records import write_rules
from core.api.request import postgres
from core.api.request import time_bound
from core.api.runs import figures

READY_STALE_S = 3.0   # the listener ticks 4 times a second; no answer for this long and the pod is not ready


def readyz():
    """(status, body): the change listener is connected and its last tick answered within READY_STALE_S (records/listener.py), and,
    when BRAIN_SCHEMA_SEQ is set (deploy/), the recorded schema step runs this code. Nothing here waits on the request pool: the
    listener's own connection is the database check, so a busy pool never fails the probe."""
    want = os.environ.get("BRAIN_SCHEMA_SEQ", "")
    # the change listener is one more connection of this process, outside the pool (at most BRAIN_POOL_MAX + 1;
    # shared/deploy/proofs/capacity.py counts it). It starts with the first readiness probe or the first waiting stream, whichever
    # comes first; the process is not ready until it is connected.
    L = listener.ensure(listener.dsn())
    if not L.up: return 503, {"ok": False, "error": "listener: not connected"}
    if time.monotonic() - L.last_ok > READY_STALE_S: return 503, {"ok": False, "error": "database: no answer for %.0f s" % (time.monotonic() - L.last_ok)}
    p = postgres.pool.get_stats() if postgres.pool else {}   # the pool is shown, never judged: judging it would take a loaded pod out
    seen = {"pool": {"size": p.get("pool_size"), "free": p.get("pool_available"), "max": p.get("pool_max")},
            "busy_s": round(time.monotonic() - time_bound._busy[0], 1) if time_bound._busy[0] else None,
            "leader": bool(L.leader),   # this process has the worker lock; two "true" at once = a double leader
            "pooled": L.pooled,   # why the listener's session is pooled (then never leader), else None
            "worker_phase_errors": figures.phase_errors(),   # failures a tick's phase caught, by phase (never silent)
            "write_rules": write_rules.seen(),
            "write_rules_coverage": write_rules.coverage(),   # how often the rules were asked beside the open fence, each side
            "worker": dict(figures.seen(), leader=bool(L.leader)),   # the worker's own counters and timings, from memory (no query)
            "search_queue": L.search_queue,   # the leader's last drain: pairs queued (read up to 10000), oldest age in s; from memory
            "drain_pace": pace.shown(),   # the fills' rest as a multiple of their call, and the queue's longest rest in s (DRAIN_REST, DRAIN_REST_S)
            "tool_lookup": L.tool_lookup,   # the last look-up of the tools packages declare: its ms, the class of its error or null, when; from memory
            "fills": L.fills}   # whether each fill of older records has ended, as core_fills answered at the last schema read; from memory
    if not want: return 200, dict({"ok": True}, **seen)
    r = L.schema
    # forward-only schema: this code runs on the database's step if that step is at least ours and still runs code of our step
    ok = bool(r) and r[0] >= int(want) and (r[1] if r[1] is not None else r[0]) <= int(want)
    body = dict({"ok": ok, "schema": r[0] if r else None, "compat_min": r[1] if r else None, "code_step": int(want)}, **seen)
    return (200 if ok else 503), body
