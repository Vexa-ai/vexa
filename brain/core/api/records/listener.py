"""The change listener: one per server. It looks for new changes and wakes whoever waits for them.

No trigger announces a change: each process holds ONE database connection of its own (outside the pool, so the process uses at most
BRAIN_POOL_MAX + 1; shared/deploy/proofs/capacity.py counts it) and every TICK_S asks core_stream_changes(lo, lim) which nodes changed
in the stream's newly closed window [lo, hi). It wakes the GET /v1/stream requests waiting on those nodes, and moves lo to hi. Nothing
is on the write path: no trigger, no notification, no lock at commit.

The listener only WAKES. A woken request (records/changes.py stream) reads core_stream(...) as its own caller, so access is checked per
event there. The window is the stream's own, so a change the listener names is already readable by the request it wakes. A missed tick
(the connection dropped, a restart) costs latency, never an event: every waiting request reads when it arrives and when its wait ends,
and after a (re)connect the listener wakes every waiter once.

Cost: one small query per process every TICK_S, whatever the number of waiting requests; plus one read per woken request.

Readiness: server/ready.py answers from this connection, never from the request pool, so a busy pool does not make a process that works
read as not ready. The database answers when a tick answered in the last few seconds, and the schema record is the one this connection
read (at connect and every SCHEMA_S).

One leader per brain: at connect and every SCHEMA_S this connection asks pg_try_advisory_lock(LEADER_KEY); the process that holds it
(leader) does the worker's work that only one process may do, the others stand by. Runs are claimed by the leader alone, or by every
process when BRAIN_RUNS_EVERYWHERE is true (runs/worker.py). The lock lives and dies with this connection, so a lost process or
connection hands the lead to another within SCHEMA_S. While the listener is down the worker's loop calls alone(), which starts this same
session and tries the same lock in it; the listener then goes on in that session, so one session serves both.

The worker's identity: the leader calls core_worker_ensure() once per process at a schema read (it makes the identity, its
core_worker_id entry and its three grants where they are missing; a second call writes nothing). runs/worker.py on() calls it too,
before it reads the identity.

The tool counter: on a tick that named changed nodes, the listener also reads core_tools_moved(lo, hi): could that window have moved
anyone's tool list? When it could, tools_ver goes up by one and the tool subscribers are called (core/api/mcp/endpoint.py: one shared
list per caller key, rebuilt once, then fanned out to its streams). A (re)connect moves tools_ver too (ticks may have been missed). On a
database without that function every window that named a node moves it.

The search index fill: the leader fills the entries of search_idx that lack their seq and derived terms, FILL_N nodes a call, for at
most FILL_S at each SCHEMA_S visit, until core_search_fill answers NULL (a new brain has none, so the first call says so); then it stops.
Until then find reads the same candidates without the index.
The search table's fill (core_search_doc_fill) runs on the leader's ticks, FILL_N nodes a call, each call followed by the drain's rest
(DRAIN_REST times its length, DRAIN_REST_S at most): once it answers NULL, a call only moves the table's index waiting list into the
index, so writers seldom pay for that. Whether each fill of older records has ended is read at each schema visit in one call
(core_fills) and shown by /readyz.

The search queue: while a drain is live, a grant, an `in` or a body edit does not write its search_idx entries in the writing
transaction; it queues the pair (key, node) in search_pending, and find reads the queue beside the index (findable at commit). The
leader drains it here, on every tick, after the tick's wakes: one core_search_drain(DRAIN_N, DRAIN_MS) call, the oldest pairs first,
stopping after the pair that passes DRAIN_MS. It answers the nodes it indexed, which are woken like changed nodes (find already saw them;
the wake only has a list read again), and the queue's depth and oldest age, kept in search_queue for /readyz (no query of its own). A
backlog drains at about DRAIN_MS of indexing work per tick. The same call goes on with the fills (what a new table or index lacks of
older records), a batch at a time, and a batch may cost more than DRAIN_MS. So after a call with the fills, the next call with them waits
DRAIN_REST times its length (records/pace.py, from the environment): a fill has at most 1 / (1 + DRAIN_REST) of one core of the database,
whatever its batch costs. Meanwhile the queue alone is drained (a negative DRAIN_MS: no fills), DRAIN_REST_S apart at most when nothing is
queued, so pairs that come during a rest are findable all the same and indexed within it; while pairs wait, the drain goes on at every tick. A drain that fails is said in last_error and tried again after DRAIN_BACK_S;
the tick goes on (readiness and wakes do not wait on it). Each call also marks the drain live in the database; with no call for 30 s the
writers write the index themselves.

The look at the tools: once every LOOK_S this connection looks up the tools packages declare, as the operator and with the two functions
a caller's list of tools is made from, for at most LOOK_MS. How long it took, or the class of the error it failed with, is kept in
tool_lookup for /readyz. It is shown and never judged: a process whose look fails still answers everything else. A tick waits for it, so a
look-up that has become slow holds the wakes back by LOOK_MS once every LOOK_S, and readiness (READY_STALE_S is 3) not at all.

Off the pooler, on purpose: the leader lock is a SESSION lock, so it is only one process's while this connection is a session of its
own. Through PgBouncer in transaction mode the lock stays on one server connection that the pooler lends to every client: any process
whose query runs there reads "true", and several lead at once. So the listener opens its session on BRAIN_LISTEN_DSN when it is set (the
chart sets it to the direct core_app DSN when brain-api goes through the pooler, with BRAIN_LISTEN_SSLROOTCERT the database's CA, since
PGSSLROOTCERT then names the pooler's), else on BRAIN_DSN. That also keeps readiness off the pooler: a saturated pooler does not read as
a dead database.

Fail closed on a pooled session. The session pins itself at its start: its backend pid and a tag of this process
(set_config('brain.listener', tag, false), a session setting). Every lock try reads the pid and the tag in the same statement, and so
does every tick: on a session of its own both stay as pinned; through a transaction pooler the statement lands on a server session the
pooler lends to anyone (another pid, no tag or another process's tag). Seen once, the process holds that its session is pooled
(s.pooled, the reason, for the life of the process: the DSN does not change), drops any leadership, never tries the lock again, says
so loudly on stderr (once a minute) and in /readyz ("pooled"). No process leads on a pooled session: the cure is configuration
(pooler.listenDirect true, BRAIN_LISTEN_DSN direct), never a second leader.
"""

