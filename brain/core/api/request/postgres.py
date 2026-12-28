"""The pool of connections, and what a statement waited for."""

import os
import psycopg
import re
import threading
import time
from psycopg_pool import PoolTimeout

from core.api import ports
from core.api.request import context
from core.api.request import errors
from core.api.request import statement_times
from core.api.request import time_bound

pool = None


# What a slow statement waits on. In a request that asks for the database's timing (statement_times.db_timed), a statement still running
# after WAIT_FIRST_S is looked at every WAIT_EVERY_S from a connection of its own: its wait_event_type and wait_event from
# pg_stat_activity (wait.<type>.<event>, or wait.cpu when it waits on nothing), and for a lock each holder's backend type with the leading
# word of its statement, at most 16 letters, else "other" (lockby.<backend type>.<word>). Names and counts only, never a statement's text
# or a value. They are added to the AGENT.timed that the Server-Timing header answers (calls = looks, ms = looks x WAIT_EVERY_S).
WAIT_FIRST_S, WAIT_EVERY_S = 0.1, 0.1
WAIT_SQL = ("SELECT a.wait_event_type, a.wait_event, ARRAY(SELECT b.backend_type || '.' || coalesce(lower(left(substring(b.query from '^[[:space:]]*([A-Za-z]+)'), 16)), 'other') "
            "FROM pg_stat_activity b WHERE b.pid = ANY (pg_blocking_pids(a.pid))) FROM pg_stat_activity a WHERE a.pid = %s")
WAIT_NAME = re.compile(r"[^A-Za-z0-9_.-]")
_waitc = {"c": None, "lock": threading.Lock()}


def wait_look(pid):
    """(type, event, [holder, ...]) of backend pid, from the prober's own autocommit connection (made once, on first use)"""
    with _waitc["lock"]:
        try:
            if _waitc["c"] is None or _waitc["c"].closed:
                _waitc["c"] = ports.wired().database.connect(os.environ["BRAIN_DSN"], connect_timeout=2, options="-c statement_timeout=500")
            r = _waitc["c"].execute(WAIT_SQL, (pid,)).fetchone()
        except psycopg.Error:
            _waitc["c"] = None
            return None
    return r


class WaitProbe:
    """looks at one statement's backend while it runs (WAIT_FIRST_S, then every WAIT_EVERY_S), adding to the request's timed dict"""
    def __init__(s, pid, timed):
        s.pid, s.timed, s.done = pid, timed, threading.Event()
        s.th = threading.Thread(target=s.run, daemon=True); s.th.start()

    def add(s, name):
        name = WAIT_NAME.sub("_", name)[:64]
        e = s.timed.setdefault(name, [0, 0.0]); e[0] += 1; e[1] += WAIT_EVERY_S * 1000

    def run(s):
        if s.done.wait(WAIT_FIRST_S): return
        while not s.done.is_set():
            r = wait_look(s.pid)
            if r is None: return
            typ, ev, holders = r
            s.add("wait.%s.%s" % (typ, ev) if typ else "wait.cpu")
            for h in (holders or [])[:4]: s.add("lockby." + str(h))
            s.done.wait(WAIT_EVERY_S)

    def stop(s): s.done.set()


class TimedCursor(psycopg.Cursor):
    """the pool's cursor: conn.execute and every cursor go through it, timed by statement name (stmt_time); in a request that
    prefers the core's timing, a slow statement's waits too (WaitProbe)"""
    def execute(self, query, params=None, **kw):
        t = time.monotonic()
        timed, pid = getattr(context.AGENT, "timed", None), getattr(self.connection, "_wait_pid", None)
        probe = None
        if timed is not None and pid:                        # set by tx() only in a transaction that prefers the core's timing
            try: probe = WaitProbe(pid, timed)
            except Exception: probe = None
        try: return super().execute(query, params, **kw)
        finally:
            if probe: probe.stop()
            statement_times.stmt_time(statement_times.stmt_name(query), t)

    def executemany(self, query, params_seq, **kw):
        t = time.monotonic()
        try: return super().executemany(query, params_seq, **kw)
        finally: statement_times.stmt_time(statement_times.stmt_name(query), t)


class Slot:
    """a pool slot inside the request's bound: the wait for it counts (PoolTimeout: 503 busy), and _open cancels its
    statements once the bound from the request's arrival has passed"""
    def __enter__(s):
        s.t = time.monotonic()
        w = time_bound.left()
        if w <= 0: raise errors.Fail(503, "the transaction ran past the bound (%gs): retry smaller" % time_bound.most(), reason="bound")
        s.cm = pool.connection(timeout=w)
        try: s.c = s.cm.__enter__()
        except PoolTimeout as exc: time_bound.db_time(s.t); raise time_bound.busy() from exc
        statement_times.stmt_time("slot_wait", s.t)
        with time_bound._open_lk: time_bound._open[s.c] = time_bound.arrival() + time_bound.most()
        return s.c
    def __exit__(s, *a):
        with time_bound._open_lk: time_bound._open.pop(s.c, None)
        try: s.cm.__exit__(None, None, None)
        finally: time_bound.db_time(s.t)
