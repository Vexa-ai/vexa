"""The change listener: one session of its own per process, which looks at the stream four times a second.

On it three things are done, each in its own file:
  who wakes     stream/wake.py: the nodes that changed wake the readers that wait on them
  who leads     stream/leader.py: the leader lock, held by this session; one process of a brain leads
  who keeps up  stream/leader.py: the leader's jobs, the stream's positions and pieces and the worker's identity

A tick asks core_change_nodes(after, LIM): which nodes changed after the last position it saw. Nothing is on the write path: no trigger,
no notification, no lock at commit. A missed tick (the connection dropped, a restart) costs time, never an event: every waiting reader
reads when it arrives and when its wait ends, and after a (re)connect every waiter is woken once.

At its start the session takes one look at the base (FORM): the name its schema gives itself (core_schema()), found in this code's
ledger (sql/steps/ledger) as a step, the mark of the finished schema. A base of another form gets no worker and no leader, and /readyz says why
(server/ready.py). The session then acts as the worker, the one caller that may ask which records changed. After that it asks nothing
beside its ticks but, while it does not lead, one lock try every leader.TRY_S.

The session is outside the request pool (a process uses at most BRAIN_POOL_MAX + 1; shared/deploy/proofs/capacity.py counts it), so a busy
pool never makes a working process read as not ready. It opens on BRAIN_LISTEN_DSN when set, a direct connection, else on BRAIN_DSN.
"""

import json
import os
import sys
import threading
import time

import psycopg

from core.api import ports
from core.api.stream import leader, wake

TICK_S = 0.25   # 4 times a second
LIM = 1000      # node ids asked per tick; more changed than that: every waiter is woken

LEDGER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "sql", "steps", "ledger")
ROOTCERT = os.environ.get("BRAIN_LISTEN_SSLROOTCERT", "")  # the CA for BRAIN_LISTEN_DSN ('' = libpq's own, PGSSLROOTCERT)


def ledger():
    """this code's ledger (sql/steps/ledger) -> {a schema's name: its step}; the files of each step name their schema by core_schema()"""
    with open(LEDGER) as f: lines = [l.split() for l in f if l.strip() and not l.startswith("#")]
    return {l[2]: int(l[0]) for l in lines}


# The one look at the base: the name of its schema. A base of an older form has no core_schema(), or names one this ledger never had.
FORM = "SELECT core_schema()"