import json
import os
import psycopg
import sys
import threading
import time
import uuid

from core.api import ports
from core.api.records import keys, pace
from core.api.request import transaction

TICK_S = 0.25          # 4 times a second
LIM = 1000             # node ids asked per tick; more changed than that: every waiter is woken
LEADER_KEY = 0x62726e776b  # one leader per brain (core/api/runs/worker.py): the process whose listener holds this session lock
SCHEMA_S = 5.0  # the schema record (readiness) and which functions the database has are read again this often
FILL_N, FILL_S = 50, 1.0  # the search index fill: nodes per call, seconds per SCHEMA_S visit (READY_STALE_S is 3);
                               # small calls, each followed by a pause as long as it took, so writers stay as fast while it fills
DRAIN_N, DRAIN_MS = 200, 150  # the search queue: pairs read per tick, milliseconds of indexing per tick (TICK_S is 250)
DRAIN_BACK_S = 5.0             # after a drain that failed, the next try waits this long
DRAIN_REST, DRAIN_REST_S = pace.DRAIN_REST, pace.DRAIN_REST_S   # the fills' rest as a multiple of their call; the queue's longest rest
LOOK_S, LOOK_MS = 60.0, 1000   # the look at the tools: seconds between two, milliseconds one may take
SEQ_N, UPKEEP_S, UPKEEP_N = 5000, 60.0, 2000   # the change stream: rows numbered per tick; its upkeep every UPKEEP_S, filling UPKEEP_N facts
LOOK = "SELECT (SELECT count(*) FROM core_declared(NULL)), (SELECT count(*) FROM core_landed_tools())"   # tools/declared_tools.py asks both


class Waiter:
    """one waiting reader: its event, and what to call when it keeps no thread (on the listener's thread; it must not block)"""
    __slots__ = ("ev", "nodes", "told")
    def __init__(s, nodes): s.ev, s.nodes, s.told = threading.Event(), nodes, None

    def wake(s):
        s.ev.set()                         # the event first, then the call: tell() below sets the call first and then looks at the event
        if s.told is not None: s.told()

    def tell(s, fn):
        """from now on call fn at a wake; a wake that came before is told at once, so none falls between"""
        s.told = fn
        if s.ev.is_set(): fn()


