"""Who leads: the one process of a brain that holds the leader lock, and so runs the worker and keeps the stream (stream/leader.py).

The lock is a SESSION lock (pg_try_advisory_lock(LEADER_KEY)) on the listener's own connection: it lives and dies with that session, so a
lost process or connection hands the lead to another within TRY_S.

Fail closed on a pooled session. Through PgBouncer in transaction mode a session lock stays on one server connection that the pooler lends
to every client, and several processes would lead at once. So the session pins itself at its start, its backend pid and a tag of this
process (a session setting), and every lock try and every tick reads both back in the same statement. Seen once on another backend or
with another tag, the process holds that its session is pooled for the rest of its life, never leads, and says so on stderr once a minute
and in /readyz. The cure is configuration (BRAIN_LISTEN_DSN direct; chart: pooler.listenDirect true), never a second leader.
"""

import json
import sys
import time
import uuid

import psycopg

LEADER_KEY = 0x62726e776b  # one leader per brain
TRY_S = 5.0                # a process that does not lead tries the lock again this often: one short statement


class Lead:
    def __init__(s):
        s.leader = False                      # this process holds the lock, on its own session
        s.pid, s.tag = None, uuid.uuid4().hex # the session's backend pid as pinned at its start; this process's tag
        s.pooled, s._said = None, 0.0         # why this process's session is pooled (for its whole life), and when that was last said
        s.tried = 0.0

    def lost(s):
        """the session is gone, and the lock with it"""
        s.leader, s.pid = False, None

    def pin(s, c):
        """pins a new session: its backend pid, and this process's tag as a session setting"""
        if s.pid is None: s.pid = c.execute("SELECT pg_backend_pid(), set_config('brain.listener', %s, false)", (s.tag,)).fetchone()[0]

    def own(s, pid, tag, what):
        """True when a statement ran on this process's own session: the pinned backend and this process's tag. The pid alone is not
        enough: through a pooler another process can land on the same backend. Anything else: pooled, for the life of the process"""
        if pid == s.pid and tag == s.tag: return True
        s._pooled("%s ran on backend %s with tag %s; this session was pinned on backend %s with this process's tag: a pooled session"
                  % (what, pid, "none" if tag is None else ("this process's" if tag == s.tag else "another process's"), s.pid))
        return False

    def try_lock(s, c):
        """tries the lock once on c -> whether this process leads now"""
        s.tried = time.monotonic()
        if s.pooled: return False
        s.pin(c)
        # The lock is taken only on this process's own session, in the same statement that checks it: a lock taken on a pooled
        # session would stay held on a lent server connection, and no process could lead.
        got, pid, tag = c.execute("SELECT CASE WHEN pg_backend_pid() = %s AND current_setting('brain.listener', true) = %s"
                                  " THEN pg_try_advisory_lock(%s) END, pg_backend_pid(), current_setting('brain.listener', true)",
                                  (s.pid, s.tag, LEADER_KEY)).fetchone()
        s.leader = s.own(pid, tag, "the lock try") and bool(got)
        return s.leader

    def due(s):
        """whether a process that does not lead should try the lock now"""
        return not s.leader and not s.pooled and time.monotonic() - s.tried >= TRY_S

    def _pooled(s, why):
        if s.pooled is None: s.pooled = why
        s.leader = False
        if time.monotonic() - s._said > 60:
            s._said = time.monotonic()
            print(json.dumps({"t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "listener": "pooled", "leader": "refused", "why": s.pooled,
                              "fix": "set BRAIN_LISTEN_DSN to a direct database DSN (chart: pooler.listenDirect true)"}), file=sys.stderr, flush=True)


SEQ_N = 5000          # rows numbered per tick, at most
UPKEEP_S = 3600.0     # the stream's pieces are kept this often: they are made two days ahead and go by days


class Keeping:
    """Who keeps the stream: the leader's jobs, run on its own session at each tick. The sequencer gives the rows of
    change_in their positions; the upkeep, about once an hour, makes the pieces of the days ahead and drops those past the term; the worker's
    identity is made once where it is missing. A failed job is kept by its kind and sqlstate until it next succeeds (/ops/counters)."""

    def __init__(s):
        s.failed = {}                       # job -> its last error (class and sqlstate), until it next succeeds
        s.worker_made = False
        s._upkeep_at = 0.0

    def tick(s, c):
        """the jobs due now, on the leader's session c"""
        s._job(c, "sequence", "SELECT core_change_seq(%s)", (SEQ_N,))
        if time.monotonic() >= s._upkeep_at:
            s._upkeep_at = time.monotonic() + UPKEEP_S
            s._job(c, "upkeep", "SELECT core_change_upkeep()", ())
        if not s.worker_made: s.make_worker(c)

    def make_worker(s, c):
        """the worker's identity, made where it is missing; once a process"""
        s.worker_made = s._job(c, "worker", "SELECT core_worker_ensure()", ())

    def _job(s, c, name, sql, args):
        try: c.execute(sql, args).fetchone()
        except psycopg.Error as e:
            if c.closed or c.broken: raise
            s.failed[name] = "%s %s" % (type(e).__name__, e.sqlstate or "")   # never its text: a database error may quote a row
            return False
        s.failed.pop(name, None)
        return True
