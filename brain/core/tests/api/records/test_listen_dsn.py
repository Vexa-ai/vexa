"""offline (no database): pool-leader B. The change listener, and with it the worker's session lock LEADER_KEY, opens its session on
BRAIN_LISTEN_DSN when it is set (a direct session: a session lock through PgBouncer in transaction mode stays on a server session the
pooler lends to everyone, so several pods led at once), with BRAIN_LISTEN_SSLROOTCERT as its CA; else on BRAIN_DSN as before. Every
caller of listen.ensure passes listen.dsn(). Run it with the venv's python, no arguments."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

import psycopg

from core.api import ports
from core.api.records import listener
from core.api.server import outside
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import importlib, os, re, sys, time
HERE = os.path.join(BRAIN, "core", "api"); 
bad = []
def check(ok, what): print(("PASS " if ok else "FAIL ") + what); ok or bad.append(what)

def fresh(**env):
    for k in ("BRAIN_DSN", "BRAIN_LISTEN_DSN", "BRAIN_LISTEN_SSLROOTCERT"): os.environ.pop(k, None)
    os.environ.update(env)
    return importlib.reload(listener)

L = fresh(BRAIN_DSN="host=pooler")
check(L.dsn() == "host=pooler" and L.ROOTCERT == "", "without BRAIN_LISTEN_DSN the listener uses BRAIN_DSN and libpq's own CA")
L = fresh(BRAIN_DSN="host=pooler", BRAIN_LISTEN_DSN="host=db", BRAIN_LISTEN_SSLROOTCERT="/keys/dbca/ca.crt")
check(L.dsn() == "host=db", "with BRAIN_LISTEN_DSN the listener goes direct")
got = {}
class Session:
    closed = False
def fake(dsn, **kw): got.update(kw, dsn=dsn); return Session()
real_connect, psycopg.connect = psycopg.connect, fake   # under the real database port, so its own options are seen too
was = ports.instead(database=outside.Database())
L.Listener(L.dsn())._open()
psycopg.connect = real_connect; ports.use(was)
check(got.get("dsn") == "host=db" and got.get("sslrootcert") == "/keys/dbca/ca.crt" and got.get("autocommit") is True,
      "the direct session verifies the database with BRAIN_LISTEN_SSLROOTCERT (PGSSLROOTCERT names the pooler's CA)")
calls = {}
for f in sorted([os.path.join(d, f) for d, _, fs in os.walk(os.path.join(BRAIN, "core", "api")) for f in fs if f.endswith(".py")]):
    for a in re.findall(r"listener\.ensure\(([^()]*(?:\([^()]*\))?)\)", open(f).read()): calls.setdefault(f, []).append(a)
check(len(calls) >= 4 and all(a.endswith("listener.dsn()") for v in calls.values() for a in v), "every listen.ensure(...) passes listen.dsn(): %s" % calls)

# a pooled session never leads. A fake session answers pg_backend_pid() and the tag the way a direct
# session does (always its own backend, the tag it was given), or the way PgBouncer in transaction mode does (another server session
# from one statement to the next: another pid, no tag, or another process's tag).
class Sess:
    closed = False
    def __init__(s, pids, tags=None): s.pids, s.tags, s.n, s.tag, s.lock = list(pids), tags, 0, None, False
    def execute(s, sql, args=None):
        pid = s.pids[min(s.n, len(s.pids) - 1)]; s.n += 1
        if "set_config('brain.listener'" in sql: s.tag = args[0]; row = (pid, args[0])
        elif "pg_try_advisory_lock" in sql:
            tag = s.tags.pop(0) if s.tags else s.tag
            got = True if tag != s.tag else (not s.lock); s.lock = True; row = (got, pid, tag)
        elif "pg_backend_pid(), current_setting" in sql: row = (pid, s.tag)
        elif "pg_backend_pid()" in sql: row = (pid,)
        else: row = (None,)
        return type("R", (), {"fetchone": lambda _s: row})()
import io, contextlib
L = fresh(BRAIN_DSN="host=pooler")
x = L.Listener("host=db"); d = Sess([41])
check(x._try_lock(d) is True and x.pooled is None, "a direct session (one backend, its own tag) takes the lock")
for name, sess in (("another backend", Sess([41, 42])), ("no tag (a pooler's server session never pinned)", Sess([41, 41], [None])),
                   ("another process's tag", Sess([41, 41], ["0" * 32]))):
    y = L.Listener("host=pooler"); err = io.StringIO()
    with contextlib.redirect_stderr(err): got = y._try_lock(sess); again = y._try_lock(Sess([7]))
    check(got is False and again is False and y.leader is False and y.pooled and '"listener": "pooled"' in err.getvalue() and "BRAIN_LISTEN_DSN" in err.getvalue(),
          "a lock try answered from %s: not the leader, said loudly with the fix, and never tried again in this process (%s)" % (name, y.pooled))
z = L.Listener("host=pooler"); z.leader = True; z.pid = 41; z.up = False
with contextlib.redirect_stderr(io.StringIO()): z.conn = Sess([42]); r = z.alone()
check(r is False and z.pooled, "alone() with the lock kept: the session answering from another backend drops the leadership")

# Two processes on ONE pooled backend. A pins its tag and takes the lock; B lands on the same
# backend (same pid), pins its own tag over A's and takes the re-entrant lock too: (True, 604, 'A') then (True, 604, 'B'). The pid
# alone matches for both; A's next tick or alone() reads B's tag there and A stops leading. One backend shared by two clients:
class Backend:
    def __init__(s): s.pid, s.tag, s.ticks = 604, None, 0
class Client:
    closed = False
    def __init__(s, be): s.be = be
    def transaction(s): return contextlib.nullcontext()
    def execute(s, sql, args=None):
        be = s.be
        if "set_config('brain.listener'" in sql: be.tag = args[0]; row = (be.pid, args[0])
        elif "pg_try_advisory_lock" in sql: row = (True, be.pid, be.tag)               # re-entrant: the backend holds it already
        elif "core_stream_changes(NULL" in sql: row = ("0",)
        elif "core_stream_changes(" in sql:
            be.ticks += 1
            if be.ticks > 1: raise RuntimeError("end of the test's session")
            row = ("1", [], False, be.pid, be.tag)
        elif "to_regprocedure('core_tools_moved" in sql: row = (False,) * sql.count("to_regprocedure(")   # each function asked after
        elif "to_regclass" in sql: row = (False,)
        elif "pg_backend_pid(), current_setting" in sql: row = (be.pid, be.tag)
        else: row = (None,)
        return type("R", (), {"fetchone": lambda _s: row})()
L.TICK_S = 0.0
for path in ("tick", "alone"):
    be = Backend(); A = L.Listener("host=pooler"); B = L.Listener("host=pooler"); ca, cb = Client(be), Client(be)
    with contextlib.redirect_stderr(io.StringIO()) as err:
        A._pin(ca); a1 = A._try_lock(ca); A.leader = a1
        B._pin(cb); b1 = B._try_lock(cb); B.leader = b1
        if path == "tick":
            try: A._session(ca)
            except RuntimeError: pass
        else: A.up = False; A.conn = ca; A.alone()
    check(a1 and b1 and not A.leader and A.pooled and "another process's" in A.pooled,
          "two processes on one pooled backend (B's tag over A's, the lock re-entrant): A's %s reads B's tag and A stops leading (%s)" % (path, A.pooled))

# the look at the tools: its time or the class of its error is kept for /readyz, never judged there, and it does not stop the listener
import psycopg.errors
from core.api.records import keys
from core.api.request import transaction
from core.api.server import ready
class Tools:
    closed = broken = False
    def __init__(s, error=None): s.error, s.asked, s.ended = error, [], []
    def transaction(s):
        @contextlib.contextmanager
        def t():
            try: yield
            finally: s.ended.append(len(s.asked))
        return t()
    def execute(s, sql, args=None):
        s.asked.append((sql, args))
        if s.error and "core_declared" in sql: raise s.error
        return type("R", (), {"fetchone": lambda _s: (3, 2)})()
L = fresh(BRAIN_DSN="host=db")
x = L.Listener("host=db"); x.up = True
check(x.tool_lookup is None, "before the first look there is nothing to show")
d = Tools(); x._look(d); seen = x.tool_lookup
check(seen["failed"] is None and seen["ms"] >= 0 and seen["at"].endswith("Z"), "a look that answers: its time, no failure (%s)" % seen)
check([a for _, a in d.asked] == [("%dms" % L.LOOK_MS,), (str(keys.OPERATOR),), None] and "statement_timeout" in d.asked[0][0]
      and "core_declared" in d.asked[2][0] and "core_landed_tools" in d.asked[2][0] and d.ended == [3],
      "it is bounded, asked as the operator, asks both functions a list of tools is made from, all in one transaction: %s" % d.asked)
check(x._look_at > time.monotonic() + L.LOOK_S / 2 and L.LOOK_MS / 1000 < ready.READY_STALE_S / 2, "the next look waits, and one look is far shorter than what readiness allows")
real, L.L = L.L, x; os.environ.pop("BRAIN_SCHEMA_SEQ", None)
for error, name in ((None, None), (psycopg.errors.QueryCanceled("canceling statement due to statement timeout"), "QueryCanceled"), (psycopg.errors.UndefinedFunction("no such function"), "UndefinedFunction")):
    x._look(Tools(error)); x.last_ok = time.monotonic(); st, body = ready.readyz()
    check(st == 200 and body["ok"] is True and body["tool_lookup"]["failed"] == name, "/readyz answers 200 and shows the look (%s)" % body["tool_lookup"])
L.L = real
gone = Tools(psycopg.OperationalError("the connection is lost")); gone.closed = True
try: x._look(gone); lost = False
except psycopg.OperationalError: lost = True
check(lost, "a lost connection is the listener's to deal with, as in a tick")
print("listen_dsn: %s" % ("FAIL" if bad else "PASS")); sys.exit(1 if bad else 0)