class Listener:
    def __init__(s, dsn):
        s.dsn, s.lk = dsn, threading.Lock()
        s.by_node, s.every = {}, set()     # node id -> waiters on it; waiters on every node (nodes=None)
        s.up, s.conn, s.last_error, s._said = False, None, None, 0.0
        s.counts = {"ticks": 0, "changed": 0, "wakes": 0, "connects": 0, "failures": 0, "tool_moves": 0, "drained": 0, "drain_failures": 0}
        s.tools_ver, s.tool_subs, s.tools_fn = 0, [], False  # the tool counter, who to tell when it moves, core_tools_moved present
        s.leader = False                                     # this process holds the brain's worker lock (on this connection)
        s.pid, s.tag = None, uuid.uuid4().hex  # the session's backend pid as pinned at its start; this process's tag
        s.pooled, s._said_pooled = None, 0.0  # why this process's session is pooled (latched), and when it was last said
        s.fill_fn, s.filled = False, False  # core_search_fill present; the search index fill answered done
        s.drain_fn, s._drain_at, s._fill_at = False, 0.0, 0.0  # core_search_drain present; no drain, and no drain with the fills, before these
        s.by_pos = False                     # the stream is read by position (core_change_on), asked with the schema; the window's lo is then 'p<pos>'
        s.seq_fn, s._upkeep_at = False, 0.0   # core_change_seq present; no stream upkeep before this monotonic time
        s.doc_fn, s._doc_at = False, 0.0  # core_search_doc_fill present; no call of it before this monotonic time
        s.fills = None  # {fill: ended} as core_fills answered at the last schema visit (/readyz); None: the database has no such call
        s.search_queue = None  # the last drain's {queued, oldest_s, at} (/readyz); None: this process does not drain
        s.tool_lookup, s._look_at = None, 0.0  # the last look at the tools {ms, failed, at} (/readyz), None before the first; no look before this monotonic time
        s.conn_lk = threading.Lock()                         # the listener and alone() start and drop this one session under it
        s.worker_ok = False  # core_worker_ensure() ran on this process
        s.node_subs = []  # fn(nodes or None) per tick that named nodes (records/bytes.py)
        s.last_ok, s.schema, s._schema_at = 0.0, None, 0.0  # readiness (server/ready.py): the last tick that answered, the schema record

    # ---- the waiting side (request threads) -------------------------------------------------------------------------------
    def register(s, nodes):
        w = Waiter(tuple(nodes) if nodes else None)
        with s.lk:
            if w.nodes is None: s.every.add(w)
            else:
                for n in w.nodes: s.by_node.setdefault(n, set()).add(w)
        return w

    def unregister(s, w):
        with s.lk:
            if w.nodes is None: s.every.discard(w); return
            for n in w.nodes:
                ws = s.by_node.get(n)
                if ws is not None:
                    ws.discard(w)
                    if not ws: del s.by_node[n]

    def subscribe_nodes(s, fn):
        """fn(nodes) is called (on the listener thread; it must not block) with the changed node ids of each tick, None for 'any'"""
        with s.lk:
            if fn not in s.node_subs: s.node_subs.append(fn)

    def subscribe_tools(s, fn):
        """fn() is called (on the listener thread; it must not block) each time tools_ver moves"""
        with s.lk:
            if fn not in s.tool_subs: s.tool_subs.append(fn)

    def _tools(s):
        with s.lk: s.tools_ver += 1; subs = list(s.tool_subs)
        s.counts["tool_moves"] += 1
        for fn in subs:
            try: fn()
            except Exception: pass

    # ---- the asking side (the listener thread) ----------------------------------------------------------------------------
    def _wake(s, nodes):
        """set the events of the waiters on these nodes (None: every waiter); events only, never blocks"""
        with s.lk:
            if nodes is None: ws = set(s.every).union(*s.by_node.values()) if s.by_node else set(s.every)
            else:
                ws = set(s.every)
                for n in nodes: ws |= s.by_node.get(n, set())
        for w in ws: w.wake()
        s.counts["wakes"] += len(ws)
        for fn in list(s.node_subs):
            try: fn(nodes)
            except Exception: pass

    def _open(s):
        """this process's one session (the listener's and alone()'s), started when there is none; a new one has no lock yet"""
        with s.conn_lk:
            if s.conn is None or s.conn.closed:
                # TCP keepalives: a connection lost under us fails the next tick's query instead of hanging it
                tls = {"sslrootcert": ROOTCERT} if ROOTCERT else {}  # the direct connection verifies the database, not the pooler
                s.conn = ports.wired().database.connect(s.dsn, application_name="brain-api listener", keepalives=1, keepalives_idle=10,
                                                          keepalives_interval=5, keepalives_count=3, **tls)
                s.leader = False; s.pid = None
            return s.conn

    def _drop(s, c):
        """close c if it is still this process's session: the lock lived on it and goes with it"""
        with s.conn_lk:
            if c is None or c is not s.conn: return
            s.leader = False; s.conn = None; s.pid = None
            try: c.close()
            except Exception: pass

    def _pin(s, c):
        """pin a new session: its backend pid, and this process's tag as a session setting (read back by every lock try)"""
        if s.pid is None: s.pid = c.execute("SELECT pg_backend_pid(), set_config('brain.listener', %s, false)", (s.tag,)).fetchone()[0]

    def _is_pooled(s, why):
        """this process's session is not its own (a transaction pooler): no leader, ever, in this process; said loudly"""
        if s.pooled is None: s.pooled = why
        s.leader = False
        s.counts["pooled"] = s.counts.get("pooled", 0) + 1
        if time.monotonic() - s._said_pooled > 60:
            s._said_pooled = time.monotonic()
            print(json.dumps({"t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "listener": "pooled", "leader": "refused",
                              "why": s.pooled, "seen": s.counts["pooled"],
                              "fix": "set BRAIN_LISTEN_DSN to a direct database DSN (chart: pooler.listenDirect true)"}), file=sys.stderr, flush=True)

    def _try_lock(s, c):
        """pg_try_advisory_lock(LEADER_KEY) and, in the same statement, whose session answered: True only when the lock is
        this process's on a session of its own"""
        if s.pooled: return False
        s._pin(c)
        got, pid, tag = c.execute("SELECT pg_try_advisory_lock(%s), pg_backend_pid(), current_setting('brain.listener', true)", (LEADER_KEY,)).fetchone()
        return s._own(pid, tag, "the lock try") and bool(got)

    def _own(s, pid, tag, what):
        """True when a statement ran on this process's own session: the pinned backend AND this process's tag. The tag is needed:
        through a pooler another process can land on the same backend, pin its own tag there and take the
        (re-entrant) lock too; the pid alone matches for both, so every tick, lock try and alone() reads the tag as well (it also
        covers a backend pid used again). Anything else: pooled, for the life of the process."""
        if pid == s.pid and tag == s.tag: return True
        s._is_pooled("%s ran on backend %s with tag %s; this session was pinned on backend %s with this process's tag: a pooled session"
                     % (what, pid, "none" if tag is None else ("this process's" if tag == s.tag else "another process's"), s.pid))
        return False

    def _session(s, c):
        s._pin(c)
        lo = c.execute("SELECT hi::text FROM core_stream_changes(NULL, 1)").fetchone()[0]   # the window starts now
        s._read_schema(c); s.last_ok = time.monotonic()
        s.up = True; s.counts["connects"] += 1
        s._wake(None)                            # ticks may have been missed while down: every waiter reads once
        s._tools()                               # and every tool list is checked once
        nxt = time.monotonic()
        while True:
            nxt += TICK_S; time.sleep(max(0.0, nxt - time.monotonic()))
            if s.by_pos != (lo is not None and lo.startswith("p")):   # the way the stream is read moved: start from now, and everybody reads once
                lo = c.execute("SELECT 'p' || core_change_mark()" if s.by_pos else "SELECT hi::text FROM core_stream_changes(NULL, 1)").fetchone()[0]
                s._wake(None); s._tools()
            hi, nodes, whole, pid, tag = c.execute("SELECT 'p' || hi, nodes::text[], whole, pg_backend_pid(), current_setting('brain.listener', true) "
                                                   "FROM core_change_nodes(substr(%s, 2)::bigint, %s)" if s.by_pos else
                                                   "SELECT hi::text, nodes::text[], whole, pg_backend_pid(), current_setting('brain.listener', true) "
                                                   "FROM core_stream_changes(%s::numeric, %s)", (lo, LIM)).fetchone()
            if not s.pooled: s._own(pid, tag, "a tick")
            s.counts["ticks"] += 1; was, lo = lo, hi; s.last_ok = time.monotonic()
            if s.last_ok - s._schema_at > SCHEMA_S: s._read_schema(c)
            if whole: s.counts["changed"] += LIM; s._wake(None)
            elif nodes: s.counts["changed"] += len(nodes); s._wake(nodes)
            if (whole or nodes) and (not s.tools_fn or c.execute("SELECT core_tools_moved_at(substr(%s, 2)::bigint, substr(%s, 2)::bigint)" if s.by_pos
                                                                 else "SELECT core_tools_moved(%s::numeric, %s::numeric)", (was, hi)).fetchone()[0]):
                s._tools()
            if s.leader and s.drain_fn and time.monotonic() >= s._drain_at: s._drain(c)
            if s.leader and s.doc_fn and time.monotonic() >= s._doc_at: s._doc_fill(c)
            if s.leader and s.seq_fn: s._sequence(c)
            if time.monotonic() >= s._look_at: s._look(c)
            if time.monotonic() - nxt > 5 * TICK_S: nxt = time.monotonic()   # fell behind (a slow query): don't race to catch up

    def alone(s):
        """True when this process leads the brain's worker. Up, the listener's lock decides (leader). Down, alone()
        starts the listener's own session (_open, with its keepalives) and tries the same lock (LEADER_KEY) in it; the listener goes
        on in that session when it is back, the lock kept, so the process never has more than one. While the lock is kept and the
        listener down, each call runs one query in it: a session the server ended (the lock and the listening gone with it) fails
        it, the session is dropped, and the answer is no until a new session gets the lock again."""
        if s.up: return s.leader
        c = None
        try:
            c = s._open()
            if s.leader:                                              # the session answers, on its own backend with its tag: the lock is still this process's
                s._own(*c.execute("SELECT pg_backend_pid(), current_setting('brain.listener', true)").fetchone(), "alone()")
            else:
                got = s._try_lock(c)
                with s.conn_lk:
                    if c is s.conn: s.leader = s.leader or got
        except Exception:
            s._drop(c)
        return s.leader

    def _drain(s, c):
        """one bounded drain of the search queue on this session (autocommit: one transaction), then a rest when nothing is left
        queued. A database error is said and tried again after DRAIN_BACK_S; a lost connection fails the next tick's query."""
        t = time.monotonic(); fills = t >= s._fill_at
        try: nodes, queued, oldest = c.execute("SELECT nodes::text[], queued, oldest_s::float8 FROM core_search_drain(%s, %s)",
                                               (DRAIN_N, DRAIN_MS if fills else -DRAIN_MS)).fetchone()
        except psycopg.Error as e:
            if c.closed or c.broken: raise
            s.counts["drain_failures"] += 1; s._drain_at = time.monotonic() + DRAIN_BACK_S
            s.last_error = "core_search_drain: %s" % type(e).__name__
            return
        end = time.monotonic(); rest = DRAIN_REST * (end - t)
        if fills: s._fill_at = end + rest
        if not queued: s._drain_at = min(end + (min(rest, DRAIN_REST_S) if fills else DRAIN_REST_S), s._fill_at)
        s.search_queue = {"queued": queued, "oldest_s": oldest, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        if nodes: s.counts["drained"] += len(nodes); s._wake(nodes)

    def _doc_fill(s, c):
        """one call of the search table's fill, then the drain's rest; a database error is said and tried again after DRAIN_BACK_S"""
        t = time.monotonic()
        try: c.execute("SELECT core_search_doc_fill(%s)", (FILL_N,)).fetchone()
        except psycopg.Error as e:
            if c.closed or c.broken: raise
            s._doc_at = time.monotonic() + DRAIN_BACK_S; s.last_error = "core_search_doc_fill: %s" % type(e).__name__
            return
        end = time.monotonic(); s._doc_at = end + min(DRAIN_REST * (end - t), DRAIN_REST_S)

    def _sequence(s, c):
        """numbers the committed rows of the change stream (reading/stream.sql), and about once a minute keeps its pieces. A database
        error is counted and tried on the next tick; a lost connection fails the next tick's query."""
        try:
            c.execute("SELECT core_change_seq(%s)", (SEQ_N,))
            if time.monotonic() >= s._upkeep_at:
                s._upkeep_at = time.monotonic() + UPKEEP_S
                c.execute("SELECT * FROM core_change_upkeep(%s)", (UPKEEP_N,))
        except psycopg.Error as e:
            if c.closed or c.broken: raise
            s.counts["seq_failures"] = s.counts.get("seq_failures", 0) + 1; s.last_error = "core_change_seq: %s" % type(e).__name__

    def _look(s, c):
        """looks up the tools packages declare, in a transaction of its own, and keeps how long it took or how it failed"""
        t = time.monotonic(); s._look_at = t + LOOK_S; failed = None
        try:
            with c.transaction():
                c.execute("SELECT set_config('statement_timeout', %s, true)", ("%dms" % LOOK_MS,))
                transaction.act_as(c, keys.OPERATOR)
                c.execute(LOOK).fetchone()
        except psycopg.Error as e:
            if c.closed or c.broken: raise
            failed = type(e).__name__
        s.tool_lookup = {"ms": round((time.monotonic() - t) * 1000, 1), "failed": failed, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}

    def _read_schema(s, c):
        """the deploy's schema record (seq, compat_min), read on this connection: readiness never waits on the request pool"""
        s._schema_at = time.monotonic()
        if not s.leader: s.leader = s._try_lock(c)
        s.tools_fn, s.fill_fn, s.drain_fn, s.seq_fn, s.doc_fn, fills_fn = c.execute("SELECT to_regprocedure('core_tools_moved(numeric,numeric)') IS NOT NULL, "
                                                       "to_regprocedure('core_search_fill(integer)') IS NOT NULL, "
                                                       "to_regprocedure('core_search_drain(integer,integer)') IS NOT NULL, "
                                                       "to_regprocedure('core_change_seq(integer)') IS NOT NULL, "
                                                       "to_regprocedure('core_search_doc_fill(integer)') IS NOT NULL, "
                                                       "to_regprocedure('core_fills()') IS NOT NULL").fetchone()
        s.by_pos = c.execute("SELECT to_regprocedure('core_change_on()') IS NOT NULL").fetchone()[0] and c.execute("SELECT core_change_on()").fetchone()[0]
        if c.execute("SELECT to_regclass('brain_deploy.schema_version') IS NOT NULL").fetchone()[0]:
            s.schema = c.execute("SELECT seq, compat_min FROM brain_deploy.schema_version ORDER BY seq DESC LIMIT 1").fetchone()
        else: s.schema = None
        t = time.monotonic()
        while s.leader and s.fill_fn and not s.filled and time.monotonic() - t < FILL_S:  # the leader fills search_idx
            b = time.monotonic()
            r = c.execute("SELECT core_search_fill(%s)", (FILL_N,)).fetchone()[0]
            if r is None: s.filled = True       # 0: nothing changed in that batch, or a writer or another fill held a lock: go on until FILL_S
            else: time.sleep(min(time.monotonic() - b, 0.25))   # yield: at most half of the visit is spent filling
        s.fills = c.execute("SELECT core_fills()").fetchone()[0] if fills_fn else None
        if s.leader and not s.worker_ok:  # the leader writes the worker's identity
            if c.execute("SELECT to_regprocedure('core_worker_ensure()') IS NOT NULL").fetchone()[0]:
                try: c.execute("SELECT core_worker_ensure()"); s.worker_ok = True
                except psycopg.Error as e: s.last_error = "core_worker_ensure: %s" % type(e).__name__   # tried again at the next schema read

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
            s.up = False; s._drop(c)             # the lock lived on the connection that is gone (unless alone() started a newer one)
            if time.monotonic() - t0 > 30: back = 0.1   # a session that lived starts the backoff over
            time.sleep(back); back = min(back * 2, 2.0)

    def start(s):
        threading.Thread(target=s.run, daemon=True, name="change-listener").start()
        return s


ROOTCERT = os.environ.get("BRAIN_LISTEN_SSLROOTCERT", "")  # the CA for BRAIN_LISTEN_DSN ('' = libpq's own, PGSSLROOTCERT)


def dsn():
    """the listener's database: BRAIN_LISTEN_DSN (a direct connection, so the session lock LEADER_KEY is this process's alone),
    else BRAIN_DSN (the request pool's)"""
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
