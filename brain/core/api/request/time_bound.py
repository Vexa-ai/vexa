"""Requests under way and the time each may take; a request past its bound is ended."""

import contextlib
import os
import threading
import time

from core.api.request import context
from core.api.request import errors

# A transaction open longer than TX_MAX_S holds the stream back for every reader: it is read up to the oldest open one. The bound runs
# from the request's arrival and covers the wait for the pool, which the login's transaction_timeout does not see, so a watchdog cancels
# the running statement of any API transaction past it, every 0.1 s until it ends: the next statement fails, the transaction rolls back, the caller gets 503. Gaps between statements are bounded by
# core_app's idle_in_transaction_session_timeout, single statements by its statement_timeout.
# Inside a request the bound runs from the request's arrival (route() sets AGENT.t0) and covers the wait for the pool too
# (Slot); a request that waits on purpose (a stream's wait, a feed) gives each of its transactions the whole bound (long_lived()).
TX_MAX_S = float(os.environ.get("BRAIN_TX_MAX_S", "30"))
# One request may take longer: a release of packages, looked at or put in force (records/releases.py). The
# database runs one at a time for everyone, one at a time at each group, and one at a time for each person. What is in front of the API waits longer than this for its answer (60 s in edge/hosts/brain.caddy), so none is written unsaid.
RELEASE_MAX_S = 55.0
_open = {}; _open_lk = threading.Lock()  # type: ignore[var-annotated]   # {connection: when its transaction's bound ends}
def _watchdog():
    while True:
        time.sleep(0.1); now = time.monotonic()
        with _open_lk: late = [c for c, end in _open.items() if now > end]
        for c in late:
            try: c.cancel_safe(timeout=1)
            except Exception: pass
threading.Thread(target=_watchdog, daemon=True, name="tx-watchdog").start()


def arrival():
    """when the current request arrived (route() sets it); now, on a thread outside a request or in a long-lived request"""
    return getattr(context.AGENT, "t0", None) or time.monotonic()


def most():
    """the current request's bound in seconds: TX_MAX_S, but inside longer()"""
    return getattr(context.AGENT, "most_s", None) or TX_MAX_S


@contextlib.contextmanager
def longer(seconds):
    """what this request does in here has `seconds` from its arrival, and nothing after it or on another thread has. One statement may
    take as long only where its transaction says so (statement_ms)"""
    context.AGENT.most_s = seconds
    try: yield
    finally: context.AGENT.most_s = None


def left():
    """seconds left of the current request's bound: most() from its arrival"""
    return most() - (time.monotonic() - arrival())


def statement_ms():
    """statement_timeout for a transaction in longer(): what is left of the bound and 1 s, so that the watchdog ends it, and the
    database does when no cancel gets there"""
    return "%dms" % max(1, int((left() + 1.0) * 1000))


def long_lived():
    """a request that waits on purpose (a stream's wait, a feed's open answer): from here each transaction has its own bound"""
    context.AGENT.t0 = None


LEAVING = [False]   # set by SIGTERM's handler, which does nothing else (it takes no lock); worker.leave and a stream's wait look at it
REQS: set = set()   # the requests being answered now (their handlers); worker.leave waits for them, within its LEAVE_S


def unheld(h):
    """an answer that stays open for minutes (a feed, an own stream): a stopping process does not wait for it; its reader joins again"""
    REQS.discard(h)


_busy = [0.0]   # when this process last answered busy (readyz shows it)


def busy():
    _busy[0] = time.monotonic()
    return errors.Fail(503, "busy, retry", reason="busy")


def db_time(t):
    """a request's time in the database (the wait for a pooled slot and the time it was held) and its transaction
    count, for the one log line per call (route() starts them; a thread outside a request keeps none)"""
    d = getattr(context.AGENT, "db", None)
    if d is not None: d[0] += (time.monotonic() - t) * 1000; d[1] += 1


def wait_ms():
    """lock_timeout for a transaction that starts now: the time left less 1 s, so a statement that waits on another write's lock from
    the start is refused as 55P03 (lock_wait) before _open cancels it at the bound (bound)"""
    return "%dms" % max(1, int((left() - 1.0) * 1000))
