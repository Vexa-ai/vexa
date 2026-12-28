"""One transaction as one caller, and the row readers that stand on it."""

import contextlib
import json
import psycopg
import time
import uuid

from core.api.request import context
from core.api.request import errors
from core.api.request import postgres
from core.api.request import statement_times
from core.api.request import time_bound

ALL = "00000000-0000-0000-0000-000000000001"   # everyone: the group each person is in, and the reader a public fact is read as
SEE = "SELECT core_may_see(%s)"


def U(x, what="id"):
    try: return str(uuid.UUID(str(x)))
    except Exception as exc: raise errors.Fail(400, "%s is not a uuid%s" % (what, errors.cut_hint(x))) from exc


def as_id(made, v):
    """a batch op's id field: a name an earlier op of this batch gave with as, with or without its leading $, -> the id it made;
    anything else as it is"""
    if isinstance(v, str):
        if v in made: return made[v]
        other = v[1:] if v.startswith("$") else "$" + v
        if other in made: return made[other]
    return v


def R(made, v, what="id"):
    """U of a batch op's id field after as_id; a name that is no uuid and no earlier op's as says so"""
    v = as_id(made, v)
    try: return U(v, what)
    except errors.Fail:
        if isinstance(v, str) and v and not errors.HEXISH.fullmatch(v):
            raise errors.Fail(400, "%s is not a uuid, and no op earlier in this batch has as=%s" % (what, v[:100])) from None
        raise


def tx(caller):
    """The way in: one transaction as `caller`, inside the request's bound (postgres.Slot). Its first statement tells the database, once and
    in one piece, who acts and how they came in (context.acting), and the database decides by it. Nothing else in the API says it
    (shared/checks/gates/codegate)"""
    class T:
        def __enter__(s):
            # What is known of the caller is put together before a connection is held: it may open a transaction of its own
            # (context.connector_files), and two connections held by one request could wait on each other when the pool is full.
            acting = context.acting(caller)
            context.AGENT.klass = (acting.get("caller"), acting["class"])
            s.cm = postgres.Slot(); s.c = s.cm.__enter__()
            try:
                s.t = s.c.transaction(); s.t.__enter__()
                # jit is off: the access functions put the expected cost of nearly every statement past jit_above_cost once the tables
                # are large, and compiling then takes longer than the statement. It goes with the caller, so it costs no round trip.
                s.c.execute("SELECT core_act(%s::jsonb), set_config('lock_timeout', %s, true), set_config('jit', 'off', true)",
                            (json.dumps(acting), time_bound.wait_ms()))
                # The database's own timing, only for a signed-in caller whose request asks for it. The server's process id goes with it
                # for the look at what a statement waits on: through a pooler the client's is another.
                s.timed = getattr(context.AGENT, "timed", None) is not None and getattr(context.AGENT, "signed", False) is True
                if s.timed: s.c._wait_pid = s.c.execute("SELECT set_config('core.timing', 'on', true), pg_backend_pid()").fetchone()[1]
            except BaseException as e:      # `with` calls no __exit__ when __enter__ fails: the transaction and the slot are given back here
                try:
                    if getattr(s, "t", None) is not None: s.t.__exit__(type(e), e, e.__traceback__)
                finally:
                    s.cm.__exit__(type(e), e, e.__traceback__)
                raise
            return s.c
        def __exit__(s, *a):
            if getattr(s, "timed", False): s.c._wait_pid = None
            if a[0] is None and getattr(s, "timed", False):   # read before the commit: the setting ends with the transaction
                try: statement_times.db_timed(s.c.execute("SELECT current_setting('core.timing_acc', true)").fetchone()[0])
                except psycopg.Error: pass                    # the commit below then answers for the transaction
            t = time.monotonic()
            try: return s.t.__exit__(*a)
            finally:
                statement_times.stmt_time("commit" if a[0] is None else "rollback", t)
                s.cm.__exit__(None, None, None)
    return T()


@contextlib.contextmanager
def shared():
    """a transaction in which nobody acts yet, for the uses that several callers write together: each is named by act_as in a
    savepoint of its own. The way in for one caller is tx. A lock waited on is refused before the bound, and jit is off, as in tx"""
    with postgres.Slot() as c, c.transaction():
        c.execute("SELECT set_config('lock_timeout', %s, true), set_config('jit', 'off', true)", (time_bound.wait_ms(),))
        yield c


def work_at(c, place):
    """Which of the caller's places the transaction works in, for a collection that every place keeps for itself (packages/places.sql); None: the only one."""
    c.execute("SELECT set_config('core.at', %s, true)", (place or "",))


def act_as(c, who):
    """from here the statements of this transaction are asked as `who`: the operator for what only it may write or read beside a
    caller's own write, and back. Safe for anyone: every reader of what tx set (core_class, core_context, core.elevated) compares it
    with the caller now, so `who` gets its own rights and nothing of the class; the bound of a task (core.bounded) only narrows"""
    c.execute("SELECT set_config('core.caller', %s, true)", (str(who),))


def through_confirm(c):
    """marks this transaction as a person's own press on the confirm page; signin/confirm.py alone asks for it"""
    c.execute("SELECT set_config('core.via', 'confirm', true)")


def may_see(caller, node):
    with tx(caller) as c: return c.execute(SEE, (node,)).fetchone()[0]


def sight(caller, n):
    """-> (when the caller's grant on n ended or None, whether it may see n), in one transaction"""
    with tx(caller) as c: return c.execute("SELECT core_grant_ended(%s), core_may_see(%s)", (n, n)).fetchone()


def refused(caller, n, asked=None):
    """a write the caller may not make on n: 403 naming the end when its change grant, its member link to a group with change, or
    (when it sees nothing) its own grant on n ended (core_grant_ended); else 404 when it may not see n, 403 when it may.
    asked: what sight(caller, n) already answered"""
    t, sees = asked or sight(caller, n)
    if t: return errors.Fail(403, "may not change this node: the caller's grant on it ended at %s" % t.isoformat(), id=n, reason="grant_ended", ended=t.isoformat())
    if not sees: return errors.Fail(404, "not found", id=n, reason="not_found")
    return errors.Fail(403, "may not change this node", id=n, reason="not_allowed")


def _row(caller, nid):
    """(body object, rev, by) of a node the caller may see, else None"""
    with tx(caller) as c:
        r = c.execute("SELECT body, rev, by FROM node WHERE id = %s AND core_may_see(id)", (nid,)).fetchone()
    if not r: return None
    try: b = json.loads(r[0])
    except (ValueError, TypeError): b = None
    return (b if isinstance(b, dict) else {}, r[1], str(r[2]))