class Listener(wake.Waking):
    def __init__(s, dsn):
        super().__init__()
        s.dsn, s.conn, s.conn_lk = dsn, None, threading.Lock()
        s.lead, s.keeping = leader.Lead(), leader.Keeping()
        s.up, s.last_ok, s.last_error, s._said = False, 0.0, None, 0.0
        s.name, s.schema, s.finished = None, None, False   # the base's schema name, its (step, compat_min), whether it is finished: once a session
        s.counts = {"ticks": 0, "changed": 0, "connects": 0, "failures": 0}

    @property
    def leader(s): return s.lead.leader

    @property
    def pooled(s): return s.lead.pooled

    def _open(s):
        """this process's one session (the listener's and alone()'s), started when there is none; a new one holds no lock yet"""
        with s.conn_lk:
            if s.conn is None or s.conn.closed:
                tls = {"sslrootcert": ROOTCERT} if ROOTCERT else {}   # the direct connection verifies the database, not the pooler
                # TCP keepalives: a connection lost under us fails the next tick's query instead of hanging it
                s.conn = ports.wired().database.connect(s.dsn, application_name="brain-api listener", keepalives=1, keepalives_idle=10,
                                                         keepalives_interval=5, keepalives_count=3, **tls)
                s.lead.lost()
            return s.conn

    def _drop(s, c):
        """closes c if it is still this process's session: the lock lived on it and goes with it"""
        with s.conn_lk:
            if c is None or c is not s.conn: return
            s.lead.lost(); s.conn = None
            try: c.close()
            except Exception: pass

    def _look(s, c):
        """the one look at the base, at the start of a session"""
        try: s.name = c.execute(FORM).fetchone()[0]
        except psycopg.errors.UndefinedFunction: s.name = None
        step = ledger().get(s.name)
        s.schema, s.finished = ((step, step), True) if step else (None, False)   # the ledger holds no compat_min: a step runs its own code

    def _follows(s, c):
        """whether this session may follow the stream: the base is of the finished form, and the session acts as the worker, who alone
        may ask which records changed. The worker is made by the leader where it is missing."""
        s._look(c)
        if not s.finished: return False
        worker = c.execute("SELECT core_worker()::text").fetchone()[0]
        if worker is None and s.lead.try_lock(c): s.keeping.make_worker(c); worker = c.execute("SELECT core_worker()::text").fetchone()[0]
        if worker is None: return False
        c.execute("SELECT set_config('core.caller', %s, false)", (worker,))
        return True

    def _session(s, c):
        s.lead.pin(c)
        follows = s._follows(c)
        after = c.execute("SELECT core_change_mark()").fetchone()[0] if follows else None   # the stream is followed from now
        s.last_ok, s.up = time.monotonic(), True; s.counts["connects"] += 1
        s.wake(None); s.tools_moved()            # ticks may have been missed while down: every waiter reads once, every tool list is checked
        nxt = time.monotonic()
        while True:
            if not follows:                      # a base of another form, or no worker yet: no stream, no work; it looks again every TRY_S
                time.sleep(leader.TRY_S); s.last_ok = time.monotonic()
                if s._follows(c): return         # carried, stepped or made meanwhile: the session starts over, from now
                nxt = time.monotonic(); continue
            nxt += TICK_S; time.sleep(max(0.0, nxt - time.monotonic()))
            hi, nodes, whole, pid, tag = c.execute("SELECT hi, nodes::text[], whole, pg_backend_pid(), current_setting('brain.listener', true)"
                                                   " FROM core_change_nodes(%s, %s)", (after, LIM)).fetchone()
            if not s.lead.pooled: s.lead.own(pid, tag, "a tick")
            s.counts["ticks"] += 1; s.last_ok = time.monotonic()
            if whole: s.counts["changed"] += LIM; s.wake(None)
            elif nodes: s.counts["changed"] += len(nodes); s.wake(nodes)
            if (whole or nodes) and c.execute("SELECT core_tools_moved(%s::bigint, %s::bigint)", (after, hi)).fetchone()[0]: s.tools_moved()
            after = hi
            if s.lead.due(): s.lead.try_lock(c)
            if s.lead.leader: s.keeping.tick(c)
            if time.monotonic() - nxt > 5 * TICK_S: nxt = time.monotonic()   # fell behind (a slow query): don't race to catch up

    def alone(s):
        """True when this process leads the brain's worker. Up, the listener's lock decides. Down, alone() starts the listener's own
        session and tries the same lock in it; the listener goes on in that session when it is back, so the process never holds more
        than one. While the lock is kept and the listener down, each call runs one query in it: a session the server ended fails it, the
        session is dropped, and the answer is no until a new session gets the lock again."""
        if s.up: return s.lead.leader
        c = None
        try:
            c = s._open()
            if s.lead.leader: s.lead.own(*c.execute("SELECT pg_backend_pid(), current_setting('brain.listener', true)").fetchone(), "alone()")
            elif s.finished: s.lead.try_lock(c)
        except Exception as e:
            s.last_error = "alone(): %s: %s" % (type(e).__name__, (str(e).strip().splitlines() or [""])[0][:200])
            s._drop(c)
        return s.lead.leader

    def run(s):
        back = 0.1
        while True:
            t0 = time.monotonic(); c = None
            try: c = s._open(); s._session(c)
            except Exception as e:                # the connection dropped or the database is away: reconnect with backoff
                s.counts["failures"] += 1
                s.last_error = "%s: %s" % (type(e).__name__, (str(e).strip().splitlines() or [""])[0][:200])
                if time.monotonic() - s._said > 10:   # why it is down, once per 10 s at most (readyz only says "not connected")
                    s._said = time.monotonic()
                    print(json.dumps({"t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "listener": "down", "error": s.last_error,
                                      "failures": s.counts["failures"]}), file=sys.stderr, flush=True)
            s.up = False; s._drop(c)
            if time.monotonic() - t0 > 30: back = 0.1   # a session that lived starts the backoff over
            time.sleep(back); back = min(back * 2, 2.0)

    def start(s):
        threading.Thread(target=s.run, daemon=True, name="change-listener").start()
        return s


def dsn():
    """the listener's database: BRAIN_LISTEN_DSN (a direct connection, so the leader lock is this process's alone), else BRAIN_DSN"""
    return os.environ.get("BRAIN_LISTEN_DSN") or os.environ.get("BRAIN_DSN", "")


L = None   # the process's listener; started by ensure() from the first readiness probe or the first waiting stream
_start_lk = threading.Lock()


def ensure(dsn):
    """the process's one listener, started on first use (idempotent)"""
    global L
    if L is None:
        with _start_lk:
            if L is None: L = Listener(dsn).start()
    return L
