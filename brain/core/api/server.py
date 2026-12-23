"""brain-api · the working version (hotloop, 20 Nov 2026). The fourteen calls of docs/api.md over the promoted core (core/sql).

What it is and is not:
  * HTTP JSON, Python 3.12 stdlib server + psycopg 3 + cryptography (Ed25519). Dev stand only, 127.0.0.1.
  * Every request runs as role core_app with the caller set for its transaction (set_config('core.caller', ..., true)).
    The API adds no access rule of its own: reads go through core_may_see / core_may_change / core_list (core/tests/shapes.py),
    writes are plain SQL the database's rules and walls check. There is no owner connection here.
  * The caller comes from identity's signed statement, checked locally with identity's public key (core/api/testsigner.py is the
    STAND-IN signer). Missing, expired or forged -> 401. The one exception is GET /v1/bytes/<node> with no token: it runs as the
    caller "all", so it answers exactly what is shared with "all" (still the core's check).
  * A node the caller may not see answers 404, exactly like a missing one.
  * Calls with no promoted mechanism answer 501 with the spike that covers them.
"""
import base64, gzip, hashlib, hmac, json, os, re, sys, threading, time, uuid, traceback
from collections import namedtuple
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, parse_qsl, unquote
import psycopg
from psycopg_pool import ConnectionPool, PoolTimeout

sys.path.insert(0, os.path.dirname(__file__))
import testsigner
import mcp
import worker, automations
import doors, reads, flow, seedkeys, gatebatch, obs, signin, mcpauth, brain_tools, connections, listen, confirm, limits, inbox, own_keys
import toolsession, writerules, apply, toolfield
own_keys.S = inbox.S = limits.S = mcp.S = doors.S = reads.S = flow.S = obs.S = signin.S = mcpauth.S = brain_tools.S = connections.S = confirm.S = apply.S = sys.modules[__name__]  # type: ignore[assignment]  # each S is a None placeholder in its file
toolsession.server = sys.modules[__name__]

SESSION_WORKERS: dict = {}
VERSION = "v1"
ALL = "00000000-0000-0000-0000-000000000001"
KINDS = {"member": 1, "see": 2, "change": 3, "same-as": 4, "in": 5, "owned_by": 6, "keeps": 7}
KIND_NAMES = {v: k for k, v in KINDS.items()}
KIND_WORDS = "unknown link kind %r (member, see, change, same-as, in, owned_by, keeps, 1..7 by number, or a number >= 100)"
NOT_BUILT: dict = {}   # call -> (plan item that covers it, why): every call of docs/api.md is built (20 Nov 2026)
LIST = "SELECT n.id, left(n.body, 200) FROM node n WHERE n.id IN (SELECT core_list(%(c)s, %(lim)s)) ORDER BY n.id DESC"
SEE = "SELECT core_may_see(%s)"

pool = None
PUB = None
SIGNER = SIGNER_PQ = None   # dev stand only: the mock sign-in mints tokens with the stand-in signer's keys (v2 with BRAIN_SIGNER_KEY_PQ, when BRAIN_PQ_MODE is not off)
DEV = os.environ.get("DEV_MOCK_SIGNIN") == "1"


class Fail(Exception):
    def __init__(s, status, msg, **extra): s.status, s.msg, s.extra = status, msg, extra


def U(x, what="id"):
    try: return str(uuid.UUID(str(x)))
    except Exception as exc: raise Fail(400, "%s is not a uuid%s" % (what, cut_hint(x))) from exc


HEXISH = re.compile(r"[0-9A-Fa-f-]+")


def cut_hint(x):
    """the hint for an id that looks truncated (hex, fewer than 32 hex digits): ids are full uuids; else empty"""
    if isinstance(x, str) and HEXISH.fullmatch(x) and 0 < len(x.replace("-", "")) < 32:
        return ": ids are full uuids (32 hex digits); this looks truncated (%d chars)" % len(x)
    return ""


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
    except Fail:
        if isinstance(v, str) and v and not HEXISH.fullmatch(v):
            raise Fail(400, "%s is not a uuid, and no op earlier in this batch has as=%s" % (what, v[:100])) from None
        raise


def kind_of(k):
    if isinstance(k, bool) or (isinstance(k, int) and k > 32767) or (isinstance(k, str) and k.isdecimal() and int(k) > 32767):
        raise Fail(400, KIND_WORDS % (k,))
    if isinstance(k, int) and (1 <= k <= 7 or k >= 100): return k
    if isinstance(k, str) and k in KINDS: return KINDS[k]
    if isinstance(k, str) and k.isdecimal() and (1 <= int(k) <= 7 or int(k) >= 100): return int(k)   # the worker's each_linked sends "6"
    raise Fail(400, KIND_WORDS % (k,))


def kind_written(k):
    """kind_of for a link add or end: every kind, 7 too since C9"""
    k = kind_of(k)
    return k


def kind_named(k):
    """kind_of, or a name from the brain's link-kind names, resolved by brain_tools.link_kind (the one resolver brain_link uses)"""
    return brain_tools.link_kind(None, k)


def named_kinds(ops):
    """link and unlink ops whose kind is a name (not a core kind, not a number) get its number, before the transaction"""
    if not any(a.get("op") in ("link", "unlink") and isinstance(a.get("kind"), str) and a["kind"] not in KINDS and not a["kind"].isdecimal()
               for a in ops): return ops
    return [dict(a, kind=kind_named(a["kind"])) if a.get("op") in ("link", "unlink") and isinstance(a.get("kind"), str)
            and a["kind"] not in KINDS and not a["kind"].isdecimal() else a for a in ops]


def body_text(b):
    if b is None: raise Fail(400, "body is required")
    if isinstance(b, str):                       # the exact text of a JSON object (seeds keep their file's text): stored as given
        try: ok = isinstance(json.loads(b), dict)
        except ValueError: ok = False
        if ok: return b
    if not isinstance(b, dict): raise Fail(400, "a node body is a JSON object")
    return json.dumps(b, separators=(",", ":"))


# A transaction open longer than TX_MAX_S holds the stream back for every reader (core/api/README.md § stream). Postgres 16 has
# no transaction_timeout, so a watchdog cancels the running statement of any API transaction past the bound, every 0.1 s until
# it ends: the next statement fails, the transaction rolls back, the caller gets 503. Gaps between statements are bounded by
# core_app's idle_in_transaction_session_timeout, single statements by its statement_timeout (core/sql/20-tx-bounds.sql).
# C3b: inside a request the bound runs from the request's arrival (route() sets AGENT.t0) and covers the wait for the pool too
# (Slot); a request that waits on purpose (a stream's wait, a feed) gives each of its transactions the whole bound (long_lived()).
TX_MAX_S = float(os.environ.get("BRAIN_TX_MAX_S", "30"))
# The panel page may also open sockets to these exact origins (BRAIN_PANEL_CONNECT_SRC: space-separated wss:// origins, no path,
# no wildcard; anything else is dropped). Empty: connect-src stays 'self'. Its use (1 Dec 2026, Connect -> Bots): the sign-in viewer
# opens an outside service's live-view socket with a one-use ticket; the core names no service itself.
PANEL_CONNECT_SRC = " ".join(o for o in os.environ.get("BRAIN_PANEL_CONNECT_SRC", "").split()
                             if re.fullmatch(r"wss://[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+(:[0-9]{1,5})?", o))
_open = {}; _open_lk = threading.Lock()  # type: ignore[var-annotated]
def _watchdog():
    while True:
        time.sleep(0.1); now = time.monotonic()
        with _open_lk: late = [c for c, t0 in _open.items() if now - t0 > TX_MAX_S]
        for c in late:
            try: c.cancel_safe(timeout=1)
            except Exception: pass
threading.Thread(target=_watchdog, daemon=True, name="tx-watchdog").start()


def arrival():
    """when the current request arrived (route() sets it); now, on a thread outside a request or in a long-lived request"""
    return getattr(AGENT, "t0", None) or time.monotonic()


def left():
    """seconds left of the current request's bound (C3b): TX_MAX_S from its arrival"""
    return TX_MAX_S - (time.monotonic() - arrival())


def long_lived():
    """a request that waits on purpose (a stream's wait, a feed's open answer): from here each transaction has its own bound"""
    AGENT.t0 = None


LEAVING = [False]   # term-exit: set by SIGTERM's handler, which does nothing else (it takes no lock); worker.leave and a stream's wait look at it
REQS: set = set()   # term-exit: the requests being answered now (their handlers); worker.leave waits for them, within its LEAVE_S


def unheld(h):
    """an answer that stays open for minutes (a feed, an own stream): a stopping process does not wait for it; its reader joins again"""
    REQS.discard(h)


_busy = [0.0]   # when this process last answered busy (readyz shows it)


def busy():
    _busy[0] = time.monotonic()
    return Fail(503, "busy, retry", reason="busy")


# statement timing (speed): each statement's time on the request's thread, by a name that is not a value: the first core_*
# function the SQL text calls, else its leading verb and table ("insert_into_node"). The SQL text is the code's own (values go
# as parameters), and the name keeps only identifier characters. Kept per request in AGENT.stmts, answered in Server-Timing
# only to a signed-in caller whose request prefers it (Prefer: timing=statements, RFC 7240) and was not refused: a finer timing
# than app;dur goes to no one else, and every other answer stays as it was.
STMT_FN = re.compile(r"\b(core_[a-z0-9_]{1,60})\s*\(", re.I)
STMT_HEAD = re.compile(r"\s*(select|insert\s+into|update|delete\s+from|with|lock\s+table)\b\s*([a-z_][a-z0-9_]{0,59})?", re.I)
TIMING_PREF = "timing=statements"    # the Prefer value for the statements' times
TIMING_SHOWN = 8                     # the slowest statement names answered, by total time


def stmt_name(query):
    text = query if isinstance(query, str) else ""
    m = STMT_FN.search(text)
    if m: return m.group(1).lower()
    h = STMT_HEAD.match(text)
    if not h: return "sql"
    return re.sub(r"\s+", "_", ("%s %s" % (h.group(1), h.group(2) or "")).strip().lower())


def stmt_time(name, t):
    d = getattr(AGENT, "stmts", None)
    if d is None: return
    e = d.setdefault(name, [0, 0.0]); e[0] += 1; e[1] += (time.monotonic() - t) * 1000


# what a slow statement waits on (speed, 17 Dec 2026): in a request that prefers the core's timing (db_timed), a statement still
# running after WAIT_FIRST_S is looked at every WAIT_EVERY_S from one connection of its own: its wait_event_type and wait_event
# from pg_stat_activity (wait.<type>.<event>, or wait.cpu when it waits on nothing), and for a lock, each holder's backend type and
# its statement's leading letters, at most 16, else "other" (lockby.<backend type>.<word>). Names and counts only, not a statement's text or a value: added
# to the same AGENT.timed the Server-Timing header answers (calls = looks, ms = looks x WAIT_EVERY_S). Off, nothing runs.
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
                _waitc["c"] = psycopg.connect(os.environ["BRAIN_DSN"], autocommit=True, connect_timeout=2)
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
        timed, pid = getattr(AGENT, "timed", None), getattr(self.connection, "_wait_pid", None)
        probe = None
        if timed is not None and pid:                        # set by tx() only in a transaction that prefers the core's timing
            try: probe = WaitProbe(pid, timed)
            except Exception: probe = None
        try: return super().execute(query, params, **kw)
        finally:
            if probe: probe.stop()
            stmt_time(stmt_name(query), t)

    def executemany(self, query, params_seq, **kw):
        t = time.monotonic()
        try: return super().executemany(query, params_seq, **kw)
        finally: stmt_time(stmt_name(query), t)


def timing_wanted(headers):
    """True when one of the request's Prefer headers (RFC 7240: comma-separated preferences, each name[=value][;params]) is
    timing=statements"""
    prefs = (headers.get_all("Prefer") or []) if hasattr(headers, "get_all") else [headers.get("Prefer") or ""]
    return any(p.split(";")[0].strip().lower().replace(" ", "") == TIMING_PREF for line in prefs for p in line.split(","))


def stmt_timing():
    """the Server-Timing entries of this request's statements: the slowest TIMING_SHOWN names by total time, each with its count"""
    d = getattr(AGENT, "stmts", None) or {}
    top = sorted(d.items(), key=lambda kv: -kv[1][1])[:TIMING_SHOWN]
    out = ""
    for n, (c, ms) in top: out += ('%ssql;desc="%s x%d";dur=%.1f' % (", " if out else "", n, c, ms))
    return out


# database timing (speed, step 91): inside a transaction of such a request brain-api sets core.timing 'on'; the core then adds named
# times (each trigger on INSERT INTO link, core/sql/86-timing.sql, and any step a core function times with core_timing_add) to
# core.timing_acc, "name:ms:calls;" entries, read back before the commit. Names and times only: a name is [A-Za-z0-9_.-], at most 64.
DB_TIMED = re.compile(r"([A-Za-z0-9_.-]{1,64}):([0-9]{1,12}(?:\.[0-9]{1,6})?):([0-9]{1,9})")
DB_TIMED_SHOWN = 25                  # the slowest database-timed names answered, by total time


def db_timed(acc):
    """adds a transaction's core.timing_acc to the request's AGENT.timed (name -> [calls, ms])"""
    d = getattr(AGENT, "timed", None)
    if d is None or not isinstance(acc, str): return
    for x in acc.split(";")[:400]:
        m = DB_TIMED.fullmatch(x)
        if not m or m.group(1) in ("app", "sql"): continue
        e = d.setdefault(m.group(1), [0, 0.0]); e[0] += int(m.group(3)); e[1] += float(m.group(2))


def db_timing():
    """the Server-Timing entries the core timed by name: "<name>;dur=<ms>;desc="<calls>"", the slowest DB_TIMED_SHOWN by total time"""
    d = getattr(AGENT, "timed", None) or {}
    top = sorted(d.items(), key=lambda kv: -kv[1][1])[:DB_TIMED_SHOWN]
    out = ""
    for n, (c, ms) in top: out += ('%s%s;dur=%.2f;desc="%d"' % (", " if out else "", n, ms, c))
    return out


class Slot:
    """a pool slot inside the request's bound (C3b): the wait for it counts (PoolTimeout: 503 busy), and _open cancels its
    statements once the bound from the request's arrival has passed"""
    def __enter__(s):
        s.t = time.monotonic()
        w = left()
        if w <= 0: raise Fail(503, "the transaction ran past the bound (%gs): retry smaller" % TX_MAX_S, reason="bound")
        s.cm = pool.connection(timeout=w)
        try: s.c = s.cm.__enter__()
        except PoolTimeout as exc: db_time(s.t); raise busy() from exc
        stmt_time("slot_wait", s.t)
        with _open_lk: _open[s.c] = arrival()
        return s.c
    def __exit__(s, *a):
        with _open_lk: _open.pop(s.c, None)
        try: s.cm.__exit__(None, None, None)
        finally: db_time(s.t)


def db_time(t):
    """a request's time in the database (the wait for a pooled slot and the time it was held) and its transaction
    count, for obs's one line per call (route() starts them; a thread outside a request keeps none)"""
    d = getattr(AGENT, "db", None)
    if d is not None: d[0] += (time.monotonic() - t) * 1000; d[1] += 1


def wait_ms():
    """lock_timeout for a transaction that starts now: the time left less 1 s, so a statement that waits on another write's lock from
    the start is refused as 55P03 (lock_wait) before _open cancels it at the bound (bound)"""
    return "%dms" % max(1, int((left() - 1.0) * 1000))


ERASED = "SELECT 1 FROM fact WHERE node = %s::uuid AND source = 'erase' AND body->>'op' = 'erase' LIMIT 1"   # the erase receipt: a reserved source (25-authority.sql:164), the test core_erase_self itself uses (13-erase.sql:28)


def erased(person):
    """True when the person was erased: their node holds the erase receipt (core/sql/13-erase.sql). Only core_erase_self writes it
    (a reserved source), so a person who sets their own body to {"kind":"Erased"} is not erased and keeps their account. Read as the
    person itself: rows are seen through the walls, and the tombstone keeps only its own lasting change link."""
    return person_state(person)[0]


# the erase receipt and the caller's end in ONE transaction, kept for the rest of the request. A
# request read both of the same person in two transactions (not_erased, then not_ended; a sign-in cookie or a bearer credential
# reads the erase receipt of its person, and of the owner it acts for, first): three or four transactions before the read itself. Kept only
# while H.caller decides who calls (AGENT.seen is a dict there and None everywhere else): what a door does after it (an erase, an
# end) is read fresh, and an erase or an end still stops the very next request, on every replica.
PERSON_STATE = "SELECT EXISTS (" + ERASED + "), core_caller_ended()"


def person_state(person):
    """(erased, ended) of a person, read as itself in one transaction; inside a request each person is read once"""
    seen = getattr(AGENT, "seen", None); k = str(person)
    if seen is not None and k in seen: return seen[k]
    with tx(person) as c: r = c.execute(PERSON_STATE, (person,)).fetchone()
    r = (bool(r[0]), bool(r[1]))
    if seen is not None: seen[k] = r
    return r


def not_erased(me):
    """a signed token's caller, or 401 when it is an erase tombstone, minted before or after the erase. The sign-in cookie
    (signin.session) and the connector token (mcpauth.person_ok) refuse an erased person themselves. Only the request's own caller
    is checked: the API's reads as another (holds, sealed_identity) stay as they were."""
    try: gone = erased(me)
    except psycopg.Error as exc: raise Fail(503, "busy, retry") from exc
    if gone: raise Fail(401, "this account was erased")
    return me


def not_ended(me):
    """the request's caller, or 403 caller_ended when it has an end (C16 O4; access coverage G7). Only the request's own caller is
    checked: the API's reads as another identity run tx(by) for an ended one and stay as they are"""
    try: gone = person_state(me)[1]
    except psycopg.Error as exc: raise Fail(503, "busy, retry") from exc
    if gone: raise Fail(403, "this identity has ended: it has no rights until its end is undone", reason="caller_ended")
    return me


def thread_state():
    """what a thread that works for the current request carries (toolsession.run_reads): the caller's claims and credential, a
    task's bound, the request's arrival, its tool session and roles, its request id and dry run, the worker's cause and run_as"""
    return (getattr(AGENT, "v", None), getattr(AGENT, "bound", None), getattr(AGENT, "limited", None), getattr(AGENT, "cred", None),
            getattr(AGENT, "t0", None), getattr(AGENT, "session", None), getattr(AGENT, "roles", ()), getattr(AGENT, "rid", None),
            getattr(AGENT, "dry", False), getattr(worker.LOCAL, "cause", None), getattr(worker.LOCAL, "run_as", None), getattr(AGENT, "elevated", None))


def take_thread_state(state, db=None):
    """this thread works for the request whose thread_state() is `state` (None: for no request); db: its own database time"""
    (AGENT.v, AGENT.bound, AGENT.limited, AGENT.cred, AGENT.t0, AGENT.session, AGENT.roles, AGENT.rid, AGENT.dry,
     worker.LOCAL.cause, worker.LOCAL.run_as, AGENT.elevated) = state or (None, None, None, None, None, None, (), None, False, None, None, None)
    AGENT.db = db


def elevated_for(caller):
    """step 72 (core/sql/63-operator-group.sql: the operator is a role, not a person): this request's caller is
    stepped up and the transaction is its own: H.caller set AGENT.elevated to the caller of a sign-in session with a live step-up
    stamp (signin.elevated), and nothing else sets it. Never for a connector token, a bearer, a test or paired session, an automation's
    step (tx never marks under core.cause), or a transaction brain-api opens as anyone else (the root needs no mark; another person
    is never marked through this request's caller). The mark names the caller, so core_is_operator counts it for that id alone."""
    e = getattr(AGENT, "elevated", None)
    return bool(e) and caller is not None and str(caller) == e


def fenced(caller):
    """an open session writing as itself (AGENT.limited, signin.session_caller): its write budget (budget) and its fence (open_guard)
    hold, unless that session is stepped up (elevated_for, step 72.3: signin.elevated lets an open session step up only when the
    operator invited it and it holds the operator's role). Everything else that reads AGENT.limited (the body cap, the broker, the
    queues) is unchanged by a step-up"""
    me = str(caller)
    return getattr(AGENT, "limited", None) == me and not elevated_for(me)


def session_class(caller):
    """write-rule-seat (core/sql/76-write-rules.sql): the one class of the session writing as caller, for core.class; tx() alone sets
    it. Read only from what brain-api itself established (the worker's thread, the verified credential), never from a body, a header,
    a tool or a package. An open person's MCP connector is "connector" only while it passes
    connector_files (the step-up test: invited or named by the operator, holding the operator's role); one that fails it is "open"
    (lifts-rows: step-up is the class's, never a rule column). The class decides nothing yet (a shadow)"""
    if getattr(worker.LOCAL, "cause", None): return "automation"
    if getattr(AGENT, "bound", None): return "task"
    if elevated_for(caller): return "elevated"
    if fenced(caller):
        cred = getattr(AGENT, "cred", None)
        token = isinstance(cred, tuple) and len(cred) == 2 and cred[0] == "c" and isinstance(cred[1], dict) and cred[1].get("m") == "c"
        return "connector" if token and connector_files(caller) else "open"   # connector_files: any fault is False, so "open"
    return "plain"


def class_now(me):
    """the class tx() set for this transaction's caller (AGENT.klass), so open_guard never reads it again inside the transaction;
    another caller than the one tx() set it for: read again"""
    k = getattr(AGENT, "klass", None)
    return k[1] if k and k[0] == str(me) else session_class(me)


def connector_files(caller):
    """an open person's MCP connector token (AGENT.cred "c", m "c", the connector's own agent claim, writing as itself) whose person
    passes the very test a cookie session must pass to step up (signin.open_may_step_up, step 72.3: invited or named by the operator,
    and holding the operator's role; read again on every request, any fault False). For such a caller open_guard lifts one fence
    only, filing (in, kind 5) into a collection others hold; budget, grants and member links (kinds 1, 2, 3), the key-space check,
    the body cap, the broker and the queues stay as for any open person. Never an elevation: elevated_for stays false (step 72), so
    core_is_operator does not count it. Each filing it lets through is recorded (connector_record)"""
    me, cred = str(caller), getattr(AGENT, "cred", None)
    if getattr(AGENT, "v", None) != mcpauth.AGENT or getattr(AGENT, "limited", None) != me or elevated_for(me): return False
    if not (isinstance(cred, tuple) and len(cred) == 2 and cred[0] == "c" and isinstance(cred[1], dict)): return False
    d = cred[1]
    if d.get("m") != "c" or d.get("p") != me: return False
    return signin.open_may_step_up(me, d.get("e"), d.get("u"))


def connector_record(c, me, filed):
    """every filing connector_files let through leaves a fact (source "connector") on the person's Budget node, written as the
    operator in this same transaction, as budget's meter is: what was filed into what, and that it came by a connector token
    (the core's own link record says who and when, not by what). The caller is set back"""
    if not filed: return
    bid = seedkeys.key_id(seedkeys.OPERATOR, "node-budget:" + me)
    c.execute("SELECT set_config('core.caller', %s, true)", (seedkeys.OPERATOR,))
    for s, d in filed:
        c.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, 'connector')", (bid, json.dumps({"filed": s, "into": d, "by": me, "via": "connector"})))
    c.execute("SELECT set_config('core.caller', %s, true)", (me,))


def tx(caller):
    """a transaction with the caller set the way core/tests/lib.py sets it, inside the request's bound (Slot, C3b); core.elevated
    naming the caller when elevated_for(caller) (step 72), and core.class, the session's class for that caller (session_class): the
    only place brain-api sets either (shared/checks/gates/codegate pins that); and core.broker, the deploy's broker (BROKER_IDENTITY_ENV, ''
    when none), which the write rules' "connections" holder falls back to when the setting broker_identity is unset, as core_setting
    does (core/sql/89-rule-broker.sql: one source for both)"""
    class T:
        def __enter__(s):
            # lifts-rows: the class is known before a pool slot is held. session_class may read (connector_files: role_holder opens a
            # transaction of its own), and two slots held at once by one request could wait on each other when the pool is full
            cls = session_class(caller) if caller else ""
            AGENT.klass = (str(caller), cls) if caller else None
            s.cm = Slot(); s.c = s.cm.__enter__()
            s.t = s.c.transaction(); s.t.__enter__()
            # jit off: the walls' functions put the expected cost of nearly every statement past jit_above_cost once
            # the tables are large, and compiling then costs more than the statement itself (whoami measured ~870 of ~950 ms). In the
            # same statement as the caller, so it costs no round trip.
            # core.session (step 56): the tool session the request carries, so a write in a session with a lease carries it as
            # its cause (core/sql/66-job-lease.sql); '' outside one. The trigger reads the lease only for a session of core.caller.
            s.c.execute("SELECT set_config('core.caller', %s, true), set_config('lock_timeout', %s, true), set_config('jit', 'off', true), "
                        "set_config('core.session', %s, true), set_config('core.class', %s, true), set_config('core.broker', %s, true)",
                        (caller, wait_ms(), getattr(AGENT, "session", None) or "", "%s:%s" % (cls, caller) if caller else "",
                         BROKER_IDENTITY_ENV or ""))
            cause = getattr(worker.LOCAL, "cause", None)   # only the worker's thread sets it, for a step it runs (core/sql/30-cause.sql)
            if cause: s.c.execute("SELECT set_config('core.cause', %s, true)", (cause,))
            elif elevated_for(caller): s.c.execute("SELECT set_config('core.elevated', %s, true)", (str(caller),))   # step 72: the one place
            b = getattr(AGENT, "bound", None)   # task bounds (step 23): a task token's bound, set local before any statement
            if b: s.c.execute("SELECT set_config('core.bounded', %s, true)", (b,))
            # step 91: the core's own timing, only for a signed-in caller whose request prefers it (db_timed); off, nothing is sent
            s.timed = getattr(AGENT, "timed", None) is not None and getattr(AGENT, "signed", False) is True
            if s.timed:                                      # and the server backend's pid, for WaitProbe (through a pooler the
                s.c._wait_pid = s.c.execute("SELECT set_config('core.timing', 'on', true), pg_backend_pid()").fetchone()[1]   # client's is not it)
            return s.c
        def __exit__(s, *a):
            if getattr(s, "timed", False): s.c._wait_pid = None
            if a[0] is None and getattr(s, "timed", False):   # read before the commit: the setting goes with the transaction
                try: db_timed(s.c.execute("SELECT current_setting('core.timing_acc', true)").fetchone()[0])
                except psycopg.Error: pass                    # the commit below then answers for the transaction
            t = time.monotonic()
            try: return s.t.__exit__(*a)
            finally:
                stmt_time("commit" if a[0] is None else "rollback", t)
                s.cm.__exit__(None, None, None)
    return T()


def may_see(caller, node):
    with tx(caller) as c: return c.execute(SEE, (node,)).fetchone()[0]


STALE = re.compile(r"stale edit: it expects revision (-?\d+), the current one is (-?\d+)")


def stale(expected, current=None):
    """409 stale_revision with the current rev as a field: the trigger's text (node_edit, the SQL's own words) is read
    for its two numbers, or the two numbers are given"""
    if current is None:
        m = STALE.search(expected or "")
        if not m: return Fail(409, "stale edit: read the node again and pass its rev", reason="stale_revision")
        expected, current = int(m.group(1)), int(m.group(2))
    return Fail(409, "stale edit: it expects revision %d, the current one is %d: read it again and pass rev=%d" % (expected, current, current),
                reason="stale_revision", current_rev=current)


def db_fail(e, caller, hide=()):
    """SQLSTATE -> HTTP. hide: node ids the write named; if the caller may not see one, the answer is 404, like a missing node."""
    st = getattr(e, "sqlstate", None) or ""
    # No database text reaches a caller (independent run, 21 Nov): a message passes through only when the core's own PL/pgSQL
    # raised it (rule refusals, "already done": written for callers); Postgres's own messages (constraint, table and column
    # names, data errors) are replaced by a fixed text for their status.
    diag = getattr(e, "diag", None)
    ours = getattr(diag, "source_function", None) == "exec_stmt_raise"
    first = (getattr(diag, "message_primary", None) or str(e).split("\n")[0])[:200] if ours else {
        "42501": "not allowed", "23503": "not found", "23514": "refused by a rule", "25001": "conflict",
        "23505": "already exists"}.get(st, "bad request" if st.startswith("22") else "server error")
    cname = getattr(getattr(e, "diag", None), "constraint_name", None) or ""
    if st == "23503" and cname.endswith("_by_fkey"): return Fail(403, "the caller is not a node (create your person node first)", reason="not_allowed")
    if st in ("42501", "23503"):
        for n in hide:
            try:
                if not may_see(caller, n): return refused(caller, n)     # 404, or 403 grant_ended for the caller's own ended grant (G7)
            except Exception: return Fail(404, "not found", id=n, reason="not_found")
        if st == "23503": return Fail(404, first, reason="not_found")
        for n in hide:                                         # access B1: a grant that ended is named, with its end
            f = refused(caller, n)
            if f.extra.get("reason") == "grant_ended": return f
        return Fail(403, first, reason="not_allowed")
    if st == "23514" and cname == "node_rev": return stale(first)
    if st == "23514": return Fail(409, first, reason="refused")
    if st == "25001": return Fail(409, first, reason="refused")
    if st == "VX001": return Fail(429, first, reason="limit")
    if st == "VX002": return Fail(409, first, reason="refused")
    if st == "VX005": return Fail(409, first, reason="key_ambiguous")
    if st == "23505": return Fail(409, "already exists", reason="exists")
    if st == "40P01": return Fail(503, "a conflicting write ran at the same time: retry", reason="deadlock")   # S9: retryable, never 500
    if st == "55P03": return Fail(503, "waited for another write's lock until the bound (%gs): retry" % TX_MAX_S, reason="lock_wait")
    if st in ("57014", "25P03"): return Fail(503, "the transaction ran past the bound (%gs): retry smaller" % TX_MAX_S, reason="bound")
    if st.startswith("22"): return Fail(400, first)
    return Fail(500, first)


# ---- the write operations, shared by single calls and batch -------------------------------------------------------------
AGENT = threading.local(); AGENT.v = None   # S2: the request's `agent` claim, read by the write ops
AGENT.bound = None; AGENT.limited = None; AGENT.cred = None; AGENT.elevated = None  # AGENT.elevated (step 72): elevated_for; AGENT.cred: the caller's own credential, ("s", session fields) or ("c", connector claims), read by signin.owner_cred; step 23 (open person: signin.session_caller, read by budget): a task token's `bound` (ISO time); tx() passes it to the core as core.bounded
TASK_AGENT, BOUND_MAX_S = "task", 3 * 3600  #; the core refuses past or over 3 h too (33-bounded.sql)
WHO_ATTEST_S = 24 * 3600                    # who-attest: a statement holds for 24 h at most
_BOUNDED_CORE = False                       # step 23 review F1: True once the database is seen to carry core_bounded_until()


def bounded_core():
    """-> whether the database reads core.bounded (step 23). A task token is refused until it does, so a task never runs with the
    mark set on a core that ignores it. Only a True answer is cached (a migration can land while this process runs)."""
    global _BOUNDED_CORE
    if not _BOUNDED_CORE:
        with Slot() as c:
            _BOUNDED_CORE = bool(c.execute("SELECT to_regprocedure('public.core_bounded_until()') IS NOT NULL").fetchone()[0])
    return _BOUNDED_CORE


def task_bound(token):
    """-> the `bound` claim of a verified task token as an ISO time the core accepts, or None when it is missing or out of range"""
    import datetime
    try: v = json.loads(testsigner.b64d(token.split(".")[0])).get("bound")
    except Exception: return None
    if not isinstance(v, str) or len(v) > 40: return None
    try: t = datetime.datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError: return None
    if t.tzinfo is None: return None
    left = (t - datetime.datetime.now(datetime.timezone.utc)).total_seconds()
    return t.isoformat() if 0 < left <= BOUND_MAX_S else None
# OPERATOR CONTENT, BEFORE THE BRAIN GOES PUBLIC: no vouch, no signature, no gate. Operator content
# (its seeds: templates, menus, settings, scripts) is served at its CURRENT revision when that revision was written by the operator or a
# holder of change on / member of the operator's group. `vouched` in node answers now means exactly that. POST /v1/vouch stays a
# door with no effect on serving. After going public, approval is one press by him (design target, not built).
HAS_VOUCH = False   # the database has step 16's vouch (asked until true)
OWN_IDS = False   # the database has step 12's functions (asked once per process until true)


class Existing(Exception):
    """a keyed create found the caller's node already there: the write (one call or a whole batch) applies nothing"""
    def __init__(s, ans, learn=None): s.ans = ans; s.learn = learn   # learn: (key, space) to keep once the batch is rolled back


OWN_ID = "a node's id is minted by the core, or derived from your own key, or is your own id"


def refused_body(c, nid, body, into=None):
    """the checker the worker runs answers at write too (C14): a Mapping always, an Automation once it is filed in the operator's
    worker:automations (into: the collection a link files it in now); None, or the checker's reason"""
    try: b = json.loads(body)
    except (TypeError, ValueError): return None
    if not isinstance(b, dict) or b.get("kind") not in ("Mapping", "Automation"): return None
    if b["kind"] == "Mapping": return automations.check_mapping(b) or automations.automations_ops.typecheck_body(b)
    op = c.execute("SELECT CASE WHEN to_regprocedure('core_operator()') IS NULL THEN NULL ELSE core_operator() END").fetchone()[0]
    filed = seedkeys.key_id(str(op), "worker:automations") if op else None
    if filed is None or not (into == filed or c.execute("SELECT 1 FROM link WHERE src = %s AND dst = %s AND kind = 5",
                                                        (nid, filed)).fetchone()): return None
    return automations.check_automation(b) or automations.automations_ops.typecheck_body(b)   # types: new writes only (seam A)


def op_node(c, a, refs):
    """step 12: only the caller's own id may be named; any other node gets a minted id, or the id derived from the caller and a key
    (core/sql/23-own-ids.sql). Any other explicit id is refused the same way whether or not it exists.
    Security (create-link-see, 17 Dec 2026): a field the node op does not read (OP_FIELDS) is refused (400) before anything is read
    or written, so nothing a caller sends is silently dropped: a create carrying {"in": <collection>} used to answer 201 with the
    record written and filed nowhere. Filing goes by a link op (kind in) in the same batch, judged by link_rights and answered 404
    when the caller may not see the collection, as any link."""
    extra = sorted(str(k) for k in a if k != "op" and k not in NODE_FIELDS)
    if extra: raise Fail(400, "a node op takes body, key, id, as and space only, not %s; file a record with a link op (kind in) "
                              "in the same batch" % ", ".join(extra[:5]), reason="unknown_field")
    b = body_text(a.get("body")); me = c.execute("SELECT core_caller()").fetchone()[0]
    if a.get("space") is not None and (a.get("key") is None or a.get("id") is not None): raise Fail(400, "space goes with a key, never alone or with an id")
    global OWN_IDS
    if not OWN_IDS: OWN_IDS = c.execute("SELECT to_regprocedure('core_node_new(text)') IS NOT NULL").fetchone()[0]   # once true, stays
    if not OWN_IDS:   # a database before step 12 (the
        nid = R(refs, a["id"]) if a.get("id") else c.execute("SELECT core_new_id()").fetchone()[0]   # upgrade proof runs this
        c.execute("INSERT INTO node (id, body) VALUES (%s, %s)", (nid, b))                                         # code on older schemas)
        if a.get("as"): refs[a["as"]] = str(nid)
        return {"id": str(nid), "rev": 1}, [str(nid)]
    if a.get("id") is not None:
        if U(a["id"]) != str(me): raise Fail(403, OWN_ID, reason="not_allowed")
        nid = c.execute("SELECT core_node_self(%s)", (b,)).fetchone()[0]; out = {"id": str(nid), "rev": 1}
    elif a.get("key") is not None:
        if not isinstance(a["key"], str): raise Fail(400, "key is text")
        if a.get("space") is not None:   # step 26: a node in a group's key space, made only by a member (core/sql/37-space-keys.sql)
            nid, created = c.execute("SELECT id, created FROM core_node_space_key(%s, %s, %s)", (R(refs, a["space"], "space"), a["key"], b)).fetchone()
        else:
            nid, created = c.execute("SELECT id, created FROM core_node_key(%s, %s)", (a["key"], b)).fetchone()
        if not created and a.get("space") is None and a["key"] in (getattr(AGENT, "repress", None) or ()) \
                and str(nid) == seedkeys.key_id(str(me), a["key"]):   # a declared tool's re-press (run_writes, existing: "unend");
            # AGENT.repress is its one thread-state side path: set by run_writes for one write only, empty everywhere else
            f = c.execute("SELECT core_unend(%s, 'person')", (nid,)).fetchone()[0]   # the caller's own node at its own key, not an
            rv = c.execute("SELECT rev FROM node WHERE id = %s", (nid,)).fetchone()     # alias: back if ended, body as it is
            out = {"id": str(nid), "rev": rv[0] if rv else None, "existing": True, "unend": f}
            refs.setdefault(REPRESSED, set()).add(str(nid))   # for op_link: this call's re-pressed nodes, whose live links it finds
        elif not created:   # a repeat: the same shape as a first create plus existing; the whole write is rolled back, nothing half-applied
            rv = c.execute("SELECT rev FROM node WHERE id = %s", (nid,)).fetchone()
            raise Existing({"id": str(nid), "rev": rv[0] if rv else None, "existing": True},
                           learn=(a["key"], R(refs, a["space"], "space") if a.get("space") is not None else None))
        else:
            out = {"id": str(nid), "rev": 1}
    else:
        nid = c.execute("SELECT core_node_new(%s)", (b,)).fetchone()[0]; out = {"id": str(nid), "rev": 1}
    why = refused_body(c, nid, b) if not out.get("existing") else None   # a re-press writes no body
    if why: raise Fail(409, "the worker's checker refuses this body: %s" % why, reason="refused")   # reason "refused", C3a D7
    if a.get("as"): refs[a["as"]] = str(nid)
    return out, [str(nid)]


def op_alias(c, a, refs):
    """key (in space, else the caller's own) now names node: core_key_alias decides who may (51-key-records.sql)"""
    if not isinstance(a.get("key"), str): raise Fail(400, "key is text")
    sp = R(refs, a["space"], "space") if a.get("space") is not None else None
    nid = R(refs, a["node"], "node")
    c.execute("SELECT core_key_alias(%s, %s, %s)", (sp, a["key"], nid))
    return {"alias": a["key"], "node": nid}, [nid]


def op_edit(c, a, refs):
    """an edit at the revision read: body (the whole new body), or set/unset (a merge: only those top-level fields change, every
    other field keeps its bytes and its place; merged() below). Either way the same UPDATE, so every rule the database holds on a
    node (06-rules node_edit: the right to change and the revision; 21-b2-rules b2_node: the type's fields) judges the new body,
    and the record (07-record node.edit) keeps the whole previous body."""
    nid = R(refs, a.get("id"))
    if not isinstance(a.get("rev"), int):
        raise Fail(400, "an edit of %s names the revision it read: rev (the rev get_node answered for it)" % str(a.get("id"))[:100])
    if "set" in a or "unset" in a or "patch" in a:
        if a.get("body") is not None: raise Fail(400, "an edit sends body (the whole new body) or patch/set/unset, not both")
        if toolfield.carries(a): a = toolfield.resolved(a, read_at(c, nid, a)[0], _refuse)   # a tool's computed values, at a["rev"]
        body = patched(c, nid, a)
    else: body = body_text(a.get("body"))
    why = refused_body(c, nid, body)
    if why: raise Fail(409, "the worker's checker refuses this body: %s" % why, reason="refused")   # reason "refused", C3a D7
    r = c.execute("UPDATE node SET body = %s, rev = %s WHERE id = %s", (body, a["rev"] + 1, nid)).rowcount
    if r == 0: raise Fail(0, "no row", id=nid)          # resolved by the caller: 403 if seen, else 404
    return {"id": nid, "rev": a["rev"] + 1}, [nid]


# The byte styles a stored body may be in (the same list an outside writing tool keeps, so that tool can move to
# this op): the stored text is re-serialised in each until one gives back its bytes exactly; none -> refused, never re-formatted.
MERGE_STYLES = (
    (dict(ensure_ascii=True, separators=(",", ":")), ""), (dict(ensure_ascii=True), ""),
    (dict(ensure_ascii=False, separators=(",", ":")), ""), (dict(ensure_ascii=False), ""),
    (dict(ensure_ascii=True, indent=1), "\n"), (dict(ensure_ascii=False, indent=1), "\n"),
    (dict(ensure_ascii=True, indent=1), ""), (dict(ensure_ascii=False, indent=1), ""),
    (dict(ensure_ascii=False, indent=2), "\n"),
)
MERGE_FIELDS_MAX = 200


def _no_constant(x): raise ValueError("NaN or Infinity")


def patched(c, nid, a):
    """the new body text of a patch edit: the stored body with only the named paths changed, written back in its own byte style.
    patch: entries applied in order, {path, set}, {path, unset: true}, {path, old, new} (old occurs exactly once in the text at path),
    {path, is} (writes nothing: refused unless the value at path equals is exactly, any JSON type, so a tool's expect guards the
    whole field and not a substring of it) or {path, lines: [a, b], text} (lines a..b of the text at path, counted as brain_document_edit counts them); path is a non-empty
    list of keys and indexes, a key first, never kind. set {field: value} and unset [field] are entries at a top-level path, with
    their refusals as before. Refused: a stale revision (409, before anything else is told), a stored body that is not a JSON object
    in a known style (409), a text entry that does not match (409), a path that is not in the body (409), a patch with no effect."""
    st, un = a.get("set"), a.get("unset")
    if st is not None and not isinstance(st, dict): raise Fail(400, "set is an object {field: value}")
    if un is not None and not (isinstance(un, list) and all(isinstance(k, str) for k in un)): raise Fail(400, "unset is a list of field names")
    st, un = st or {}, un or []
    names = list(st) + un
    if len(set(names)) != len(names): raise Fail(400, "a field is named twice in set and unset")
    if any(not k or "\x00" in k for k in names): raise Fail(400, "a field name is non-empty text with no NUL character")
    for v in st.values():
        try: json.dumps(v, allow_nan=False)
        except ValueError as exc: raise Fail(400, "set holds NaN or Infinity, which is not JSON") from exc
    es = list(a.get("patch") or []) if isinstance(a.get("patch", []), list) else None
    if es is None: raise Fail(400, "patch is a list of entries")
    es += [{"path": [k], "set": v} for k, v in st.items()] + [{"path": [k], "unset": True} for k in un]
    if not es: raise Fail(400, "an edit names at least one entry in patch, set or unset")
    if len(es) > MERGE_FIELDS_MAX: raise Fail(400, "an edit names at most %d entries" % MERGE_FIELDS_MAX)
    for e in es: entry_ok(e)
    tops = {e["path"][0] for e in es}
    if "kind" in tops: raise Fail(400, "kind cannot be patched: a node's kind stays what it is")
    raw = read_at(c, nid, a)[0]
    try: body = json.loads(raw, parse_constant=_no_constant)
    except ValueError as exc: raise Fail(409, "the stored body is not strict JSON: a merge cannot apply; send the whole body", reason="merge_refused") from exc
    if not isinstance(body, dict): raise Fail(409, "the stored body is not a JSON object: a merge cannot apply; send the whole body", reason="merge_refused")
    style = next((s for s in MERGE_STYLES if json.dumps(body, **s[0]) + s[1] == raw), None)
    if style is None: raise Fail(409, "the stored body's bytes match no known serialisation, so a merge cannot keep the other fields "
                                      "byte-identical; send the whole body", reason="merge_refused")
    for k in un:
        if k not in body: raise Fail(400, "unset names %r, a field the body does not have" % k)
    new = json.loads(raw)                                        # key order kept; a new field goes last
    for e in es: apply_entry(new, e)
    out = json.dumps(new, **style[0]) + style[1]
    if out == raw: raise Fail(400, "every named path already holds that value; nothing to change")
    back = json.loads(out)                                       # the allow-list, checked on the result itself
    if any(k not in tops and (k not in back or json.dumps(back[k], **style[0]) != json.dumps(body[k], **style[0])) for k in body) \
            or any(k not in body and k not in tops for k in back) or back.get("kind") != body.get("kind"):
        raise Fail(500, "patch: a field outside the named paths changed")
    return out


def read_at(c, nid, a):
    """(body text, rev) of the node an edit is on, at the revision the edit names: 404/403 when the caller may not change it, 409
    stale_revision when its revision is not a["rev"]. The UPDATE after it is refused by the database too if the revision moves
    (its node_edit check), so what an edit computes from this text (toolfield.resolved) is of the revision it writes over."""
    got = c.execute("SELECT body, rev, core_may_change(id) FROM node WHERE id = %s", (nid,)).fetchone()
    if not got or not got[2]: raise Fail(0, "no row", id=nid)   # not visible: 404; visible but not the caller's to change: 403
    if a["rev"] != got[1]:
        raise stale(a["rev"], got[1])
    return got[0], got[1]


def _refuse(status, msg, reason): raise Fail(status, msg, reason=reason)


def entry_ok(e):
    """the shape of one patch entry (400 before the body is read)"""
    p = e.get("path") if isinstance(e, dict) else None
    if not (isinstance(p, list) and p and isinstance(p[0], str)
            and all((isinstance(k, str) and k and "\x00" not in k) or (type(k) is int and k >= 0) for k in p)):
        raise Fail(400, "a patch entry names path: a non-empty list of keys and indexes, a key first")
    if set(e) - {"path"} not in ({"set"}, {"unset"}, {"old", "new"}, {"lines", "text"}, {"is"}):
        raise Fail(400, "a patch entry is {path, set}, {path, unset}, {path, old, new}, {path, lines, text} or {path, is}")
    for f in ("set", "is"):
        if f not in e: continue
        try: json.dumps(e[f], allow_nan=False)
        except ValueError as exc: raise Fail(400, "%s: NaN and Infinity are not JSON" % f) from exc
    if "unset" in e and e["unset"] is not True: raise Fail(400, "unset is true")
    if "old" in e and not (isinstance(e["old"], str) and e["old"] and isinstance(e["new"], str)): raise Fail(400, "old and new are text, old not empty")
    if "lines" in e and not (isinstance(e["lines"], list) and len(e["lines"]) == 2 and all(type(x) is int for x in e["lines"])
                             and isinstance(e["text"], str)): raise Fail(400, "lines [a, b] and text")


def apply_entry(body, e):
    """one patch entry on the parsed body, in place; 409 when the body lacks what the entry names"""
    p, box = e["path"], body
    for k in p[:-1]:
        if (isinstance(box, dict) and isinstance(k, str) and k in box) or (isinstance(box, list) and type(k) is int and k < len(box)): box = box[k]
        else: raise Fail(409, "path %s is not in the body" % json.dumps(p), reason="path_missing")
    k = p[-1]
    there = (isinstance(box, dict) and isinstance(k, str) and k in box) or (isinstance(box, list) and type(k) is int and k < len(box))
    if "set" in e and (there or (isinstance(box, dict) and isinstance(k, str))): box[k] = e["set"]; return
    if not there: raise Fail(409, "path %s is not in the body" % json.dumps(p), reason="path_missing")
    if "unset" in e: del box[k]; return
    if "is" in e:                                       # exact equality, JSON types kept apart (1, 1.0 and true differ), checks only
        if json.dumps(box[k], sort_keys=True) != json.dumps(e["is"], sort_keys=True):
            raise Fail(409, "the value at %s is not the one expected" % json.dumps(p), reason="value_mismatch")
        return
    t = box[k]
    if not isinstance(t, str): raise Fail(409, "the value at %s is not text" % json.dumps(p), reason="text_mismatch")
    if "old" in e:
        n = t.count(e["old"])
        if n != 1: raise Fail(409, "old occurs %d times at %s (exactly once is needed)" % (n, json.dumps(p)), reason="text_mismatch", count=n)
        box[k] = t.replace(e["old"], e["new"], 1); return
    L, (x, y), u = t.split("\n"), e["lines"], t + "\n"
    if not (1 <= x <= len(L) + 1 and x - 1 <= y <= len(L)): raise Fail(409, "lines out of range (1..%d) at %s" % (len(L), json.dumps(p)), reason="text_mismatch")
    head, tail = sum(len(s) + 1 for s in L[:x - 1]), sum(len(s) + 1 for s in L[:y])      # where line x starts; where line y + 1 starts
    box[k] = u[:head] + e["text"] + ("\n" + u[tail:-1] if y < len(L) else "")         # the other lines keep their bytes


REPRESSED = object()  # the key of the nodes a re-press in this write() resolved to an existing node (op_node); like BEGUN, this
                      # write()'s own and not a JSON name. op_link counts such a node's live link already there as found.
BEGUN = object()     # refs[BEGUN] is True once this batch called core_install_begin(); refs is one write()'s own dict and
                     # no JSON name equals this key, so the mark cannot come from a body, outlive its batch or reach another request


def op_begin(c, a, refs):
    """this op, a batch's first op only, by a member of the operator's group only. The mark is
    refs[BEGUN], this write()'s own: it never reaches another batch. From schema step 55 core_install_begin() (65-admission.sql)
    checks the member (42501) and also marks this transaction for the core's own admission; before step 55 the check is
    core_operator_member(core_caller()) (step 53, 63-operator-group.sql). Then a landing on "all" in the same batch
    is allowed (op_link); link_rights still checks the member."""
    if set(a) != {"op"}: raise Fail(400, "this op has no fields")
    if BEGUN in refs: raise Fail(400, "a batch's first op only, once")
    if getattr(worker.LOCAL, "cause", None): raise Fail(403, "not from an automation's step", reason="not_allowed")
    refs[BEGUN] = False                              # seen: a second one in this batch is refused above
    if c.execute("SELECT to_regprocedure('public.core_install_begin()') IS NOT NULL").fetchone()[0]:
        c.execute("SELECT core_install_begin()")     # schema step 55 on: refuses a non-member (42501) and keeps its own mark too
    elif c.execute("SELECT core_is_operator(core_caller())").fetchone()[0] is not True:   # before step 55: a member, stepped up (step 72)
        raise Fail(403, "a member of the operator's group only", reason="not_allowed")
    refs[BEGUN] = True
    return {"installing": True}, []


def op_link(c, a, refs):
    s, d = R(refs, a.get("src"), "src"), R(refs, a.get("dst"), "dst")
    k = kind_written(a.get("kind")); until = a.get("until")
    if k == 110 and s == ALL and refs.get(BEGUN) is not True:   # only in a batch op_begin began, whoever the caller is
        raise Fail(403, "a landing on «all» is made only in a batch whose first op is install", reason="not_allowed")
    if until is not None and not isinstance(until, str): raise Fail(400, "until is an ISO 8601 time as a string")
    if isinstance(until, str) and "\x00" in until: raise Fail(400, "a NUL character is not allowed")   # F6
    if k in (2, 3) and c.execute("UPDATE link SET until = %s WHERE src = %s AND dst = %s AND kind = %s AND until IS NOT NULL AND until <= now() "
                                 "RETURNING 1", (until, s, d, k)).fetchone():
        return {"src": s, "dst": d, "kind": KIND_NAMES.get(k, k)}, [d]      # an expired grant is renewed, not "already exists"
    if k == 1 and a.get("until") is None and not c.execute("SELECT core_may_change(%s)", (s,)).fetchone()[0]:
        # step 14: joining a person who consented (a consent fact on their own node) goes through the door; rule 7 decides
        try: c.execute("SELECT core_member_add(%s, %s)", (s, d))
        except psycopg.errors.UndefinedFunction as exc: raise Fail(403, "may not add this link", reason="not_allowed") from exc
    else:
        if k == 5:
            why = refused_body(c, s, (c.execute("SELECT body FROM node WHERE id = %s", (s,)).fetchone() or [None])[0], into=d)
            if why: raise Fail(409, "the worker's checker refuses this body: %s" % why, reason="refused")
        # a link already there is found, not 409 (sales failures 18 Dec: one existing link failed a whole batch, and a declared tool's
        # link to a record it had already linked). The INSERT still runs first, in a savepoint, so link_rights and the wall judge it
        # (refused stays refused); only its unique violation on exactly this (src, kind, dst), with that link live (no until or until
        # ahead, its dst not ended) and readable by the caller, counts as found: the answer carries existing: true and nothing is
        # written. No link is revived here: an in or member link has no end of its own (A6), so a removed one is gone and is
        # inserted as any link is; an expired grant was renewed above; a link to an ended dst stays 409, as before.
        try:
            with c.transaction(): c.execute("INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, %s, %s)", (s, d, k, a.get("until")))
        except psycopg.errors.UniqueViolation:
            if not c.execute("SELECT 1 FROM link WHERE src = %s AND dst = %s AND kind = %s AND (until IS NULL OR until > now()) "
                             "AND core_ended_at(dst) IS NULL", (s, d, k)).fetchone(): raise
            return {"src": s, "dst": d, "kind": KIND_NAMES.get(k, k), "existing": True}, [d] if k in (2, 3) else [s, d]
    return {"src": s, "dst": d, "kind": KIND_NAMES.get(k, k)}, [d] if k in (2, 3) else [s, d]


def op_unlink(c, a, refs):
    s, d = R(refs, a.get("src"), "src"), R(refs, a.get("dst"), "dst")
    k = kind_written(a.get("kind"))
    r = c.execute("DELETE FROM link WHERE src = %s AND dst = %s AND kind = %s", (s, d, k)).rowcount
    if r == 0: raise Fail(404, "no such link the caller may end", src=s, dst=d, reason="not_found")
    return {"ended": True}, [s, d]


def op_fact(c, a, refs):
    n = R(refs, a.get("node"), "node")
    if not isinstance(a.get("body"), dict): raise Fail(400, "a fact body is a JSON object")
    if not a.get("source") or not isinstance(a.get("source"), str): raise Fail(400, "a fact carries its source, a string")
    # Visibility and the right to act are asked BEFORE the insert: the gate (core/sql/09-gate.sql) is a BEFORE INSERT trigger and
    # runs ahead of the fact_add wall (RLS WITH CHECK), so a stranger's usage fact used to be refused by the gate (429) and the
    # refusal told them the account exists. The core's own functions answer; the API adds no rule (same check as the wall).
    # A worker record (source worker) is judged by core_worker_record alone (schema step 71): the worker's own identity, on a node it
    # may change or on an Automation filed in a live Setup; any other caller is refused there (42501 -> 404 or 403, as here).
    if a.get("source") != "worker":
        sc = c.execute("SELECT core_may_see(%s), core_may_change(%s)", (n, n)).fetchone()
        if not (sc[0] and sc[1]): raise Fail(0, "refused", id=n)     # resolved by the caller through refused(): 404, 403, or grant_ended
    if "\x00" in a["source"]: raise Fail(400, "a NUL character is not allowed")   # F6
    if a["source"] == "sign": raise Fail(403, "source \"sign\" is written by the sign door only", reason="not_allowed")   # S3
    if AGENT.v == TASK_AGENT and re.sub(r"[\s_-]", "", a["source"].lower()).startswith("consent"):
        raise Fail(403, "a task may not write a consent", reason="not_allowed")   # step 23, review F2: no lasting membership through the task's own node
    b = a["body"]
    if AGENT.v and (("meter" in b and ("limit" in b or not (isinstance(b.get("use"), int) and b["use"] > 0))) or b.get("kind") == "loop-cap"):
        raise Fail(403, "a token minted for an agent (%s) may not write limits, releases or caps" % AGENT.v, reason="not_allowed")   # S2
    if a["source"] == "worker":
        r = c.execute("SELECT core_worker_record(%s, %s)", (n, json.dumps(a["body"]))).fetchone()
    else:
        r = c.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, %s) RETURNING id", (n, json.dumps(a["body"]), a["source"])).fetchone()
    return {"node": n, "id": r[0]}, [n]


def op_end(c, a, refs):
    """C6: the core writes the node's end fact (core_end); who may see or change it does not move. reason: one word, default
    person. A node already ended: nothing written, end null."""
    nid = R(refs, a.get("id"), "id"); why = a.get("reason", "person")
    if not isinstance(why, str): raise Fail(400, "reason is one word")
    f = c.execute("SELECT core_end(%s, %s)", (nid, why)).fetchone()[0]       # 42501 -> 403/404 by db_fail, as for an edit
    return {"id": nid, "end": f}, [nid]


def op_unend(c, a, refs):
    """C10: the core writes the node's undo fact (core_unend) for the end it carries; who may see or change it does not move.
    reason: one word, default person. A node not ended: nothing written, unend null."""
    nid = R(refs, a.get("id"), "id"); why = a.get("reason", "person")
    if not isinstance(why, str): raise Fail(400, "reason is one word")
    f = c.execute("SELECT core_unend(%s, %s)", (nid, why)).fetchone()[0]     # 22023 -> 400, 42501 -> 403/404 by db_fail, as for op_end
    return {"id": nid, "unend": f}, [nid]


OPS = {"install": op_begin, "node": op_node, "edit": op_edit, "link": op_link, "unlink": op_unlink, "fact": op_fact, "alias": op_alias, "end": op_end, "unend": op_unend}
# the fields each write op reads (? = may be absent); sealed with the contract (shared/contracts/api.v1)
OP_FIELDS = {"node": ("body", "key?", "id?", "as?", "space?"), "edit": ("id", "rev", "body?", "set?", "unset?", "patch?"), "link": ("src", "dst", "kind", "until?"),
             "unlink": ("src", "dst", "kind"), "fact": ("node", "body", "source"), "alias": ("key", "node", "space?"),
             "end": ("id", "reason?"), "unend": ("id", "reason?"), "install": ()}   # op_begin
NODE_FIELDS = frozenset(f.rstrip("?") for f in OP_FIELDS["node"])   # op_node refuses any other field (create-link-see)


BODY_MAX = 8 << 20      # every /v1 and /mcp request body: today's largest legitimate write is 1,936,203 bytes (the loader's batch
                        # for the largest page bundle loaded, 25 Nov), so 8 MiB is ~4x headroom
NODE_BUDGET = "nodes"   # a person's node budget: the gate's meter on the operator's node keyed node-budget:<person> (signin.budget_nodes)
COUNT_ONLY = (1 << 63) - 1   # counted, never limited: the limit the meters declare in count mode (BRAIN_OPEN_BUDGET=count), bigint's ceiling,
                             # so 09-gate.sql's used + a <= lim always holds and every use is still counted on the meter


def budget_lim(c, bid, key, have, want):
    """re-declares the meter's limit as `want` (as the operator, the caller budget set) when the stored one (`have`, None: no meter
    yet) differs: count mode lifts any limit to COUNT_ONLY; limit mode puts back only a COUNT_ONLY one (a limit set by hand stays)"""
    if have == want or (have is not None and want != COUNT_ONLY and have != COUNT_ONLY): return
    c.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, 'signin')", (bid, json.dumps({"meter": key, "limit": want})))


def budget(c, caller, ops, out):
    """every node the caller makes in this write counts on its node budget (09-gate.sql refuses past the limit: 429, the whole write
    rolled back). An open session writing as itself also spends its write budget: every op (node, edit, link, unlink, fact)
    counts on its Budget node's meter writes:<UTC day> (limit writes_day, declared by the operator on the day's first write; exact
    across replicas) and against writes_minute in this process (signin.writes_ok); past either, 429. Usage and the day's limit are
    written as the operator, in this same transaction (the Budget node is the operator's; the person only sees it), then the caller
    is set back. An open session writing as itself (AGENT.limited) with no budget writes nothing (403, fail closed); anyone else
    with no budget is untouched. Count mode (BRAIN_OPEN_BUDGET=count, the default): every op is counted the same and nobody is refused for count: both meters declare COUNT_ONLY (a stored limit, such
    as the day's already declared one, is lifted on the next write). limit, the operator's flag, refuses as before (a lifted limit is
    put back on the next write)."""
    n = sum(1 for a, r in zip(ops, out, strict=False) if a.get("op") == "node" and isinstance(r, dict) and not r.get("existing"))
    me, op = str(caller), seedkeys.OPERATOR
    opn = fenced(me) and signin.CFG
    if not n and not opn: return
    cnt = bool((signin.CFG or {}).get("count_only"))   # count mode (the default): counted, nobody refused for count
    if opn and not signin.writes_ok(signin.CFG, me, len(ops), cnt): raise Fail(429, "too many writes this minute", reason="limit")
    bid = seedkeys.key_id(op, "node-budget:" + me)
    c.execute("SELECT set_config('core.caller', %s, true)", (op,))   # any refusal below ends the whole transaction (no restore)
    lim = "SELECT lim FROM meter WHERE node = %s AND key = %s"
    has = c.execute(lim, (bid, NODE_BUDGET)).fetchone()
    if not has and opn: raise Fail(403, "no node budget for this account; sign in again", reason="not_allowed")
    if has and signin.CFG: budget_lim(c, bid, NODE_BUDGET, has[0], COUNT_ONLY if cnt else signin.CFG["open_nodes"])
    if has and n: c.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, 'meter')", (bid, json.dumps({"meter": NODE_BUDGET, "use": n})))
    if opn:
        day = "writes:" + time.strftime("%Y-%m-%d", time.gmtime())
        r = c.execute(lim, (bid, day)).fetchone()
        budget_lim(c, bid, day, r[0] if r else None, COUNT_ONLY if cnt else signin.CFG["writes_day"])
        c.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, 'meter')", (bid, json.dumps({"meter": day, "use": len(ops)})))
    c.execute("SELECT set_config('core.caller', %s, true)", (me,))


FILED = object()   # refs: the filings open_guard let through for connector_files, read by connector_record
OPEN_OUT = "an open person shares, joins and files only within its own (itself and its own group)"


def open_guard(c, me, a, refs):
    """Security HIGH 27 Nov (open sign-in): an open session writing as itself puts nothing of its own in anyone else's sight.
    A see or change grant (added or renewed) and a member link take as their holder (src) only the person or its own group (the
    Group sign-in writes at the person's key, signin.own_nodes); filing (in) only into a collection whose live see or change
    holders, on it and on every collection it is in, are all the person or that group, each judged with change (so every grant on
    it is readable here; one it may not change refuses); a node in a key space only in that group's. Ending a link is untouched.
    The database has no half of this guard (no core/sql file has one); this one is the whole of it: 403, the whole write rolled
    back. The fence's exceptions are the lift rows (core_write_rule_lift, step 84; writerules.says), for the caller's class: an invited
    open person's connector holding the operator's role (class "connector", session_class) files (kind 5) where the rows let it, the
    filing kept in refs (FILED) for connector_record. Grants, member links and key spaces stay fenced; a team share stays fenced."""
    op = a.get("op")
    if op not in ("link", "node"): return
    own = {me, seedkeys.key_id(me, "account-group:" + me)}
    if op == "node":
        if a.get("space") is not None and R(refs, a["space"], "space") not in own: raise Fail(403, OPEN_OUT, reason="not_allowed")
        return
    k = kind_of(a.get("kind"))
    s, d = R(refs, a.get("src"), "src"), R(refs, a.get("dst"), "dst")
    if writerules.says(c, k, s, d):                                  # lifts-delete: the lift rows alone decide (no rule, no lift)
        if k == 5: refs.setdefault(FILED, []).append((s, d))
        return
    if k in (1, 2, 3) and s not in own: raise fence_out(c, me, k, s, d)
    if k == 5:
        ts = [d] + [str(x[0]) for x in c.execute("SELECT anc FROM closure WHERE node = %s AND kind = 5", (d,)).fetchall()]
        if not all(c.execute("SELECT core_may_change(%s)", (t,)).fetchone()[0] for t in ts): raise fence_out(c, me, k, s, d)
        hs = {str(x[0]) for x in c.execute("SELECT DISTINCT src FROM link WHERE dst = ANY (%s::uuid[]) AND kind IN (2, 3) "
                                             "AND (until IS NULL OR until > now())", (ts,)).fetchall()}
        if hs - own: raise fence_out(c, me, k, s, d)


def fence_out(c, me, k, s, d):
    """open_guard's refusal of a link, with the declared write rules' answer put beside it (writerules.beside: counted, never used)"""
    writerules.beside(c, class_now(me), k, s, d, psycopg.Error)
    return Fail(403, OPEN_OUT, reason="not_allowed")


RID = re.compile(r"[A-Za-z0-9._:-]{8,128}")


class Dry(Exception):                             # raised inside the transaction, so a dry run rolls back whole
    def __init__(s, out): s.out = out


def new_filings(ops, account_folders):
    """Match only a link from an earlier create alias to a resolved account collection.
    The actual ids and creation results are checked again before commit."""
    made, filings = {}, {}
    for i, op in enumerate(ops):
        if op.get("op") == "node" and isinstance(op.get("as"), str) and not any(
                k in op for k in ("space", "id")):
            made[op["as"].lstrip("$")] = i
        if (op.get("op") == "link" and op.get("dst") in account_folders
                and kind_of(op.get("kind")) == 5 and isinstance(op.get("src"), str)):
            j = made.get(op["src"].lstrip("$"))
            if j is not None:
                filings[i] = j
    return filings


def write(caller, ops, pre=None, post=None, rid=None, dry=False, sent=None, make=None, *, account_folders=()):
    """run write ops in one transaction: all or none (pre(c): a check run first in the same transaction, doors.sign; post(c, out): the
    sign door's record, written by the core from typed values, S3, or a check run last that answers None and adds no answer, as
    mcp's like_open). rid: the caller's request id (C3a): a write that committed under it is answered again from its receipt,
    each answer marked replayed, and never applied twice; the same id with something else sent is 409 request_reused. dry: every
    op runs and is judged as it would be, then all of it rolls back; the answers are marked dry_run.
    sent: the hash kept with the receipt, when the caller already probed the id with it; else the tool call's or the ops' (request()).
    make: make(c) gives the ops, in the write's own transaction, after a resend's receipt is looked for and before any other lock
    (apply.py: its diff is read where it is written); ops is then [] and all else is as for any batch."""
    if not isinstance(ops, list) or not all(isinstance(o, dict) for o in ops): raise Fail(400, "every op is a JSON object")
    rid, dry, sent = request(rid, dry, ops, sent)
    ops = named_kinds(ops)                           # link kinds by name, as brain_link takes them
    # Optional caller-local validation sees the actual effects within the transaction.
    validate_effects = getattr(AGENT, "validate_effects", None)
    obs.gate(ops)                                    # counters: one gate check per usage fact (obs.py)
    if not validate_effects and not make and not rid and not dry and not post and not getattr(AGENT, "bound", None) and not getattr(AGENT, "limited", None) and not getattr(AGENT, "elevated", None) and gatebatch.wants(ops, pre): return [gatebatch.submit(caller, ops[0])]   # step 23 review F2: a task's write never leaves its own transaction   # a single usage fact: batched per node (gatebatch.py)   # C3a: never with an id or a dry run
    names = []
    try:
        with tx(caller) as c:
            if rid:
                kept = replayed(c, rid, sent)
                if kept is not None: return kept
            if make: ops = named_kinds(make(c))      # apply.py: numbers only, so this reads nothing
            if validate_effects:
                filings = new_filings(ops, account_folders) if account_folders else {}
                other = [op for i, op in enumerate(ops) if i not in filings]
                if mcp.grant_ops(other) or any(op.get("op") == "install" for op in ops):
                    raise Fail(403, "this session cannot change access")
                # Take shared locks before the first write, in the same order as core_kind_locks.
                c.execute("SELECT pg_advisory_xact_lock_shared(7001)")
                if not filings:
                    c.execute("SELECT pg_advisory_xact_lock_shared(7005)")
            kind_locks(c, ops)                       # C3b: the brain-wide locks first, in one order, before any other lock
            if pre: pre(c)
            refs, out = {}, []
            mcp.before_write(c, caller, ops, refs)          # a seam: nothing now (mcp.py)
            opn = fenced(caller)                     # an open session writing as itself (signin.session_caller), not stepped up
            for i, a in enumerate(ops):
                f = OPS.get(a.get("op"))
                if not f: raise Fail(400, "unknown op %r" % a.get("op"))
                if f is op_begin and i: raise Fail(400, "a batch's first op only, once")   #
                if opn: open_guard(c, str(caller), a, refs)
                try:
                    r, nm = f(c, a, refs); names = nm; out.append(r)
                except Fail as fl:
                    if len(ops) > 1 and fl.status and "op" not in fl.extra:
                        fl.extra["op"] = i                   # which op of the batch refused, counted from 0
                        if fl.msg.startswith("an edit of "): fl.msg = "op %d: %s" % (i, fl.msg)   # an edit with no rev
                    raise
                except psycopg.Error:
                    keys = ("dst",) if a.get("op") == "link" and a.get("kind") in ("see", "change", 2, 3) else ("id", "src", "dst", "node")
                    made = {str(v) for v in refs.values()} | {str(x["id"]) for x in out if isinstance(x, dict) and x.get("id")}   # nodes this batch
                    # created or named, by `as` or by key: refused with the core's own text, not 404 (gone after the rollback, never unseen)
                    names = [n for n in (str(as_id(refs, a[k])) for k in keys if a.get(k)) if n not in made]   # a grant's holder need not be visible to the granter
                    raise
            mcp.after_write(c, caller, ops, refs, out)      # no grant operation in a shared tool (mcp.py), refused before commit
            budget(c, caller, ops, out)
            connector_record(c, str(caller), refs.get(FILED))
            if post:                                 # a post that answers None is a check only: it adds no answer
                r = post(c, out)
                if r is not None: out.append(r)
            if validate_effects:
                for i, j in filings.items():
                    if (out[j].get("existing") or out[i].get("existing") or out[j]["rev"] != 1
                            or str(out[i]["src"]) != str(out[j]["id"])
                            or str(out[i]["dst"]) != ops[i]["dst"] or out[i]["kind"] != "in"):
                        raise Fail(403, "filing requires a new record in this account")
                if not dry:
                    validate_effects(c, caller, ops, refs, out, frozenset(filings))
            if dry: raise Dry(out)
            if rid: c.execute("SELECT core_receipt(%s, %s, %s::jsonb)", (rid, sent, json.dumps(out)))   # a twin that committed first: 23505 on fact_once
        # committed: a node or link written here may move a tool list; this process's kept tools/list answers are dropped now, so a
        # caller reads its own write at once (other processes: at the change listener's next tick, as their streams do)
        if any(a.get("op") != "fact" for a in ops): mcp.tools_written()
        return out
    except Dry as d:
        return [dict(x, dry_run=True) if isinstance(x, dict) else x for x in d.out]
    except Existing as e:
        if e.learn and not dry: learn_key(caller, *e.learn)   # its own transaction: the batch's writes are gone; a dry run keeps nothing (C3a D6)
        return [dict(e.ans, dry_run=True) if dry else e.ans]
    except Fail as f:
        if f.status == 0: raise refused(caller, f.extra["id"]) from f
        raise
    except psycopg.Error as e:
        if rid and getattr(e, "sqlstate", None) == "23505" and getattr(getattr(e, "diag", None), "constraint_name", None) == "fact_once":
            with tx(caller) as c: kept = replayed(c, rid, sent)      # the twin's receipt; none: a hook sent twice, refused as today
            if kept is not None: return kept
        raise db_fail(e, caller, names) from e


def learn_key(caller, key, space):
    """a key presented again for a node made before keys were kept: core_key_learn keeps it once (nothing when already kept)"""
    try:
        with tx(caller) as c: c.execute("SELECT core_key_learn(%s, %s)", (key, space))
    except (psycopg.Error, Fail): pass                     # a key not kept now comes back when it is presented again


def key_find(caller, key):
    """the node key names for caller: own space, its groups, then the operator's; aliases first (core_key_find); None if none"""
    try:
        with tx(caller) as c: r = c.execute("SELECT core_key_find(%s, %s)", (key, seedkeys.OPERATOR)).fetchone()
    except psycopg.Error as e: raise db_fail(e, caller) from e    # VX005: the 409 key_ambiguous
    return str(r[0]) if r and r[0] else None


def next_rid():
    """the current tool call's id for its next write, <id>:<n> (call_tool sets AGENT.rid, AGENT.nwrite and AGENT.rsum); else None"""
    r = getattr(AGENT, "rid", None)
    if not r: return None
    AGENT.nwrite += 1
    return "%s:%d" % (r, AGENT.nwrite)


def request(rid, dry, what, sent=None):
    """(rid, dry, sent) of one write (C3a): rid as sent, else the tool call's next <id>:<n>; dry also from the tool call; sent, the hash
    kept with the receipt: as given, else the tool call's, else what was sent (ops, or a door's body). 400 on a bad id, or an id with a dry run"""
    dry = bool(dry or getattr(AGENT, "dry", False))
    if rid is None: rid = next_rid()
    elif not (isinstance(rid, str) and RID.fullmatch(rid)): raise Fail(400, "request_id: 8 to 128 of A-Z a-z 0-9 . _ : -")
    if rid and dry: raise Fail(400, "a dry run keeps nothing: request_id and dry_run are not sent together")
    if not rid: return None, dry, None
    return rid, dry, sent or getattr(AGENT, "rsum", None) or hashlib.sha256(json.dumps(what, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def once(caller, run, rid=None, dry=False, what=None):
    """a write door outside write() (claim, done, vouch, erase, the two-press act): run(c) gives its answer in one transaction, kept
    as write() keeps one: a resend is answered from the receipt, marked replayed; a dry run rolls back, marked dry_run; an answer of
    None (a claim that took nothing) keeps no receipt. A psycopg error goes on to the door's own db_fail."""
    rid, dry, sent = request(rid, dry, what)
    try:
        with tx(caller) as c:
            kept = replayed(c, rid, sent) if rid else None
            if kept is not None: return kept[0]
            out = run(c)
            if dry: raise Dry([out])
            if rid and out is not None: c.execute("SELECT core_receipt(%s, %s, %s::jsonb)", (rid, sent, json.dumps([out])))
        return out
    except Dry as d: return dict(d.out[0], dry_run=True) if isinstance(d.out[0], dict) else d.out[0]
    except psycopg.Error as e:
        if rid and getattr(e, "sqlstate", None) == "23505" and getattr(getattr(e, "diag", None), "constraint_name", None) == "fact_once":
            with tx(caller) as c: kept = replayed(c, rid, sent)      # a twin committed first: its answer
            if kept is not None: return kept[0]
        raise


def replayed(c, rid, sent):
    """the answers kept under this request id, each marked replayed; 409 when the id was sent with something else; None when it is new"""
    r = c.execute("SELECT core_receipt_of(%s)", (rid,)).fetchone()[0]
    if r is None: return None
    if r.get("ops") != sent: raise Fail(409, "request_id was sent before with another write", reason="request_reused", request_id=rid)
    return [dict(x, replayed=True) if isinstance(x, dict) else x for x in (r.get("answer") or [])]


def resent(caller):
    """the kept answers of the current tool call's next write when it already committed (a resend), else None: for a tool that checks
    a revision before it writes (brain_document_edit), so a resend is answered from its receipt, not refused as stale"""
    r = getattr(AGENT, "rid", None)
    if not r: return None
    with tx(caller) as c: return replayed(c, "%s:%d" % (r, AGENT.nwrite + 1), AGENT.rsum)


def refused(caller, n):
    """a write the caller may not make on n: 403 naming the end when its change grant, its member link to a group with change, or
    (when it sees nothing) its own grant on n ended (core_grant_ended, B1); else 404 when it may not see n, 403 when it may"""
    with tx(caller) as c: t = c.execute("SELECT core_grant_ended(%s)", (n,)).fetchone()[0]
    if t: return Fail(403, "may not change this node: the caller's grant on it ended at %s" % t.isoformat(), id=n, reason="grant_ended", ended=t.isoformat())
    if not may_see(caller, n): return Fail(404, "not found", id=n, reason="not_found")
    return Fail(403, "may not change this node", id=n, reason="not_allowed")


SWEEPS = (1, 3)   # ending a member or change link re-checks what its holder filed (core_sweep, 27-filing.sql), which may end `in` links


def kind_locks(c, ops):
    """the brain-wide locks the ops will take (member 7001, in 7005, landing 7110), locked first and in that order by
    core_kind_locks, before any lock on a node or a search bucket: no two writes wait on each other in a circle over them (C3b)"""
    kinds, grants = set(), []
    for a in ops:
        if a.get("op") == "node" and a.get("space") is not None: kinds.add(5)   # a create in a group's key space drops the maker's change link
        if a.get("op") not in ("link", "unlink"): continue
        try: k = kind_of(a.get("kind"))
        except Fail: continue                                          # its own op refuses it, in order
        kinds.add(k)
        if a["op"] == "unlink" and k in SWEEPS: kinds.add(5)
        if k in (2, 3):
            try: grants.append(str(uuid.UUID(str(a.get("dst")))))
            except ValueError: pass                                    # a $ref: a node this write creates, with no contents yet
    kinds &= {1, 5, 110}
    if not (kinds or grants): return
    # pool-leader C (14 Dec 2026, run/brain-api-pool-1214.md cause 2): the brain-wide locks wait at most KIND_LOCK_MS, not the
    # request's whole bound (~29 s). A write that cannot get 7001/7005/7110 or its grant buckets that fast answers 503 lock_wait and
    # gives back its pool slot and its pooler server connection at once, instead of keeping both while it queues. The FROM subquery
    # (volatile, so not pulled up) sets the 3 s bound before core_kind_locks runs; the request's own bound comes back after it.
    ms = int((left() - 1.0) * 1000); ms = KIND_LOCK_MS if ms > KIND_LOCK_MS else max(1, ms)
    try:
        c.execute("SELECT core_kind_locks(%s::smallint[], %s::uuid[]) FROM (SELECT set_config('lock_timeout', %s, true)) b",
                  (sorted(kinds), grants, "%dms" % ms))
    except psycopg.errors.LockNotAvailable as exc:
        raise Fail(503, "another write kept a brain-wide write lock for %g s: retry" % (KIND_LOCK_MS / 1000.0), reason="lock_wait") from exc
    c.execute("SELECT set_config('lock_timeout', %s, true)", (wait_ms(),))


KIND_LOCK_MS = 3000   # pool-leader C: the longest a write waits for core_kind_locks (a 100-grant batch keeps 7005 shared for its whole run)


# ---- reads ---------------------------------------------------------------------------------------------------------------
FACTS_MAX, LINKS_MAX = 200, 1000
NODE_FACTS = """SELECT coalesce(json_agg(f), '[]') FROM (SELECT id, body, source, by, at FROM fact
  WHERE node = %(n)s AND (%(before)s::bigint IS NULL OR id < %(before)s) AND (%(kinds)s::text[] IS NULL OR body->>'kind' = ANY (%(kinds)s))
  ORDER BY id DESC LIMIT %(flim)s) f"""
# the other ends are checked in one call, core_may_see_any (core/sql/35-db-cpu.sql: core_may_see's rule on each id, the caller's
# side worked out once), not core_may_see once per link: the same links are listed (load test 25 Nov)
# The call sits in a scalar subquery, so it runs once per read; IN (SELECT unnest(f(...))) re-ran it for every link row
# (load test 25 Nov ~06:10Z: 4.96 M calls for 193 k reads, open p95 150 -> 475 ms).
NODE_LINKS = """WITH a AS MATERIALIZED (
    SELECT l.dst AS id, l.kind, 'out' AS dir FROM link l WHERE l.src = %(n)s AND l.kind >= 100 AND (%(lk)s::int IS NULL OR l.kind = %(lk)s)
    UNION ALL
    SELECT l.src, l.kind, 'in' FROM link l WHERE l.dst = %(n)s AND l.kind >= 100 AND (%(lk)s::int IS NULL OR l.kind = %(lk)s))
  SELECT coalesce(json_agg(x ORDER BY x.dir DESC, x.kind, x.id), '[]') FROM (SELECT * FROM (
    SELECT a.id, a.kind, a.dir FROM a WHERE a.id IN (SELECT s.id FROM unnest((SELECT core_may_see_any(ARRAY(SELECT DISTINCT a.id FROM a)))) AS s(id))) y
  WHERE (%(ek)s::text[] IS NULL OR (SELECT CASE WHEN left(ltrim(e.body), 1) = '{' AND pg_input_is_valid(e.body, 'jsonb') THEN e.body::jsonb->>'kind' END
                                    FROM node e WHERE e.id = y.id) = ANY (%(ek)s::text[]))
    AND (%(la)s::text IS NULL OR y.dir < %(la_dir)s::text OR (y.dir = %(la_dir)s::text AND (y.kind, y.id) > (%(la_kind)s::smallint, %(la_id)s::uuid)))
  ORDER BY y.dir DESC, y.kind, y.id LIMIT %(llim)s) x"""
# step 28 (core/sql/39-node-links.sql): the same rows in the same order from core_node_links, which reads one window of the node's
# links from their index and checks only those linked nodes, instead of every link through the walls (26 Nov: a node with ~2,000
# links cost 50-86 ms for links_limit=1, the walls hashing all of the caller's grants; now under 1 ms). NODE_LINKS stays for a
# database before step 28.
NODE_LINKS_WINDOW = """SELECT coalesce(json_agg(json_strip_nulls(json_build_object('id', x.id, 'kind', x.kind, 'dir', x.dir, 'until', x.until,
  'by', x.by, 'at', x.at, 'readable', x.readable, 'ended', CASE WHEN core_ended_at(x.id) IS NOT NULL THEN true END)) ORDER BY x.o), '[]')
  FROM core_link_list(%(n)s, %(lk)s::int, %(ek)s::text[], %(la_dir)s::text, %(la_kind)s::smallint, %(la_id)s::uuid, %(llim)s, %(lend)s)
       WITH ORDINALITY AS x(id, kind, dir, until, by, at, readable, o)"""
LINKS_WINDOW = False   # the database has step 35's core_link_list (looked up per read until true; once true, stays)
# ends=1: each listed link carries its other end's node, read in the same transaction under the same check (core_may_see): an end
# the caller may not see is never listed (as without ends), and one that stops being visible between the two reads comes back
# as node null, never its body. ENDS_MAX bounds one answer's ends and ENDS_BYTES their bodies together (review nodeends-1123 #1):
# past ENDS_BYTES (in id order) an end carries no `node`, only node_too_large: true, and is read on its own.
NODE_ENDS = """SELECT v.id, CASE WHEN sum(octet_length(v.body)) OVER (ORDER BY v.id) <= %(cap)s THEN v.body END, v.rev, v.by, v.at FROM node v
  WHERE v.id = ANY ((SELECT core_may_see_any(%(ids)s::uuid[]))::uuid[])"""
# the newest fact of the asked kinds of each end kept whole (never of a node_too_large end), with its size; same transaction
LAST_FACTS = """SELECT v.id, lf.f, octet_length(lf.f::text) FROM unnest(%(ids)s::uuid[]) AS v(id) CROSS JOIN LATERAL
    (SELECT json_build_object('id', f.id, 'body', f.body, 'source', f.source, 'by', f.by, 'at', f.at) AS f
       FROM (SELECT id, body, source, by, at FROM fact WHERE node = v.id ORDER BY id DESC LIMIT %(lfscan)s) f
      WHERE f.body->>'kind' = ANY (%(lfk)s::text[]) ORDER BY f.id DESC LIMIT 1) lf ORDER BY v.id"""
ENDS_MAX, ENDS_DEFAULT, ENDS_BYTES = 500, 200, 8 << 20
# step 29 (core/sql/40-last-facts.sql): the same rows from core_last_facts, which judges the fact wall once per end (one
# core_may_change) instead of once per scanned fact (27 Nov: a node read with 110 linked nodes and 14 kinds: ~8,000 policy checks, 228 ms
# on the stand; 2.3 s alone on a live deployment). LAST_FACTS stays for a database before step 29.
LAST_FACTS_FN = """SELECT x.node, json_build_object('id', x.id, 'body', x.body, 'source', x.source, 'by', x.by, 'at', x.at),
    octet_length(json_build_object('id', x.id, 'body', x.body, 'source', x.source, 'by', x.by, 'at', x.at)::text)
  FROM core_last_facts(%(ids)s::uuid[], %(lfk)s::text[], %(lfscan)s) x ORDER BY x.node"""
LAST_FACTS_ONE = False   # the database has step 29's core_last_facts (looked up per read until true; once true, stays)
# last_fact_kinds=A,B (with ends=1): each end also carries `last_fact`, its newest fact whose body.kind is one of them, among its
# LAST_FACT_SCAN newest facts (the facts the caller may see: the fact table's row policy applies, as for `facts`), or null. Its
# bytes count toward the same ENDS_BYTES as the end bodies: past them an end carries last_fact_too_large: true instead. The
# kinds are the caller's words: the core names none (a reader asks for the kinds that mean "moved" to it).
LAST_FACT_SCAN = 200                # = FACTS_MAX: never more facts examined per end than one facts read
NODE_METER = "SELECT coalesce(json_agg(json_build_object('key', key, 'used', used, 'limit', lim) ORDER BY key), '[]') FROM meter WHERE node = %(n)s"
# corefast.2, step 31 (core/sql/43-page-path.sql): the head and the fact page in one call (core_node_page: the node's two access answers
# worked out once, its facts read newest first from fact_pkey; before, fact_see judged every scanned fact: 2 ms a page, the top statement
# of the x100 page load), and the ends with their last facts in one call (core_node_ends: each end judged once, not three times).
# The same rows as the reads above; those stay for a database before step 31. PAGE_FNS: looked up once per process.
NODE_PAGE = "SELECT id, body, rev, by, at, can_change, facts FROM core_node_page(%(n)s, %(before)s::bigint, %(kinds)s::text[], %(flim)s)"
NODE_ENDS_FN = """SELECT id, body, rev, by, at, last_fact, last_size FROM core_node_ends(%(ids)s::uuid[], %(cap)s, %(lfk)s::text[], %(lfscan)s)"""
NODE_FILED = "SELECT coalesce(json_agg(json_build_object('dst', f.dst, 'by', f.by) ORDER BY f.at, f.dst), '[]') FROM link f WHERE f.src = %(n)s AND f.kind = 5"
NODE_REST = ("SELECT (SELECT coalesce(json_agg(json_build_object('dst', g.dst, 'holder', g.holder, 'kind', g.kind, 'until', g.until, 'by', g.by,"  # nosec B608: constant SQL text; values go as %(name)s args
             " 'at', g.at, 'readable', g.readable, 'holder_ended', g.holder_ended) ORDER BY g.o), '[]') FROM core_grant_list(%(n)s, %(gvia)s, %(gend)s, %(ga_dst)s::uuid,"
             " %(ga_holder)s::uuid, %(ga_kind)s::smallint, %(glim)s) WITH ORDINALITY AS g(dst, holder, kind, until, by, at, readable, holder_ended, o)),"
             " (" + NODE_METER + "),"  # nosec B608: constant SQL text; values go as %(name)s args
             " (" + NODE_FILED + "),"  # nosec B608: constant SQL text; values go as %(name)s args
             " (SELECT coalesce(json_agg(json_build_object('kind', h.kind, 'holder_kind', h.holder_kind, 'count', h.n) ORDER BY h.kind, h.holder_kind), '[]')"
             " FROM core_grant_hidden(%(n)s, %(gvia)s, %(gend)s) h),"
             " core_ended_at(%(n)s)")                                           # C6: when the node was ended, else NULL (node_end's wall applies)
# with step 31 the read's first statement is all of these at once, on core_node_page; core_link_list, core_grant_list and core_grant_hidden
# are step 35's, and this code needs step 35 (/readyz answers 503 on an older database); meter and filed_in stay plain reads as core_app
NODE_ONE = ("SELECT p.id, p.body, p.rev, p.by, p.at, p.can_change, p.facts, (" + NODE_LINKS_WINDOW + "),"  # nosec B608: constant SQL text; values go as %(name)s args
            + NODE_REST[len("SELECT"):] + " FROM core_node_page(%(n)s, %(before)s::bigint, %(kinds)s::text[], %(flim)s) p")
# Speed P3, step 55 (core/sql/65-nodes-read.sql): get_nodes reads all its nodes in ONE statement. core_nodes_read answers NODE_ONE's
# columns for every id the caller may see, the caller's side worked out once and all ids judged in one core_access call (before: one
# NODE_ONE per id, which judged its node four times and each listed link's other side once more through node_end's wall); meter and
# filed_in stay plain reads as core_app, as in NODE_ONE. core_nodes_far: the far nodes (the query's =1) of all those nodes in one call.
NODES_READ = ("SELECT p.id, p.body, p.rev, p.by, p.at, p.can_change, p.facts, p.links, p.grants, (" + NODE_METER.replace("%(n)s", "p.id") + "), ("  # nosec B608: constant SQL text; values go as %(name)s args
              + NODE_FILED.replace("%(n)s", "p.id") + "), p.grants_hidden, p.ended"
              " FROM core_nodes_read(%(ids)s::uuid[], %(before)s::bigint, %(kinds)s::text[], %(flim)s::int, %(lk)s::int, %(ek)s::text[], %(la_dir)s::text,"
              " %(la_kind)s::smallint, %(la_id)s::uuid, %(llim)s::int, %(lend)s::boolean, %(gvia)s::boolean, %(gend)s::boolean, %(ga_dst)s::uuid,"
              " %(ga_holder)s::uuid, %(ga_kind)s::smallint, %(glim)s::int) p")
NODES_FAR = """SELECT node, id, body, rev, by, at, last_fact, last_size FROM core_nodes_far(%(nodes)s::uuid[], %(far)s::uuid[], %(cap)s::bigint, %(lfk)s::text[], %(lfscan)s::int)"""
NODES_FN = None   # the database has step 55's core_nodes_read and core_nodes_far (looked up once per process; before: one NODE_ONE per id)
PAGE_FNS = None


def _flag(q, k):
    v = q.get(k, [None])[0]
    if v not in (None, "", "0", "1"): raise Fail(400, "%s is 1 or 0" % k)
    return v == "1"


def limit(name):
    """one number from the operator's Limits record (limits.py, with W0); missing or invalid: 503, as every reader of it answers.
    A 503 met on the way keeps its reason (busy, deadlock, lock_wait, bound: C3b), so the caller still knows why and to retry"""
    try: return limits.get(name)
    except (limits.Missing, Fail) as e:
        if isinstance(e, Fail) and e.status == 503 and e.extra.get("reason"): raise
        raise Fail(503, "refused while the operator's limits are unreadable (%s)" % (e,)) from e


def node_bounds(nid, caller=None):
    """(get_bytes, grants_read) for a node read. While the operator's Limits record is unreadable every read refuses (503), except a
    read of that record itself (C2b): it is how the record is repaired, so it is answered without the record's bounds (no byte cap from
    it, no grants piece) and every other caller of a limit still refuses. (None, None) then."""
    try: return limit("get_bytes"), limit("grants_read")
    except Fail as e:
        if e.status != 503 or e.extra.get("reason") or str(nid) != seedkeys.sid(limits.KEY) or str(caller) != seedkeys.OPERATOR: raise   # the operator only
        return None, None


def _list(q, k, allowed=None, most=100):
    """a list parameter, repeated (k=a&k=b) or comma-separated (k=a,b) alike: at most `most` names of at most 100 characters,
    each one of `allowed` when given; a repeat counts once"""
    v = list(dict.fromkeys(x for s in q.get(k, []) for x in str(s).split(",") if x))
    if len(v) > most or any(len(x) > 100 for x in v): raise Fail(400, "%s: at most %d names of at most 100 characters" % (k, most))
    if allowed is not None and any(x not in allowed for x in v): raise Fail(400, "%s: each one of %s" % (k, str(allowed)))
    return v


def _int(q, k, lo, hi, default):
    v = q.get(k, [None])[0]
    if v in (None, ""): return default
    try: v = int(v)
    except ValueError as exc: raise Fail(400, "%s must be a number" % k) from exc
    if not lo <= v <= hi: raise Fail(400, "%s must be %d..%d" % (k, lo, hi))
    return v


HEAD = ("id", "rev", "by", "at", "can_change", "vouched", "ended")   # always answered: which node, at which rev, and its end (C6)
PIECES = ("body", "meter", "filed_in", "facts", "links", "grants")    # include=a,b names them; they take the room in this order
NEXT = {"facts": lambda x: x["id"], "links": lambda x: "%s:%s:%s" % (x["dir"], KINDS.get(x["kind"], x["kind"]), x["id"]),
        "grants": lambda x: "%s:%s:%s" % (x["dst"], x["holder"], KINDS.get(x["kind"], x["kind"]))}   # the cursor after an item (facts_before, links_after, grants_after); a kind's name reads back as its number


def answer_bytes(v):
    """bytes of v as both doors write it: the REST answer and the tool's text are json.dumps(v, default=str)"""
    return len(json.dumps(v, default=str))


def entry_bytes(k, v):
    """bytes one more field k: v adds to an answer (', "k": v')"""
    return 4 + len(json.dumps(k)) + answer_bytes(v)


def fit(d, inc, fields, body_from, room):
    """d cut to the pieces in inc and to room bytes, the pieces taking the room in PIECES order. The head always comes. A list stops
    before the first item that would pass room, and its *_next reads on from the last item answered; an item that alone would pass it
    is named with its bytes, and its `next` reads on past it. left_out names every cut ({name, bytes?, next?}) and comes on top of
    room: it is the one thing an answer carries beyond max_bytes. The one place an answer's bytes are counted (get_node, get_nodes)."""
    keep, left = {}, []
    room -= answer_bytes({k: d[k] for k in HEAD if k in d})          # `ended` only on an ended node
    for p in PIECES + ("grants_hidden",):                               # grants_hidden (C1) comes with grants
        if ("grants" if p == "grants_hidden" else p) not in inc or p not in d: continue
        v = d[p]
        if p == "body":
            got, e = fit_body(v, fields, body_from, room)
            keep.update(got); room -= sum(entry_bytes(k, x) for k, x in got.items())
            if e: left.append(e)
            continue
        if p in NEXT:                                                   # facts, links, grants: item by item
            got, cur, used, e = fit_items(p, v, d.get(p + "_next"), room, NEXT[p])
            if got is not None: keep[p], keep[p + "_next"] = got, cur; room -= used
            if e: left.append(e)
            continue
        if entry_bytes(p, v) > room: left.append({"name": p, "bytes": answer_bytes(v)}); continue
        keep[p] = v; room -= entry_bytes(p, v)
    out = {k: (keep[k] if k in keep else d[k]) for k in d if k in HEAD or k in keep}   # today's order of fields
    out.update((k, x) for k, x in keep.items() if k not in out)                         # what only a cut adds: body_next, fields_bytes
    if left: out["left_out"] = left
    return out


def fit_items(p, v, nxt, room, after, nkey=None):
    """-> (items, cursor, bytes, left_out entry or None): list p's items in order while they fit room beside their cursor field nkey
    (default p_next), which is nxt when all fit, else after(the last item answered). When the first item alone would pass room, none
    is answered, and the entry names its bytes and the cursor past it. find's results take the room through it too."""
    nkey = nkey or p + "_next"
    got, used = [], entry_bytes(p, [])
    for x in v:
        c = answer_bytes(x) + (2 if got else 0)
        if used + c + entry_bytes(nkey, after(x)) > room: break
        got.append(x); used += c
    if len(got) < len(v) and not got: return None, None, 0, {"name": p, "bytes": answer_bytes(v[0]), "next": after(v[0])}
    cur = nxt if len(got) == len(v) else after(got[-1])
    if used + entry_bytes(nkey, cur) > room: return None, None, 0, {"name": p, "bytes": answer_bytes(v)}
    return got, cur, used + entry_bytes(nkey, cur), (None if len(got) == len(v) else {"name": p, "next": cur})


def fit_body(b, fields, body_from, room):
    """-> (answer fields, left_out entry or None) for a body in room bytes: whole when it fits. fields: only those top-level fields of a
    JSON object body, each whole; body_from: the one field named, when its value is text, from that character on, as far as fits, with
    body_next where it stops. A JSON object body that does not fit comes as fields_bytes ({field: bytes of the body with that field
    alone}); any other body that does not fit, or that fields cannot pick from, is named in left_out with its bytes."""
    o = None
    if fields or entry_bytes("body", b) > room:
        try: o = json.loads(b)
        except ValueError: pass
        if not isinstance(o, dict): o = None
    if fields:
        if o is None: return {}, {"name": "body", "bytes": answer_bytes(b)}
        o = {k: o[k] for k in fields if k in o}
        f = fields[0]
        if len(fields) == 1 and isinstance(o.get(f), str) and (body_from or entry_bytes("body", json.dumps(o, separators=(",", ":"))) > room):
            return text_from(f, o[f], body_from, room)
        b = json.dumps(o, separators=(",", ":"))
    if entry_bytes("body", b) <= room: return {"body": b}, None
    if o is None: return {}, {"name": "body", "bytes": answer_bytes(b)}
    sizes = {k: answer_bytes(json.dumps({k: x}, separators=(",", ":"))) for k, x in o.items()}
    return ({"fields_bytes": sizes} if entry_bytes("fields_bytes", sizes) <= room else {}), {"name": "body", "bytes": answer_bytes(b)}


def text_from(f, s, start, room):
    """the body {f: s[start:end]} for the largest end that fits room (bytes grow with end), with body_next = end while text is left"""
    rest = s[start:]
    def body(n): return json.dumps({f: rest[:n]}, separators=(",", ":"))
    def fits(n): return entry_bytes("body", body(n)) + (entry_bytes("body_next", start + n) if n < len(rest) else 0) <= room
    lo, hi = 0, max(0, min(len(rest), room))                           # a character is one byte or more
    if fits(hi): lo = hi
    while lo < hi:                                                      # else the largest n that fits, by halves
        m = (lo + hi + 1) // 2
        if fits(m): lo = m
        else: hi = m - 1
    if not fits(lo) or (lo == 0 and rest): return {}, {"name": "body", "bytes": answer_bytes(body(len(rest)))}
    if lo == len(rest): return {"body": body(lo)}, None
    return {"body": body(lo), "body_next": start + lo}, {"name": "body", "next": start + lo}


def key_ids(caller, keys, of=None, space=None):
    """keys -> the nodes they name, each in one space (C4): space=<group id> reads that group's key space; else `of` names whose
    keys: me (the default), operator, or an identity's id. core_key_find(key, s, own) answers the alias first in a space the caller
    reads, else the key's own id, and only a node the caller may see. A key that names none keeps its own id, so the read answers
    it missing, as before."""
    if of is not None and space is not None: raise Fail(400, "of or space, one of them")
    s, own = (U(space, "space"), False) if space is not None else (caller if of in (None, "me") else seedkeys.OPERATOR if of == "operator" else U(of, "of"), True)
    try:
        with tx(caller) as c: got = [c.execute("SELECT core_key_find(%s, %s, %s)", (k, s, own)).fetchone()[0] for k in keys]
    except psycopg.Error as e: raise db_fail(e, caller) from e
    return [str(g) if g else seedkeys.key_id(s, k) if own else seedkeys.space_key_id(s, k) for g, k in zip(got, keys, strict=False)]


def get_node(caller, nid, q=None):
    """get node (docs/api.md), with two extensions:
    meter    every meter on the node (key, used, limit), read under the node's own check (09-gate.sql's wall);
    paging   facts newest first: facts_limit (1..200, default 50), facts_before=<fact id>, fact_kinds=a,b (body.kind);
             links ordered out before in, then kind, then id: links_limit (1..1000, default 1000), link_kind=<n>,
             links_after=<the links_next of the previous page>. facts_next / links_next: the cursor of the next page, or null.
    ends     ends=1: each link also carries `node`, its other end ({id, body, rev, by, at, vouched}), checked like GET /v1/node/<end>;
             links_limit is then 1..500 (default 200); past 8 MiB of end bodies in one answer an end carries node_too_large: true
             instead of `node`. ends_kinds=A,B lists only links whose other end's body.kind is one of them.
             last_fact_kinds=A,B (only with ends=1, up to 20): each end's `node` also carries `last_fact`, its newest fact
             ({id, body, source, by, at}) of one of those body.kinds among its newest LAST_FACT_SCAN the caller may see, or null;
             past ENDS_BYTES (end bodies and these facts together) last_fact_too_large: true instead.
    pieces   include=a,b of PIECES (default all); the head (HEAD) always comes. fields=a,b: only those top-level fields of a JSON object
             body, each whole. body_from=<n> (with one field in fields): that field's text from character n, with body_next.
    bytes    max_bytes (1..get_bytes, default get_bytes; the tool door: tool_get_bytes) counts the head and every piece (fit); left_out
             names each cut, with the cursor to read on, and comes on top."""
    n = _node_q(caller, nid, q)
    with tx(caller) as c: d = _node_read(c, n)
    if d is None: raise Fail(404, "not found", id=nid)
    return _node_done(n, d)


def _node_q(caller, nid, q):
    """get_node's query, checked and read into what _node_read and _node_done need (no database: a bad query is refused before any read)"""
    q = dict(q or {})
    inc = set(_list(q, "include", PIECES) or PIECES); fields = _list(q, "fields"); body_from = _int(q, "body_from", 0, 1 << 31, 0)
    if fields or body_from: inc.add("body")                             # fields and body_from read the body: it comes with them
    for k, piece in (("facts_limit", "facts"), ("links_limit", "links")):
        if str(q.get(k, [None])[0]).strip() == "0": inc.discard(piece); q.pop(k)   # 0: none of that piece, not an error
    if body_from and len(fields) != 1: raise Fail(400, "body_from reads the one field named in fields")
    most, top = node_bounds(nid, caller)
    if most is None: inc.discard("grants"); most = sys.maxsize          # C2b: the unreadable Limits record itself, read to repair it
    room = _int(q, "max_bytes", 1, most, most)
    ends = q.get("ends", [None])[0]
    if ends not in (None, "", "0", "1"): raise Fail(400, "ends is 1 or 0")
    ends = ends == "1"
    flim = _int(q, "facts_limit", 1, FACTS_MAX, 50) if "facts" in inc else 1   # 43's read answers no node at 0: one fact is read, and fit drops it
    llim = _int(q, "links_limit", 1, ENDS_MAX, ENDS_DEFAULT) if ends else _int(q, "links_limit", 1, LINKS_MAX, LINKS_MAX)
    ek = [k for k in (q.get("ends_kinds", [""])[0] or "").split(",") if k] or None
    if ek and (len(ek) > 20 or any(len(k) > 100 for k in ek)): raise Fail(400, "ends_kinds: at most 20 kinds of at most 100 characters")
    lfk = [k for k in (q.get("last_fact_kinds", [""])[0] or "").split(",") if k] or None
    if lfk and (len(lfk) > 20 or any(len(k) > 100 for k in lfk)): raise Fail(400, "last_fact_kinds: at most 20 kinds of at most 100 characters")
    if lfk and not ends: raise Fail(400, "last_fact_kinds needs ends=1")
    if "links" not in inc: llim = 0                                     # the window reads nothing at 0 (core_link_list, as 39)
    before = _int(q, "facts_before", 1, 2**62, None); lk = q.get("link_kind", [None])[0]
    lk = kind_of(lk) if lk not in (None, "") else None
    lend, gvia, gend, gone = _flag(q, "links_ended"), _flag(q, "grants_via"), _flag(q, "grants_ended"), _flag(q, "ended")
    glim = _int(q, "grants_limit", 1, top, top) if "grants" in inc else 0   # core_grant_list reads none at 0
    ga = q.get("grants_after", [None])[0] or None; ga_dst = ga_holder = ga_kind = None
    if ga:
        try: ga_dst, ga_holder, ga_kind = ga.split(":"); ga_dst, ga_holder, ga_kind = U(ga_dst), U(ga_holder), int(ga_kind); assert ga_kind in (2, 3)
        except Exception as exc: raise Fail(400, "grants_after is the grants_next of a previous answer") from exc
    kinds = [k for k in (q.get("fact_kinds", [""])[0] or "").split(",") if k] or None
    la = q.get("links_after", [None])[0] or None; la_dir = la_kind = la_id = None
    if la:
        try: la_dir, la_kind, la_id = la.split(":"); la_kind = int(la_kind); la_id = U(la_id); assert la_dir in ("in", "out")
        except Exception as exc: raise Fail(400, "links_after is the links_next of a previous answer") from exc
    a = {"n": nid, "before": before, "kinds": kinds, "flim": flim, "lk": lk, "la": la, "la_dir": la_dir, "la_kind": la_kind,
         "la_id": la_id, "llim": llim, "ek": ek, "lend": lend, "gvia": gvia, "gend": gend, "ga_dst": ga_dst, "ga_holder": ga_holder,
         "ga_kind": ga_kind, "glim": glim}
    return {"inc": inc, "fields": fields, "body_from": body_from, "room": room, "far": ends, "flim": flim, "llim": llim, "lfk": lfk, "gone": gone, "glim": glim, "a": a}


def _node_head(r):
    """NODE_ONE's (or NODES_READ's) answer for one node -> its dict before the far nodes and _node_done"""
    d = dict(zip(["id", "body", "rev", "by", "at", "can_change", "facts", "links", "grants", "meter"], r[:10], strict=False))
    d["filed_in"] = [{"dst": str(x["dst"]), "by": str(x["by"])} for x in r[10]]; d["grants_hidden"] = r[11]
    if r[12]: d["ended"] = {"at": r[12].isoformat()}          # C6: the end time (core_ended_at), on an ended node only
    return d


def _nodes_read(c, qs, ids):
    """get_nodes's read of all its ids inside the caller's transaction c (step 55): {id: what _node_read answers of it}, in two
    statements whatever the number of ids (NODES_READ, and NODES_FAR for the far nodes), or None when this database has not step 55 or
    the ids' queries differ in more than the id (they never do from get_nodes: one query for all), so the caller reads one by one"""
    global NODES_FN
    if NODES_FN is None:
        NODES_FN = c.execute("SELECT to_regprocedure('core_nodes_read(uuid[],bigint,text[],int,int,text[],text,smallint,uuid,int,boolean,boolean,boolean,uuid,uuid,smallint,int)') IS NOT NULL"
                             " AND to_regprocedure('core_nodes_far(uuid[],uuid[],bigint,text[],int)') IS NOT NULL").fetchone()[0]
    if not NODES_FN or not ids: return None
    a0, lfk, far = qs[ids[0]]["a"], qs[ids[0]]["lfk"], qs[ids[0]]["far"]
    if any({k: v for k, v in qs[i]["a"].items() if k != "n"} != {k: v for k, v in a0.items() if k != "n"} or qs[i]["lfk"] != lfk or qs[i]["far"] != far
           for i in ids): return None
    got = {i: None for i in ids}
    by = {}
    for r in c.execute(NODES_READ, dict(a0, ids=[str(i) for i in ids])).fetchall(): by[str(r[0])] = _node_head(r)
    for i in ids: got[i] = by.get(str(i))
    if far:
        pairs = [(str(i), e) for i in ids if got[i] and got[i]["links"] for e in {x["id"]: 1 for x in got[i]["links"]}]
        fr = {}
        if pairs:
            for r in c.execute(NODES_FAR, {"nodes": [p[0] for p in pairs], "far": [p[1] for p in pairs], "cap": ENDS_BYTES, "lfk": lfk,
                                            "lfscan": LAST_FACT_SCAN}).fetchall():
                fr.setdefault(str(r[0]), []).append(r[1:])
        for i in ids:
            if got[i]: _node_far(c, got[i], lfk, fr.get(str(i), []))
    return got


def audience_allows(c, sources, targets, personal):
    """Only the database has the full grant graph. Require a positive answer."""
    return c.execute("SELECT core_audience_allows(%s::uuid[], %s::uuid[], %s)",
                     (sorted(sources), sorted(targets), personal)).fetchone()[0] is True


def _node_read(c, n):
    """one node's read inside the caller's transaction c, as _node_q set it up: its answer before _node_done, or None when the caller
    may not see it (a miss raises nothing inside c, so the transaction closes the normal way and keeps its prepared statements)"""
    global LINKS_WINDOW, PAGE_FNS
    a, lfk, far = n["a"], n["lfk"], n["far"]   # far: each link's other node read too (the query's =1)
    r = None
    if PAGE_FNS is None:   # step 31's core_node_page / core_node_ends (looked up once per process; a database before step 31: the old reads)
        PAGE_FNS = c.execute("SELECT to_regprocedure('core_node_page(uuid,bigint,text[],int)') IS NOT NULL").fetchone()[0]
    if PAGE_FNS:   # the head, the fact page, the links window, grants, meter and filed_in in ONE statement (one round trip, one snapshot)
        r = c.execute(NODE_ONE, a).fetchone()
        if r: d = _node_head(r)
    else:
        r = c.execute("SELECT v.id, v.body, v.rev, v.by, v.at, core_may_change(v.id) FROM node v WHERE v.id = %(n)s AND core_may_see(v.id)", a).fetchone()
        if r:
            d = dict(zip(["id", "body", "rev", "by", "at", "can_change"], r, strict=False))
            d["facts"] = c.execute(NODE_FACTS, a).fetchone()[0]
    # a miss leaves the transaction the normal way (nothing was written): a Fail raised inside it rolled it back, and psycopg
    # answers every rollback with DEALLOCATE ALL, so each 404 dropped the connection's prepared statements and the next reads on
    # it prepared the walls' statements from scratch (26 Nov: ~80% of node reads on a live deployment were 404s; on the stand, preparing
    # them was 40% of the database's time under a burst)
    if r and not PAGE_FNS:
        if not LINKS_WINDOW:
            LINKS_WINDOW = c.execute("SELECT to_regprocedure('core_link_list(uuid,int,text[],text,smallint,uuid,int,boolean)') IS NOT NULL").fetchone()[0]
        d["links"] = c.execute(NODE_LINKS_WINDOW if LINKS_WINDOW else NODE_LINKS, a).fetchone()[0]
        # grants, meter and the `in` links out (F1(a): those the caller may see; its creator sees every one, whoever wrote it) in one
        # statement, read as core_app under the walls as before (corefast.2: one round trip, one snapshot, instead of three)
        d["grants"], d["meter"], fi, d["grants_hidden"], e = c.execute(NODE_REST, a).fetchone()
        if e: d["ended"] = {"at": e.isoformat()}                      # C6: as above
        d["filed_in"] = [{"dst": str(x["dst"]), "by": str(x["by"])} for x in fi]
    if r and far: _node_far(c, d, lfk)
    return d if r else None


def _node_far(c, d, lfk, fr=None):
    """far (the query's =1): each listed link carries its other node (and with lfk its last fact) in d["links"]. fr: those far nodes as
    step 31 answers them for this node (from core_nodes_far, get_nodes's one call for all its nodes); None: read here"""
    global LAST_FACTS_ONE
    if not d["links"]: return
    got = {}
    big = set()
    used = 0
    if fr is not None or PAGE_FNS:   # step 31: the ends and their last facts in one call, each end judged once (core_access)
        lfs = {}
        if fr is None:
            fr = c.execute(NODE_ENDS_FN, {"ids": list({x["id"] for x in d["links"]}), "cap": ENDS_BYTES, "lfk": lfk, "lfscan": LAST_FACT_SCAN}).fetchall()
        for i, b, rv, by, at, lf, n in fr:
            if b is None: big.add(str(i)); continue
            got[str(i)] = {"id": str(i), "body": b, "rev": rv, "by": str(by), "at": at.isoformat()}; used += len(b.encode())
            if lf is not None: lfs[str(i)] = (lf, n)
        lrows = [(i, lfs[i][0], lfs[i][1]) for i in sorted(lfs)] if lfk and got else []
    else:
        for i, b, rv, by, at in c.execute(NODE_ENDS, {"ids": list({x["id"] for x in d["links"]}), "cap": ENDS_BYTES}).fetchall():
            if b is None: big.add(str(i)); continue
            got[str(i)] = {"id": str(i), "body": b, "rev": rv, "by": str(by), "at": at.isoformat()}; used += len(b.encode())
        lrows = []
        if lfk and got:
            if not LAST_FACTS_ONE:
                LAST_FACTS_ONE = c.execute("SELECT to_regprocedure('core_last_facts(uuid[],text[],int)') IS NOT NULL").fetchone()[0]
            lrows = c.execute(LAST_FACTS_FN if LAST_FACTS_ONE else LAST_FACTS, {"ids": sorted(got), "lfk": lfk, "lfscan": LAST_FACT_SCAN}).fetchall()
    if lfk and got:
        for e in got.values(): e["last_fact"] = None
        for i, lf, n in lrows:
            e = got[str(i)]
            if used + n <= ENDS_BYTES: e["last_fact"] = lf; used += n
            else: del e["last_fact"]; e["last_fact_too_large"] = True
    for x in d["links"]:
        if str(x["id"]) in big: x["node_too_large"] = True
        else: x["node"] = got.get(str(x["id"]))


def _node_done(n, d):
    """a read node's answer, after its transaction gave the connection back (vouches may open its own on a cache miss)"""
    inc, fields, body_from, room, flim, llim, gone, glim = (n[k] for k in ("inc", "fields", "body_from", "room", "flim", "llim", "gone", "glim"))
    # op_writer opens its own transaction on a cache miss, so it runs only after this one has given its connection back: a
    # request never holds one pooled connection while it waits for a second (pool 3, ~330 open readers: every connection held,
    # every holder waiting, 30 s stall)
    d["vouched"] = vouches(d["by"])                   # content the operator stands behind at its current revision (no vouch before public)
    for x in d["links"]:
        if x.get("node"): x["node"]["vouched"] = vouches(x["node"]["by"])
    d["facts_next"] = d["facts"][-1]["id"] if len(d["facts"]) == flim else None
    d["links_next"] = ("%s:%s:%s" % (d["links"][-1]["dir"], d["links"][-1]["kind"], d["links"][-1]["id"])) if llim and len(d["links"]) == llim else None
    if not gone: d["links"] = [x for x in d["links"] if not x.get("ended")]   # links to ended nodes only with ended=1; the cursor above came first
    d["grants_next"] = ("%s:%s:%s" % (d["grants"][-1]["dst"], d["grants"][-1]["holder"], d["grants"][-1]["kind"])) if glim and len(d["grants"]) == glim else None
    for x in d["links"] + d["grants"] + d["grants_hidden"]: x["kind"] = KIND_NAMES.get(x["kind"], x["kind"])   # after the cursors: they parse numbers
    d["id"], d["by"], d["at"] = str(d["id"]), str(d["by"]), d["at"].isoformat()
    d = fit(d, inc, fields, body_from, room)
    return d


def get_revision(caller, nid, rev, q=None):
    """the node's body as it was at revision rev (C5a): core_body_at rebuilds it from the node's edit records, newest first, each
    undo checked by its record's hash. Change holders only, as for the records themselves; anyone else gets 404, as missing.
    410 not_kept: the records keep no text for that revision; sha256 still names it when a record carries its hash.
    q, the tool door's: fields, body_from and max_bytes as get_node reads them; the body is cut to that room by fit_body (C2b),
    and left_out names the cut. No q (the REST door, C5b's worker): the whole body."""
    r = _int({"rev": [str(rev)]}, "rev", 1, 2**31 - 1, None)
    if q is not None:
        fields = _list(q, "fields"); body_from = _int(q, "body_from", 0, 1 << 31, 0); most = limit("get_bytes")
        if body_from and len(fields) != 1: raise Fail(400, "body_from reads the one field named in fields")
        room = _int(q, "max_bytes", 1, most, most)
    with tx(caller) as c:
        got = c.execute("SELECT b, h FROM core_body_at(%s, %s)", (nid, r)).fetchone()
    if got is None: raise Fail(404, "not found", id=nid, reason="not_found")
    if got[0] is None: raise Fail(410, "revision %d is not kept" % r, id=nid, rev=r, sha256=got[1], reason="not_kept")
    if q is None: return {"id": nid, "rev": r, "body": got[0], "sha256": got[1]}
    d = {"id": nid, "rev": r, "sha256": got[1]}
    b, e = fit_body(got[0], fields, body_from, room - answer_bytes(d))
    d.update(b)
    if e: d["left_out"] = [e]
    return d


NODES_MAX, NODES_ENDS_MAX, NODES_SECONDS = 50, 20, 20


def id_list(text):
    """get_nodes' ids: comma-separated text, or a JSON array of ids (as text); spaces around each id dropped"""
    text = text or ""
    if isinstance(text, str) and text.strip().startswith("["):
        try: v = json.loads(text)
        except ValueError as exc: raise Fail(400, "ids: comma-separated ids, or a JSON array of ids") from exc
        if not (isinstance(v, list) and all(isinstance(x, str) for x in v)): raise Fail(400, "ids: a JSON array of ids as text")
        return [x.strip() for x in v if x.strip()]
    return [k.strip() for k in str(text).split(",") if k.strip()]


def get_nodes(caller, q=None):
    """get nodes (docs/api.md): GET /v1/nodes?ids=a,b,... answers {nodes, missing}: for each id, in the order asked, exactly what
    GET /v1/node/<id> answers that caller with the same query (each under its own check, all in one transaction: one snapshot, one
    pooled connection, so a first load is one request and one transaction, not one per record). An id the caller may not see is in `missing`, exactly like
    one that does not exist (as the 404 of the one-node read: nothing tells the two apart). At most NODES_MAX ids, NODES_ENDS_MAX
    with ends=1 (each end read carries up to 8 MiB); a repeated id is read once. Each node is read with the room max_bytes still has
    (fit); once a node comes back cut, the room is used, or NODES_SECONDS pass, the remaining ids are not read and come back in
    `unread`, in the order asked, to ask again. key=<key> (repeated) instead of ids: the nodes those keys name (key_ids, with `of` or
    `space`); `missing` and `unread` then list keys, and each node carries its `key`. Missing ids count toward max_bytes; unread, like
    left_out, comes on top."""
    q = q or {}
    raw, keys = id_list(q.get("ids", [""])[0]), [str(k) for k in q.get("key", []) if k]
    if bool(raw) == bool(keys): raise Fail(400, "ids (comma-separated) or key (repeated), one of them")
    named = dict(zip(key_ids(caller, keys, q.get("of", [None])[0], q.get("space", [None])[0]), keys, strict=False)) if keys else {}
    ids = list(named) if keys else list(dict.fromkeys(U(k, "ids") for k in raw))
    cap = NODES_ENDS_MAX if q.get("ends", [None])[0] == "1" else NODES_MAX
    if len(ids) > cap: raise Fail(400, "ids: at most %d (%s)" % (cap, "with ends=1" if cap == NODES_ENDS_MAX else "per request"))
    most = limit("get_bytes"); room = _int(q, "max_bytes", 1, most, most) - answer_bytes({"nodes": [], "missing": []})
    one = {k: v for k, v in q.items() if k not in ("ids", "key", "of", "space", "max_bytes")}
    nodes, missing, cut, t0 = [], [], False, time.monotonic()
    def rest(k): return {"nodes": nodes, "missing": missing, "unread": [named.get(x, str(x)) for x in ids[k:]]}
    # every id read in ONE transaction (one pooled connection, one caller set, one snapshot) instead of one transaction each: 20 records
    # were 20 transactions one after another, each its own checkout, BEGIN, set_config and COMMIT around one NODE_ONE (measured 10 Dec on a live deployment:
    # ~20-40 ms of database time a transaction, the database the limit under load). The query is checked for every id before any
    # read; the answers are then fitted in order exactly as before, so the room for the whole answer cuts the same places.
    qs = {i: _node_q(caller, i, dict(one)) for i in ids}
    got = {}
    with tx(caller) as c:
        # step 55: every id in one statement (the caller's side once, all ids judged together), the far nodes of all of them in one more
        many = _nodes_read(c, qs, ids)
        if many is not None: got = many
        else:
            for k, i in enumerate(ids):
                if k and time.monotonic() - t0 > NODES_SECONDS: break      # past NODES_SECONDS: the rest is not read
                got[i] = _node_read(c, qs[i])
    for k, i in enumerate(ids):
        kb = entry_bytes("key", named[i]) if keys else 0               # the node's key, counted in its room
        if (k and room - kb <= 0) or cut or i not in got or time.monotonic() - t0 > NODES_SECONDS: return rest(k)   # a budget for the whole answer: the rest is not read
        if got[i] is None:                                             # missing, or not the caller's to see: the one-node read's 404
            if k and answer_bytes(named.get(i, str(i))) + 2 > room: return rest(k)
            missing.append(named.get(i, str(i))); room -= answer_bytes(missing[-1]) + 2; continue
        qs[i]["room"] = max(1, room - kb)                              # the first id is always answered, its head at least (Box 5)
        n = _node_done(qs[i], got[i])
        if keys: n["key"] = named[i]
        b = answer_bytes({x: v for x, v in n.items() if x != "left_out"})
        if k and b > room: return rest(k)                              # past the room even cut (its head): not answered, as the rest
        nodes.append(n); room -= b + 2; cut = "left_out" in n
    return {"nodes": nodes, "missing": missing}


# whoami's own space: the nodes the caller or its groups were granted see or change on that the caller may see, those granted to the caller
# directly first, then by id descending, 100 of them, each body cut to 200 characters. The ids come first, the bodies of the 100 after.
# A live grant from the caller or one of its groups already means "may see" (core_may_see's own condition, and node_see's), so only a node
# whose every such grant has ended is checked, and only as far as the ordered list is read (27 Nov: ~9,900 grants to one caller on a live deployment;
# the old statement ran core_may_see on every granted node and grouped whole bodies before LIMIT: 6-14 s per call).
SPACE = """WITH c AS MATERIALIZED (
    SELECT l.dst AS id, min(CASE WHEN l.src = %(me)s::uuid THEN 0 ELSE 1 END) AS mine, bool_or(l.until IS NULL OR l.until > now()) AS live,
           max(l.seq) AS seq FROM link l WHERE l.kind IN (2, 3) AND l.src = ANY (%(h)s::uuid[]) GROUP BY l.dst),
  k AS MATERIALIZED (
    SELECT s.id, s.mine, s.seq FROM (SELECT c.id, c.mine, c.live, c.seq FROM c ORDER BY c.mine, c.seq DESC OFFSET 0) s
     WHERE (s.live OR (core_may_see(s.id) AND EXISTS (SELECT 1 FROM node e WHERE e.id = s.id)))
       AND (%(gone)s OR core_ended_at(s.id) IS NULL) LIMIT 100)
  SELECT n.id, left(n.body, 200), k.mine, core_ended_at(n.id) IS NOT NULL FROM k JOIN node n ON n.id = k.id ORDER BY k.mine, k.seq DESC"""


def session_submission(me, name, args, at):
    """Authenticate browser-only submissions across replicas. Bind every input and the caller."""
    raw = json.dumps([me, name, args, at], sort_keys=True, separators=(",", ":")).encode()
    return hmac.new(connections.CFG["k_token"], b"session-submission-v1\0" + raw, hashlib.sha256).hexdigest()


def whoami(caller, q=None):
    gone = _flag(q or {}, "ended")                                     # ended=1: ended nodes in the space too, each marked
    want = (q or {}).get("space", [None])[0] in (None, "") or _flag(q, "space")   # space=0: no own space (the SPACE statement is 250-770 ms of the call)
    with tx(caller) as c:
        groups = [str(r[0]) for r in c.execute("SELECT unnest(core_groups())").fetchall()]
        groups = [g for g in groups if g not in (caller, ALL)]
        # the groups' bodies in one statement, answered in the groups' own order (None where the caller may not see one)
        vis = {str(i): b for i, b in c.execute("SELECT id, body FROM node WHERE id = ANY (%s::uuid[]) AND core_may_see(id)",
                                                (groups,)).fetchall()} if groups else {}
        named = [{"id": g, "body": vis.get(g)} for g in groups]
        me = c.execute("SELECT body, rev FROM node WHERE id = %s AND core_may_see(id)", (caller,)).fetchone()
        # own space: what the caller holds directly (a see or change grant) first, then what its own groups hold, 100 in all;
        # a node visible only through "all" (public files, the panel shell's 229 nodes) is not "own" and no longer pushes it out
        space = []
        if want:
            c.execute("SET LOCAL jit = off")   # the walls push the cost Postgres expects past jit_above_cost: JIT compiling was ~870 of ~950 ms (the stand)
            space = [dict({"id": str(i), "body": b}, **({"ended": True} if e else {}))
                     for i, b, _, e in c.execute(SPACE, {"me": caller, "h": [caller] + groups, "gone": gone}).fetchall()]
    # elevated: this request's own step-up (elevated_for, step 72), a read-only sign that a step-up took, with no write to try it
    return {"caller": caller, "node": {"body": me[0], "rev": me[1]} if me else None, "groups": named, "space": space,
            "elevated": elevated_for(caller)}


def count(caller, q):
    n = U(q.get("node", [None])[0], "node"); k = kind_of(q.get("kind", [None])[0]); d = q.get("dir", ["in"])[0]
    if d not in ("in", "out"): raise Fail(400, "dir is in or out")
    gone = _flag(q, "ended")                                           # ended=1: links to ended nodes counted too
    with tx(caller) as c:
        if not c.execute(SEE, (n,)).fetchone()[0]: raise Fail(404, "not found", id=n)
        # the other sides checked in one core_may_see_any call (core_may_see's condition on each id, the caller side worked out once), not
        # core_may_see once per link (27 Nov: ~9,900 links counted in 5.1 s on a live deployment); JIT off as in whoami
        c.execute("SET LOCAL jit = off")
        return {"node": n, "kind": KIND_NAMES.get(k, k), "dir": d, "count": c.execute(count_sql(d), {"n": n, "k": k, "gone": gone}).fetchone()[0]}


# /v1/count's statement (corefast.2). dir=out of a see/change grant held by the caller's own side (the caller, a group it is in, "all"):
# a live such link IS core_may_see's witness for its other end, so it counts with no further check, straight from link_pkey; only the
# other links (ended ones, other kinds, dir=in, where the other end is a holder) get core_may_see_any, once for all of them. The same
# count as before (27 Nov x100: 236 ms a call for a 10k-grant owner counting its own change grants, 16 buffers per link).
COUNT_SQL = ("SELECT count(*) FROM link l WHERE l.{b} = %(n)s AND l.kind = %(k)s AND (%(gone)s OR core_ended_at(l.{a}) IS NULL)"
             " AND ({fast} OR l.{a} = ANY ((SELECT core_may_see_any(ARRAY("
             "SELECT x.{a} FROM link x WHERE x.{b} = %(n)s AND x.kind = %(k)s AND NOT {fastx})))::uuid[]))")
COUNT_FAST = "({t}.kind BETWEEN 2 AND 3 AND ({t}.until IS NULL OR {t}.until > now()) AND {t}.src = ANY ((SELECT core_groups())::uuid[]))"


def count_sql(d):
    if d == "in": return COUNT_SQL.format(a="src", b="dst", fast="false", fastx="false")
    return COUNT_SQL.format(a="dst", b="src", fast=COUNT_FAST.format(t="l"), fastx=COUNT_FAST.format(t="x"))


# corefast.1 (27 Nov 2026): a node read as "all" (the shell's files, the pages a declaration names) is kept in this process
# and dropped when the change listener names the node, or names "all" (a grant from everyone moved), or names "any" (a lost or
# overfull tick, a reconnect). Each shell file cost three pooled transactions per request before (settings, shell map, operator_wrote,
# bytes), on a 10-connection pool: brain-shim.js 215 ms -> 2.8 s under load. With the listener down nothing is read from here.
# A read that a change named while it was in flight is answered but not kept, so nothing older than the listener's tick is ever kept.
_PUB, _PUB_LK, _PUB_FLIGHT, _PUB_SIZE, PUB_MAX_BYTES = {}, threading.Lock(), {}, [0], 64 << 20  # type: ignore[var-annotated]
PUB_TTL_S = 60.0   # a grant's until passes with no write: an entry lives at most this long (as op_writer's answers do)
PUB_COUNTS = {"hits": 0, "reads": 0, "drops": 0}


def _pub_drop(nodes):
    if nodes is None or ALL in nodes: _DECL[1] = 0.0               # a landing on "all" names "all": the declarations are read again
    with _PUB_LK:
        if nodes is None or ALL in nodes:
            _PUB.clear(); _PUB_SIZE[0] = 0; fl = [f for v in _PUB_FLIGHT.values() for f in v]
        else:
            fl = []
            for n in nodes:
                v = _PUB.pop(n, None)
                if v: _PUB_SIZE[0] -= len(v[0][2] or "")
                fl += _PUB_FLIGHT.get(n, [])
        for f in fl: f[0] = False
        PUB_COUNTS["drops"] += 1


def pub_node(nid):
    """(may "all" see it, its writer, its body when seen) for a node read as "all"; from the process when the listener keeps it true"""
    nid = str(nid)
    L = listen.ensure(listen.dsn()); L.subscribe_nodes(_pub_drop)
    live = L.up
    f = [live]
    with _PUB_LK:
        hit = _PUB.get(nid) if live else None
        if hit and time.monotonic() - hit[1] < PUB_TTL_S: PUB_COUNTS["hits"] += 1; return hit[0]
        if live: _PUB_FLIGHT.setdefault(nid, []).append(f)
    try:
        with tx(ALL) as c:
            r = c.execute("SELECT core_may_see(id) AND core_ended_at(id) IS NULL, by, body FROM node WHERE id = %s", (nid,)).fetchone()   # PS2 (C16)
    finally:
        with _PUB_LK:
            if live:
                fs = _PUB_FLIGHT.get(nid, [])
                if f in fs: fs.remove(f)
                if not fs: _PUB_FLIGHT.pop(nid, None)
    v = (bool(r and r[0]), r[1] if r else None, r[2] if r and r[0] else None)
    PUB_COUNTS["reads"] += 1
    with _PUB_LK:
        old = _PUB.pop(nid, None)
        if old: _PUB_SIZE[0] -= len(old[0][2] or "")
        if f[0] and L.up and _PUB_SIZE[0] + len(v[2] or "") <= PUB_MAX_BYTES:
            _PUB[nid] = (v, time.monotonic()); _PUB_SIZE[0] += len(v[2] or "")
    return v


def get_bytes(caller, nid):
    """the node's stored bytes: bytes live in the body for now (no file store). A body that is a JSON object with
    content and content_type is served as that; any other body is served as text/plain. A body's own `csp` is sent as a SECOND
    Content-Security-Policy header next to the fixed sandbox one: browsers enforce both, so a node can only narrow, never widen."""
    if caller is None:                               # read as "all": the process's copy, kept true by the change listener
        seen, _, body = pub_node(nid); r = (body,) if seen else None
    else:
        with tx(caller) as c:
            r = c.execute("SELECT body FROM node WHERE id = %s AND core_may_see(id)", (nid,)).fetchone()
    if not r: raise Fail(404, "not found", id=nid)
    try:
        d = json.loads(r[0])
        if isinstance(d, dict) and isinstance(d.get("content"), str):
            csp = d.get("csp") if isinstance(d.get("csp"), str) and "\n" not in d["csp"] and "\r" not in d["csp"] else None
            raw = base64.b64decode(d["content"]) if d.get("encoding") == "base64" else d["content"].encode()
            return d.get("content_type") or "text/plain; charset=utf-8", raw, csp
    except ValueError: pass
    return "text/plain; charset=utf-8", r[0].encode(), None


BYTES_INLINE = ("image/png", "image/jpeg", "image/webp", "image/gif")   # a session read shows only these inline (v_get_bytes)


# (schema step 54): what brain-api serves and how a new account starts are read only from the declarations a Setup landed on "all"
# carries (core_declarations(), core/sql/64-declarations.sql), never from a node a package wrote at a fixed key. Nothing declared: every
# served path 404s, a new account gets nothing, no sensor is forwarded (fails closed). Kept in this process DECL_TTL_S at most, and
# dropped when the change listener names "all" (a landing there) or anything (a lost tick).
DECL_TTL_S = 5.0
_DECL = [{}, 0.0]
SETTING_TTL_S = 5.0
WRITE_CLASSES = ("automation", "task", "elevated", "connector", "open", "plain")   # session_class's answers; core_write_enforce_off's list
_SETTINGS = [{}, 0.0, {}]   # in effect, read at, the defaults


def declared():
    """{key: value} of every declaration landed on "all" (core_declarations()); {} on a database before step 54"""
    if time.monotonic() - _DECL[1] < DECL_TTL_S: return _DECL[0]
    try:
        with tx(ALL) as c:
            if not c.execute("SELECT to_regprocedure('core_declarations()') IS NOT NULL").fetchone()[0]: d = {}
            else: d = {k: v for k, v in c.execute("SELECT key, value FROM core_declarations()").fetchall()}
    except psycopg.Error as exc: raise Fail(503, "busy, retry") from exc
    _DECL[0], _DECL[1] = d, time.monotonic()
    return d


def core_settings(defaults=False):
    """{key: value} of every core setting (core_settings(); step 54): the value an operator set, or its default (code,
    core_setting_defaults()) when none is set. Changed only by the operator through core_setting_set (POST /v1/setting), in effect
    within SETTING_TTL_S; {} before step 54. defaults: the coded defaults"""
    if time.monotonic() - _SETTINGS[1] >= SETTING_TTL_S:
        try:
            with tx(ALL) as c:
                has = c.execute("SELECT to_regprocedure('core_settings()') IS NOT NULL").fetchone()[0]
                rows = c.execute("SELECT key, coalesce(value, fallback), fallback FROM core_settings()").fetchall() if has else []
        except psycopg.Error as exc: raise Fail(503, "busy, retry") from exc
        _SETTINGS[0], _SETTINGS[2], _SETTINGS[1] = ({k: v for k, v, _ in rows if v is not None}, {k: d for k, _, d in rows if d is not None},
                                                    time.monotonic())
    return _SETTINGS[2] if defaults else _SETTINGS[0]


BROKER_IDENTITY_ENV = os.environ.get("BRAIN_BROKER_IDENTITY") or None   # chart 0.2.26 (broker.identity): the deploy's broker


def core_setting(key):
    """one core setting (worker_on, broker_identity, own_hosts, operator_email, write_rules_enforce), its default when unset; None when there is none.
    broker_identity unset: the deploy's (BRAIN_BROKER_IDENTITY, as before step 54); the setting stays the override, and every reader
    still checks it with core_broker_ok (Deliver DoD A1, 9 Dec 2026: no roll needs a hand-set setting after it)"""
    v = core_settings().get(key)
    if key == "broker_identity" and v is None: return BROKER_IDENTITY_ENV
    return v


def seed():
    """the web entry points brain-api serves, from the declarations: shell {path: id} (web.shell),
    paths {path: id} (web.path:<path>), routes {"METHOD path": entry} (web.route:<METHOD path>); a missing one reads as None or {}"""
    d = declared()
    sh = d.get("web.shell")
    return {"shell": sh if isinstance(sh, dict) else None,
            "paths": {k[9:]: v for k, v in d.items() if k.startswith("web.path:") and isinstance(v, str)},
            "routes": {k[10:]: v for k, v in d.items() if k.startswith("web.route:") and isinstance(v, dict)}}


def web_route(method, path, caller=None, body=None, token=None):
    """G3: a webapp /api/* call answered from its declaration (web.route:<METHOD path>, landed on "all"), never from code here.
    An entry is {answer: a fixed {status, body}}; `signed_out` is the answer with no caller, else 404.: nothing declared runs;
    an entry with anything else, a {script} included, is 404 (the landing refuses one already). -> (status, json-able body)"""
    e = (seed().get("routes") or {}).get("%s %s" % (method, path))
    if not isinstance(e, dict): return 404, {"error": "no such path"}
    if not caller:
        a = e.get("signed_out")
        return (a.get("status", 200), a.get("body")) if isinstance(a, dict) else (404, {"error": "no such path"})
    if isinstance(e.get("answer"), dict): return e["answer"].get("status", 200), e["answer"].get("body")
    return 404, {"error": "no such path"}          # no entry runs code (a {script} entry is 404)



def local_path(v):
    """STAND ONLY (dev sign-in): a redirect target on this origin only: an absolute path of plain characters, never //host; else /"""
    return v if isinstance(v, str) and re.fullmatch(r"/(?!/)[A-Za-z0-9/_.?=&%-]{0,199}", v) else "/"

SELF_API = ""        # set in main(): brain-api's own main origin, for route scripts (they call it as the caller)
WEBAPP_ORIGIN = ""   # set in main(): the operator's webapp origin (W), "" when it is not running
PANEL_ORIGIN = ""    # set in main(): the panel's origin (H)


SEGMENT = re.compile(r"/[a-z0-9][a-z0-9-]{0,39}")
SEGMENT_QUERY = ("v",)   # the query keys / reads: ?v=<sha256 prefix>, its immutable copy


def one_segment(m, p, query):
    """True for a GET or HEAD of exactly one path segment of lower-case letters, digits and hyphens (1-40, not starting with a
    hyphen) whose query names only what / reads. Reached only after every route and file has answered 404, so nothing served is
    ever shadowed; any such segment, with no list kept here."""
    if m not in ("GET", "HEAD") or not SEGMENT.fullmatch(p): return False
    return all(k in SEGMENT_QUERY for k, _ in parse_qsl(query, keep_blank_values=True))


def web_target(p, full):
    """a public path -> the node id its declaration (web.path:<path>, landed on "all") names, or 404"""
    mp = seed().get("paths") or {}
    nid = mp.get(full) or mp.get(p) or mp.get(p.rstrip("/") + "/index.html")   # full: an exact URL with its query
    if not nid: raise Fail(404, "no such path")
    return U(nid)


HOST = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$")


def web_host(host):
    """a package's web host: the declaration web.host:<host> = {paths: {path: node id}} a setup landed on "all" (hosts go to the app; the core reads no web:host record). None: not declared, or one of the brain's own hosts (the panel's
    origin; the landing refuses own_hosts). Read from declared(): one read every DECL_TTL_S, never a read per unknown name."""
    if not isinstance(host, str) or not HOST.match(host) or len(host) > 253: return None
    if PANEL_ORIGIN and urlparse(PANEL_ORIGIN).hostname == host: return None
    v = declared().get("web.host:" + host)
    if not isinstance(v, dict) or not isinstance(v.get("paths"), dict): return None
    return {"host": host, "paths": v["paths"]}


def by_owner(nid, owner):
    """True when node nid's current revision was written by the host's owner, or by a holder of change on / member of it (a group
    owner); read as "all", so a node not shared with everyone is never served"""
    with tx(ALL) as c:
        r = c.execute("SELECT by FROM node WHERE id = %s AND core_may_see(id) AND core_ended_at(id) IS NULL", (nid,)).fetchone()   # PS2 (C16)
    if not r: raise Fail(404, "no such path")
    return str(r[0]) == owner or writer_kept(str(r[0]), owner)   # C16, O2


def host_target(h, p, full):
    """a path on a declared host -> the node its map names (the full path, the path, then <path>/index.html), else 404. Every id
    in the map is held by the setup that declared the host (the landing checked it)"""
    for t in (full, p, p.rstrip("/") + "/index.html"):
        nid = h["paths"].get(t)
        if isinstance(nid, str): return U(nid)
    raise Fail(404, "no such path")


def host_bytes(nid):
    """a declared host's node, read as "all" (only what is shared with everyone): -> (content type, bytes, csp, etag), the etag
    "<id>.<rev>" of the bytes served (public.v1); 404 when it is not shared or has ended"""
    with tx(ALL) as c:
        r = c.execute("SELECT body, rev FROM node WHERE id = %s AND core_may_see(id) AND core_ended_at(id) IS NULL", (nid,)).fetchone()   # PS2 (C16)
    if not r: raise Fail(404, "no such path")
    etag = '"%s.%s"' % (nid, r[1])
    try:
        d = json.loads(r[0])
        if isinstance(d, dict) and isinstance(d.get("content"), str):
            csp = d.get("csp") if isinstance(d.get("csp"), str) and "\n" not in d["csp"] and "\r" not in d["csp"] else None
            raw = base64.b64decode(d["content"]) if d.get("encoding") == "base64" else d["content"].encode()
            return d.get("content_type") or "text/plain; charset=utf-8", raw, csp, etag
    except ValueError: pass
    return "text/plain; charset=utf-8", r[0].encode(), None, etag


_SEALED: dict = {}   # caller -> True (for good: a self-held identity's own node is never edited) or the time a "no" was read (kept 30 s)


def sealed_identity(nid):
    """True when nid is a sealed automation's self-held identity (worker.sealed): its own node, made by itself and still its first
    revision, {kind: Identity, sealed: true}. Only the worker acts as it; a signed token naming it is refused."""
    nid = str(nid); hit = _SEALED.get(nid)
    if hit is True: return True
    if hit and time.monotonic() - hit < 30: return False
    try:
        with tx(nid) as c:
            r = c.execute("SELECT body FROM node WHERE id = %s AND by = id AND rev = 1", (nid,)).fetchone()
    except psycopg.Error as exc:
        raise Fail(503, "busy, retry") from exc                         # never cached, never "not sealed"
    ans = False
    if r:
        try: b = json.loads(r[0]); ans = isinstance(b, dict) and b.get("kind") == "Identity" and b.get("sealed") is True
        except ValueError: ans = False
    if len(_SEALED) > 10000: _SEALED.clear()
    _SEALED[nid] = True if ans else time.monotonic(); return ans


_WORKER: list = []   # W3: the worker's identity (core_worker()), kept for good once read: it is the operator's seed key core:worker and never moves


def worker_identity():
    """W3: the worker's identity (core_worker()), or None on a brain without one (step 42 before core_worker_ensure ran: nothing is
    refused, and the read runs again on the next signed request). Only brain-api's own worker acts as it, in this process
    (worker.act calls write directly); a signed statement naming it is refused, as a sealed identity's is."""
    if _WORKER: return _WORKER[0]
    try:
        with tx("") as c:                                   # no caller: core_worker() is its owner's read
            w = c.execute("SELECT CASE WHEN to_regprocedure('core_worker()') IS NULL THEN NULL ELSE core_worker() END").fetchone()[0]
    except psycopg.Error as exc:
        raise Fail(503, "busy, retry") from exc                         # never cached, never "not the worker"
    if w is None: return None
    _WORKER.append(str(w)); return _WORKER[0]


def joined_into(caller, nid):
    """how many links of kind 1 point at nid, read as caller (the walls show them to a holder of change on nid): worker.sealed"""
    with tx(caller) as c:
        return c.execute("SELECT count(*) FROM link WHERE dst = %s AND kind = 1", (nid,)).fetchone()[0]


_OPW: dict = {}   # writer -> (answer, when): op_writer's answers, kept 60 s


def op_writer(by):
    """True when `by` is a member of the operator's group at any depth (operator rights are that group's, never one id's, and
    change on the group node is not membership). Inside an automation's step (the worker's thread, core.cause set) no writer is the
    operator, as core_is_operator answers there: an automation gets no operator rights through what it reads"""
    if getattr(worker.LOCAL, "cause", None): return False
    return op_member(by)


def op_member(by):
    """True when `by` is a member of the operator's group at any depth, for any caller (in a step too): "who wrote this record",
    e.g. the operator's Limits record (limits.py), not "does this caller get operator rights" (that is op_writer)"""
    if by is None: return False
    by = str(by); hit = _OPW.get(by)
    if hit and time.monotonic() - hit[1] < 60: return hit[0]
    try:
        with tx(ALL) as c: ans = c.execute("SELECT core_operator_member(%s::uuid)", (by,)).fetchone()[0] is True
    except psycopg.Error as exc:
        # a failed read is not an answer: never cached, never "not the operator" (a 60 s "not seeded" outage per pod, 23 Nov ~19:5xZ)
        raise Fail(503, "busy, retry") from exc
    if len(_OPW) > 10000: _OPW.clear()
    _OPW[by] = (ans, time.monotonic()); return ans


_HELD: dict = {}   # writer -> (answer, until): self_held's answers. a node that is not a self-held identity is kept for good (an identity is rev 1
             # by itself, and a revision only grows); an identity's automation is read again after 10 s


def self_held(w):
    """True when w is the self-held identity of a current sealed automation (automation.v1 items 12 and 14): its own node, written
    by itself at rev 1, {kind: Identity, sealed: true, automation}, w = the operator's automation-identity:<automation> key, and
    that automation is `in` worker:automations, its current revision the operator's, valid, sealed, run_as w. The same check as
    worker.self_held, read here without the worker's list."""
    if not isinstance(w, str) or not automations.UUID.match(w): return False
    hit = _HELD.get(w)
    if hit and time.monotonic() < hit[1]: return hit[0]
    try:
        n = _row(w, w)                                   # read as itself (a plain row: get_node calls vouches, so never here)
        b = n[0] if n else {}
        aid = b.get("automation")
        if not (n and n[2] == w and n[1] == 1 and b.get("kind") == "Identity" and b.get("sealed") is True
                and isinstance(aid, str) and automations.UUID.match(aid)):
            return _held(w, False, float("inf") if n else 10)
        with tx(ALL) as c:
            op = c.execute("SELECT CASE WHEN to_regprocedure('core_operator()') IS NULL THEN NULL ELSE core_operator() END").fetchone()[0]
        ans = False
        if op is not None and worker.identity_of(str(op), aid) == w:
            op = str(op)
            a = _row(op, aid)
            ab = a[0] if a else {}
            coll = seedkeys.key_id(op, "worker:automations")
            if (a and ab.get("kind") == "Automation" and op_writer(a[2]) and not automations.check_automation(ab)
                    and automations.is_sealed(ab) and ab.get("run_as") == w):
                up = reads.walk(op, {"node": [aid], "kind": ["in"], "dir": ["out"], "depth": ["1"], "lim": ["500"]})
                ans = any(r.get("id") == coll for r in up.get("results", []))
        return _held(w, ans, 10)
    except psycopg.Error as exc:
        raise Fail(503, "busy, retry") from exc                   # a failed read is not an answer: never kept


def _row(caller, nid):
    """(body object, rev, by) of a node the caller may see, else None"""
    with tx(caller) as c:
        r = c.execute("SELECT body, rev, by FROM node WHERE id = %s AND core_may_see(id)", (nid,)).fetchone()
    if not r: return None
    try: b = json.loads(r[0])
    except (ValueError, TypeError): b = None
    return (b if isinstance(b, dict) else {}, r[1], str(r[2]))


def _held(w, ans, ttl):
    if len(_HELD) > 10000: _HELD.clear()
    _HELD[w] = (ans, time.monotonic() + ttl); return ans


def vouches(by):
    """THE writer check for content the operator stands behind at its current revision (`vouched` in node answers): the
    operator (op_writer), or the self-held identity of a current sealed automation, which writes only copies its snapshot made
    of what the operator handed it (the hand-over of automation.v1 item 17). Settings, routes and hosts stay op_writer's alone;
    a Type is read through op_wrote, the exact writer."""
    return op_writer(by) or self_held(None if by is None else str(by))


def op_wrote(by):
    """THE writer check for a Type at the operator's seed key type:<name>: its current revision was written by core_operator()
    itself (seedkeys.OPERATOR, read from the database at start), the identity Types are written as. Another member of the
    operator's group, or a sealed automation's self-held identity, vouches for content but writes no Type the core follows
    (an everyday member's session must not author what the worker's rulebook, a Request's
    answer, an order or the owner mark obey). Inside a step it is False, as op_writer is."""
    return by is not None and str(by) == str(seedkeys.OPERATOR) and op_writer(by)


def wrote_as(nid, grp):
    """True when node nid's current revision was written by a holder of change on group grp or a member of it. Both are read as
    the writer itself, the one view the walls give of anyone's rights and memberships (closure_see: own rows)."""
    with tx(ALL) as c:
        r = c.execute("SELECT by FROM node WHERE id = %s AND core_may_see(id)", (nid,)).fetchone()
    if not r: raise Fail(404, "no such path")
    return holds(str(r[0]), grp)


def holds(by, grp):
    """True when `by` holds change on group grp or is a member of it, read as `by` itself (closure_see: own rows)"""
    with tx(by) as c:
        return c.execute("SELECT 1 FROM node WHERE id = %s AND core_may_change(id) UNION ALL "
                         "SELECT 1 FROM closure WHERE kind = 1 AND node = %s AND anc = %s", (grp, by, grp)).fetchone() is not None


def writer_kept(by, grp):
    """the check above, its end aside: the public read's writer check (by_owner) only. One function call as `by` and
    nothing read through the walls, which are empty once `by` has ended (C16, O2)"""
    with tx(by) as c:
        return c.execute("SELECT core_writer_kept(%s::uuid)", (grp,)).fetchone()[0] is True


def no_limited(what):
    """claim and done write through flow's own transaction, outside write()'s budget: never an open person's. One refusal for both
    doors: H.v_claim and H.v_done, and the generic tools claim and done"""
    if getattr(AGENT, "limited", None): raise Fail(403, "an open person account may not %s queue items" % what)


# ---- HTTP ----------------------------------------------------------------------------------------------------------------
class H(BaseHTTPRequestHandler):
    server_version = "brain-api/0.1"
    sys_version = ""

    def log_message(s, fmt, *a): pass   # the request line carries paths and queries; obs.py writes one JSON line per call instead

    # a text answer over GZIP_MIN bytes goes gzip-compressed to a client that accepts gzip (a 1 MB node read is ~170 kB on the
    # wire); images, fonts and other already-compressed types go as they are
    GZIP_MIN, GZIP_TYPES = 8192, re.compile(r"(application/(json|javascript|xml)|text/|image/svg\+xml)", re.I)

    def gzip_ok(s, status, ctype, n):
        if n < s.GZIP_MIN or status in (204, 304) or not s.GZIP_TYPES.match(ctype or ""): return False
        for part in (s.headers.get("Accept-Encoding") or "").lower().split(","):
            tok, _, q = part.strip().partition(";")
            if tok.strip() in ("gzip", "*"):
                q = q.strip()
                try: return not q.startswith("q=") or float(q[2:]) > 0
                except ValueError: return False
        return False

    def send(s, status, obj=None, ctype="application/json", raw=None, headers=()):
        b = raw if raw is not None else json.dumps(obj, default=str).encode()
        z = s.gzip_ok(status, ctype, len(b))
        if z: b = gzip.compress(b, compresslevel=5, mtime=0)
        s.send_response(status)
        if getattr(s, "_rid", None): s.send_header("X-Request-Id", s._rid)
        if status != 304: s.send_header("Content-Type", ctype); s.send_header("Content-Length", str(len(b)))   # a 304 has no body to describe
        if z and not any(k.lower() == "vary" for k, _ in headers): s.send_header("Content-Encoding", "gzip"); s.send_header("Vary", "Accept-Encoding")
        elif z: s.send_header("Content-Encoding", "gzip")
        # no-store unless the caller names its own Cache-Control (immutable /_next/static/ files): two Cache-Control headers
        # are read as one list, and its no-store wins, so those files were fetched again on every load
        s.send_header("X-Content-Type-Options", "nosniff")
        t0 = getattr(s, "_t0", None)   # the request's time in this process up to its answer (nothing more named)
        if t0 is not None:
            wanted = status < 400 and getattr(AGENT, "signed", False) is True and getattr(s, "headers", None) is not None and timing_wanted(s.headers)
            more = (stmt_timing() + ", " + db_timing()).strip(", ") if wanted else ""
            s.send_header("Server-Timing", "app;dur=%.1f" % ((time.monotonic() - t0) * 1000) + (", " + more if more else ""))
            if wanted: s.send_header("Preference-Applied", TIMING_PREF)
        if not any(k.lower() == "cache-control" for k, _ in headers): s.send_header("Cache-Control", "no-store")
        for k, v in headers: s.send_header(k, v)
        s.end_headers(); s.wfile.write(b)
        s._status = status                     # only once the answer went out; a client gone before that is "dropped" (obs.py)

    def caller(s, required=True, session=False, connector=False):
        AGENT.seen = {}                                  # person_state: each person's erase receipt and end read once while deciding
        try:
            h = s.headers.get("Authorization", "")
            if connector and h.startswith("Bearer vxa."):
                # connector: /mcp only, a token from the MCP connector's sign-in (mcpauth.py), its person still admitted; the agent claim
                # "connector" (the same refusals as a browser session)
                me = mcpauth.bearer_caller(h[7:].strip())
                if not me: raise Fail(401, "the connector token is not valid, expired or no longer admitted")
                AGENT.cred = ("c", mcpauth.claims(h[7:].strip()))   # the test-account doors tell an owner's token from a test token
                not_ended(me); s._agent = AGENT.v = mcpauth.AGENT; AGENT.signed = True; return me
            if not h.startswith("Bearer "):
                # session: a /v1 door whose auth is "required", and no Authorization header at all: the Google sign-in cookie (signin.py),
                # with the agent claim "browser" (no vouch, no limits, releases or caps, nothing landed on "all")
                me = signin.session_caller(s) if session and not h else None
                if me:
                    AGENT.cred = ("s", signin.unseal(signin.CFG["k_session"], signin.cookies(s).get(signin.CFG["session_cookie"]) or ""))   #
                    not_ended(me); s._agent = AGENT.v = signin.AGENT
                    AGENT.elevated = me if signin.elevated(AGENT.cred[1], me) else None   # step 72: a stepped-up session only
                    AGENT.signed = True
                    return me
                if required: raise Fail(401, "no signed statement of who is calling")
                return None
            c, why = testsigner.check(PUB, h[7:].strip())
            if not c: raise Fail(401, "the signed statement is refused: " + why if why else "the signed statement is forged, malformed or expired")
            if sealed_identity(c): raise Fail(401, "a sealed automation's identity signs nothing: only the worker acts as it")
            if str(c) == worker_identity(): raise Fail(401, "the worker's identity signs nothing: only brain-api's own worker acts as it")   # W3
            not_ended(not_erased(c))
            s._agent = testsigner.agent_of(h[7:].strip()); AGENT.v = s._agent
            if s._agent == TASK_AGENT:                  # step 23: a task never runs unbounded
                AGENT.bound = task_bound(h[7:].strip())
                if not AGENT.bound: raise Fail(401, "a task token carries no valid bound")
                if not bounded_core(): raise Fail(503, "this brain's core cannot bound a task yet (schema step 23)")
            AGENT.signed = True                         # statement timing: answered only to a caller signed in here (stmt_timing)
            return c
        finally: AGENT.seen = None

    def jbody(s):
        cl = s.headers.get("Content-Length") or "0"
        if not re.fullmatch(r"[0-9]{1,12}", cl): s.close_connection = True; raise Fail(400, "Content-Length is digits")
        n, cap = int(cl), (signin.CFG or {}).get("open_body", BODY_MAX) if getattr(AGENT, "limited", None) else BODY_MAX
        if n > cap: s.close_connection = True; raise Fail(413, "the request body is over %d bytes" % cap)
        if not n: return {}
        try: b = json.loads(s.rfile.read(n))
        except ValueError as exc: raise Fail(400, "body is not JSON") from exc
        if not isinstance(b, dict): raise Fail(400, "the request body is a JSON object")
        return b

    def do_GET(s): s.held("GET")
    def do_POST(s): s.held("POST")
    def do_PUT(s): s.held("PUT")
    def do_DELETE(s): s.held("DELETE")

    def held(s, m):
        """term-exit: the request is counted while route() answers it, on every origin (C and W have their own route), so a roll does
        not cut it. A held MCP stream is not: its thread returns at the handover to the stream hub"""
        REQS.add(s)
        try: s.route(m)
        finally: REQS.discard(s)

    def send_error(s, code, message=None, explain=None):
        """http.server's own refusals (unknown method 501, URL too long 414, bad request line 400) in the usual JSON shape"""
        s.close_connection = True
        try: s.send(code, {"error": {501: "method not allowed", 414: "the URL is too long"}.get(code, "bad request")})
        except Exception: pass

    def do_OPTIONS(s):
        """CORS preflight for the lifted webapp's /api/* calls only (its sandboxed page has origin null; next-auth sends Content-Type)"""
        if not urlparse(s.path).path.startswith("/api/"): return s.send(404, {"error": "no such path"})
        s.send(204, raw=b"", headers=[("Access-Control-Allow-Origin", "*"), ("Access-Control-Allow-Methods", "GET, POST"),
                                     ("Access-Control-Allow-Headers", "Content-Type")])

    def route(s, m):
        """every request on this origin: counted per call name and logged as one JSON line (obs.py)"""
        s._rid, s._status, t0 = obs.new_rid(), 0, time.monotonic(); s._agent = None; AGENT.v = None; AGENT.bound = None; AGENT.limited = None; AGENT.cred = None; AGENT.elevated = None; AGENT.klass = None
        AGENT.t0 = s._t0 = t0                            # C3b: the request's one bound runs from here (left(), Slot)
        AGENT.tool = None                                # a tools/call names its tool on the obs line
        AGENT.session = None; AGENT.roles = ()           # step 56: the tool session (its lease stamps the cause), the caller's roles (inbox)
        AGENT.db = [0.0, 0]                              # its database time and transactions (db_time), on its obs line
        AGENT.stmts = {}; AGENT.signed = False           # statement timing: its statements by name (stmt_time), and whether caller() signed it in
        AGENT.timed = {} if getattr(s, "headers", None) is not None and timing_wanted(s.headers) else None   # step 91: db_timed
        try: s._route(m)
        finally:
            obs.record(obs.call_name(m, urlparse(s.path).path), s._status, (time.monotonic() - t0) * 1000, s._rid, AGENT.db,
                       getattr(AGENT, "tool", None))
            AGENT.db = None; AGENT.tool = None; AGENT.stmts = None; AGENT.signed = False; AGENT.timed = None

    def _route(s, m):
        """the served doors come from ONE table each (ROUTES, then V1 under /v1, then ROOT); nothing is dispatched past them"""
        try:
            u = urlparse(s.path); p = u.path; q = parse_qs(u.query)
            if "\x00" in unquote(s.path): raise Fail(400, "a NUL character is not allowed")
            r = pick(ROUTES, m, p)
            if r: return getattr(s, r.run)(m, p, q)
            v = re.match(r"^/(v\d+)(/.*)?$", p)
            if not v: return getattr(s, ROOT.run)(m, p, q)
            if v.group(1) != VERSION: raise Fail(400, "this brain speaks %s; a caller built for %s is refused" % (VERSION, v.group(1)))
            parts = [x for x in (v.group(2) or "/").split("/") if x]
            call = parts[0] if parts else ""
            d = door(m, call, parts, ("none", "optional"))
            if d: return getattr(s, d.run)(m, parts, q, None)
            d = door(m, call, parts, ("required", "connector", "session"))
            name = d.name if d else call
            if name in NOT_BUILT:
                spike, why = NOT_BUILT[name]
                return s.send(501, {"error": "not built", "call": name, "planned": spike, "why": why})
            if d and d.auth == "session" and not s.own_site():   # "session": the sign-in cookie from this site itself, checked before any credential is read
                raise Fail(403, "this door reads the sign-in cookie from this site only: its Origin, Sec-Fetch-Site same-origin, "
                                "no Authorization header")
            me = s.caller(session=True, connector=bool(d) and d.auth == "connector")   # "connector": also the MCP connector's token
            if d: return getattr(s, d.run)(m, parts, q, me)
            raise Fail(404, "no such call")
        except Fail as f:
            s.send(f.status, dict({"error": f.msg}, **f.extra))
        except Exception:
            traceback.print_exc(); s.send(500, {"error": "server error"})

    # ---- the doors under /v1 (rows of V1): (m, parts, q, me); me is None for a door that needs no token
    def at_healthz(s, m, p, q): return s.send(200, {"ok": True, "version": VERSION, "build": os.environ.get("BRAIN_BUILD", "")})   # deploy probe: the process is up
    def at_readyz(s, m, p, q): return s.send(*readyz())                                 # deploy probe: database reachable, schema as expected
    def at_ops(s, m, p, q): return obs.serve(s)   # operator only; anyone else 404 (obs.py)
    def at_api(s, m, p, q):                        # the lifted webapp's own API paths: declared routes (web:routes, G3)
        r = web_route(m, p)                          # no caller on this origin: the sandboxed page sends no cookie or token
        return s.send(r[0], r[1], headers=[("Access-Control-Allow-Origin", "*")])
    def auth(s, m, p, q):                          # Google sign-in; off: as before. A connector's state (vxm_) is the MCP sign-in; a broker state (vxc_) a connection consent
        if mcpauth.CFG and p == "/api/auth/callback/google" and mcpauth.is_mine(q): return mcpauth.callback(s, q)
        if connections.CFG and p == "/api/auth/callback/google" and connections.is_connect(q): return connections.callback(s, q)
        if p == own_keys.CALLBACK: return own_keys.callback(s, q) if connections.CFG and signin.CFG else s.at_api(m, p, q)   # a person's own OAuth app's return
        if signin.CFG and m == "POST" and p in ("/api/auth/delete", "/api/auth/delete/cancel"):
            # The normal parser drops empty values. Only an absent expectation
            # is a legacy request. Reject duplicates even when one is blank.
            expected = parse_qs(urlparse(s.path).query, keep_blank_values=True).get("expect")
            if expected is not None:
                q = dict(q, expect=expected)
        return signin.answer(s, m, p, q) if signin.CFG else s.at_api(m, p, q)
    def auth_added(s, m, p, q):                    # the sign-in paths of a provider the operator added (signin.added_path); none: the declared-route door, as any path
        return signin.answer(s, m, p, q) if signin.added_path(p) else s.at_api(m, p, q)
    def pair(s, m, p, q):                          # sign in with a code (signin.pair_answer); off: as before (the static front end, or the declared-route door)
        if signin.CFG: return signin.pair_answer(s, m, p, q)
        return s.shell(m, p, q) if p.startswith("/panel/") else s.at_api(m, p, q)
    def own_page(s, m, p, q): return own_keys.page(s, m, p, q) if "scope" in q or (connections.CFG and signin.CFG) else s.shell(m, p, q)   # a key the person adds; off: as before
    def oauth(s, m, p, q): return mcpauth.answer(s, m, p, q) if mcpauth.CFG else s.at_api(m, p, q)
    def oauth_root(s, m, p, q): return mcpauth.well_known(s, m, p, q) if mcpauth.CFG else s.at_root(m, p, q)   # off: as before (the path map)   # the MCP connector's OAuth; off: as before
    def connect(s, m, p, q): return connections.answer(s, m, p, q) if connections.CFG else s.at_api(m, p, q)   # the broker; off: as before
    def server_press(s, m, p, q): return connections.press(s, m, p, q) if connections.CFG else s.at_root(m, p, q)   # a declared server press; off: as before
    def at_root(s, m, p, q):
        """root-named public files, then the path map; last, a GET of one bare path segment (one_segment) answers what / answers"""
        try: return s.root_answer(m, p, q, s.path)
        except Fail as f:
            qs = urlparse(s.path).query
            if f.status != 404 or not one_segment(m, p, qs): raise
        return s.root_answer(m, "/", q, "/?" + qs if qs else "/")
    def root_answer(s, m, p, q, full): return s.shell(m, p, q, root=True) if p in s.shell_map() else s.by_path(p, full)

    def own_site(s):
        """a door whose auth is "session" (POST /v1/tool): no Authorization header at all (refused, not read as a bearer), Sec-Fetch-Site
        exactly same-origin (v_get_bytes's own read; absent or "none" is refused), and, with sign-in on, this site's own Origin
        (signin.same_site_write, the check signin.session_caller runs on every cookie write). No sign-in: no cookie, 401 after."""
        return (s.headers.get("Authorization") is None and s.headers.get("Sec-Fetch-Site") == "same-origin"
                and (not signin.CFG or signin.same_site_write(signin.CFG, s)))
    def v_health(s, m, parts, q, me): return s.send(200, {"ok": True, "version": VERSION, "operator": seedkeys.OPERATOR})   # step 12: clients derive seed ids from it
    def v_get_bytes(s, m, parts, q, me):
        # No Authorization and Sec-Fetch-Site same-origin (the sign-in cookie is SameSite=Strict too): the signed-in person reads, with the
        # same core_may_see as the node, never wider; no live cookie, or any other site: read as "all", as before.
        own = not s.headers.get("Authorization") and s.headers.get("Sec-Fetch-Site") == "same-origin"
        who = s.caller(required=False, session=own)
        ct, b, csp = get_bytes(who, U(parts[1]))
        # anything served from here runs sandboxed if a browser opens it: no page reaches the frame's origin or token
        hd = [("Content-Security-Policy", "sandbox allow-scripts")] + ([("Content-Security-Policy", csp)] if csp else [])
        if own and who is not None:              # a person's own read: only a raster image is shown inline, scripts never run;
            hd[0] = ("Content-Security-Policy", hd[0][1].split()[0])       # anything else is an attachment, never shown in place
            ct = ct.split(";")[0].strip().lower()                           # review MEDIUM: the canonical type, never the stored string
            if ct not in BYTES_INLINE: ct = "application/octet-stream"; hd.append(("Content-Disposition", "attachment"))
            hd.append(("Cache-Control", "private, no-store"))
        return s.send(200, raw=b, ctype=ct, headers=hd)
    def v_whoami(s, m, parts, q, me):
        result = whoami(me, q)
        result["session_tools"] = sorted(SESSION_WORKERS.get(me, ()))
        return s.send(200, result)
    def no_dry(s, dry):                         # the two doors: a person made over several transactions, or a sealed link, has no dry run
        if dry: raise Fail(400, "dry_run is not for this door: its act spans several transactions, or seals a link")
    def v_test_new(s, m, parts, q, me): a, rid, dry = s.wbody(); s.no_dry(dry); return s.send(201, signin.test_new(a, rid))   # from the owner's own credential
    def v_test_list(s, m, parts, q, me): return s.send(200, signin.test_accounts())
    def v_test_enter(s, m, parts, q, me): a, rid, dry = s.wbody(); s.no_dry(dry); return s.send(200, signin.test_enter(parts[1], rid))
    def v_get_node(s, m, parts, q, me): return s.send(200, get_node(me, U(parts[1]), q))
    def v_get_revision(s, m, seg, q, me):                 # GET /v1/node/<id>/rev/<rev>: door() counts segments, so the third is read here
        if seg[2] != "rev": raise Fail(404, "no such call")
        return s.send(200, get_revision(me, U(seg[1]), seg[3]))
    def v_get_nodes(s, m, parts, q, me): return s.send(200, get_nodes(me, q))
    def wbody(s):
        """a write door's body, less request_id and dry_run (every write door reads both, C3a)"""
        b = s.jbody()
        if not isinstance(b, dict): raise Fail(400, "the body is a JSON object")
        rid, dry = b.pop("request_id", None), b.pop("dry_run", False)
        if not isinstance(dry, bool): raise Fail(400, "dry_run is true or false")
        return b, rid, dry
    def v_put_node(s, m, parts, q, me): b, rid, dry = s.wbody(); return s.send(200 if dry else 201, write(me, [dict(b, op="node")], rid=rid, dry=dry)[0])
    def v_edit_node(s, m, parts, q, me): b, rid, dry = s.wbody(); return s.send(200, write(me, [dict(b, op="edit", id=parts[1])], rid=rid, dry=dry)[0])
    def v_link(s, m, parts, q, me): b, rid, dry = s.wbody(); return s.send(200 if dry else 201, write(me, [dict(b, op="link")], rid=rid, dry=dry)[0])
    def v_unlink(s, m, parts, q, me): b, rid, dry = s.wbody(); return s.send(200, write(me, [dict(b, op="unlink")], rid=rid, dry=dry)[0])
    def v_fact(s, m, parts, q, me): b, rid, dry = s.wbody(); return s.send(200 if dry else 201, write(me, [dict(b, op="fact")], rid=rid, dry=dry)[0])
    def v_batch(s, m, parts, q, me):
        b, rid, dry = s.wbody(); ops = b.get("ops")
        if not isinstance(ops, list) or not ops: raise Fail(400, "batch needs ops: a non-empty list")
        return s.send(200, {"results": write(me, ops, rid=rid, dry=dry)})
    def v_tool(s, m, p, q, me):
        """POST /v1/tool {name, args}: one declared tool run as the signed-in person, through the function tools/call runs (same
        caller, rights, placeholders, existing), no collection and no session; its answer is the result object tools/call answers.
        Only a declared tool offered to this caller; a core call is refused here: it has its own door."""
        b = s.jbody()
        if set(b) - {"name", "args", "attest"}: raise Fail(400, "the body is {name, args, attest?}")
        name, args = b.get("name"), b.get("args", {})
        if not isinstance(name, str) or not name: raise Fail(400, "name: the declared tool to run")
        if not isinstance(args, dict): raise Fail(400, "args is an object")
        if "attest" in b:
            if b["attest"] is not True or "submission" in args or name not in SESSION_WORKERS.get(me, ()):
                raise Fail(400, "session attestation unavailable")
            offer = mcp.declared(me).get(name)
            if not offer or "submission" not in offer[0]["input_schema"].get("required", ()):
                raise Fail(400, "no declared submission input")
            at = int(time.time())
            proof = session_submission(me, offer[0]["id"], args, at)
            args = dict(args, submission=str(at) + "." + proof)
        return s.send(200, mcp.run_tool(me, name, args))
    def v_count(s, m, parts, q, me): return s.send(200, count(me, q))
    def v_put_bytes(s, m, parts, q, me):
        a, rid, dry = s.wbody()
        return s.send(201 if len(parts) == 1 and not dry else 200, doors.put_bytes(me, U(parts[1]) if len(parts) == 2 else None, a, rid, dry))
    def v_search(s, m, parts, q, me): return s.send(200, reads.search(me, q))
    def v_find(s, m, p, q, me): return s.send(200, reads.find(me, q))
    def v_walk(s, m, parts, q, me): return s.send(200, reads.walk(me, q))
    def v_sum(s, m, ps, q, me): return s.send(200, reads.sum_(me, q))
    def v_tally(s, m, ps, q, me): return s.send(200, reads.tally(me, q))
    def v_stream(s, m, parts, q, me): return s.send(200, flow.stream(me, q))
    def v_claim(s, m, parts, q, me):
        no_limited("claim")
        a, rid, dry = s.wbody(); r = flow.claim(me, a, rid, dry); return s.send(200, r) if r else s.send(204, raw=b"", ctype="application/json")
    def v_done(s, m, parts, q, me): no_limited("finish"); a, rid, dry = s.wbody(); return s.send(200, flow.done(me, a, rid, dry))
    def v_vouch(s, m, parts, q, me):           # step 16 (R1): the operator's own hand only; never a worker's or a script's token
        if getattr(s, "_agent", None): raise Fail(403, "a token minted for an agent (%s) may not vouch" % s._agent)
        vb, rid, dry = s.wbody(); n = U(vb.get("node"), "node"); rv = vb.get("rev")
        if isinstance(rv, bool) or not isinstance(rv, int): raise Fail(400, "rev: the revision you read and vouch for (S1)")
        try: out = once(me, lambda c: {"node": n, "rev": c.execute("SELECT core_vouch(%s, %s)", (n, rv)).fetchone()[0], "vouched": True}, rid, dry, vb)
        except psycopg.Error as e: raise db_fail(e, me, [n]) from e
        return s.send(200, out)
    def v_setting(s, m, parts, q, me):         # step 54: a core setting (worker_on, broker_identity); the operator's own hand only
        cred = getattr(AGENT, "cred", None)                           # a sign-in session (the cookie: AGENT.cred "s", set by caller() for a
        own = isinstance(cred, tuple) and len(cred) == 2 and cred[0] == "s" and s._agent == signin.AGENT   # cookie alone) is the person's own
        if getattr(s, "_agent", None) and not own:                    # hand: core_setting_set decides (core_is_operator: a member stepped up);
            vb, rid, dry = s.wbody()                                  # a signed statement's agent claim, "browser" too, is not
            if vb.get("key") == "write_rules_enforce" and s._agent != TASK_AGENT: return s.v_setting_brake(me, vb, rid, dry)
            raise Fail(403, "a token minted for an agent (%s) may not change a core setting" % s._agent)
        vb, rid, dry = s.wbody(); k = vb.get("key")
        if not isinstance(k, str) or "value" not in vb: raise Fail(400, "key and value: a core setting (worker_on, broker_identity) and its value")
        v = json.dumps(vb["value"])
        def put(c):
            if k == "write_rules_enforce":         # write-brake: enforcing open or connector keeps every lift the rows give,
                miss = c.execute("SELECT core_write_missing_lifts(%s::jsonb, %s::text[])", (v, list(own_keys.KINDS))).fetchone()[0]   # per kind
                if miss: raise Fail(409, "enforcing these classes would drop lifts the open fence gives today; missing: " + ", ".join(miss))
            c.execute("SELECT core_setting_set(%s, %s::jsonb)", (k, v)); return {"key": k, "value": vb["value"]}
        try: out = once(me, put, rid, dry, vb)
        except psycopg.Error as e: raise db_fail(e, me, []) from e
        _SETTINGS[1] = 0.0                       # in effect at once in this process; other replicas within SETTING_TTL_S
        return s.send(200, out)
    def v_setting_brake(s, me, vb, rid, dry):
        """the write-rules brake (step 87): a token minted for an agent acting for a member of the operator's
        group (core_write_enforce_off checks it: 403 for anyone else, open persons and connectors included) takes classes OFF
        write_rules_enforce: value is the list wanted, and every class not in it is taken off. It never puts one on: a class in value
        that is not on now stays off (the answer's after says so); that stays the operator's own hand. reason: why, 3-400 characters.
        In effect at once in this process and in the database (link_rights); other replicas' open_guard within SETTING_TTL_S"""
        v, why = vb.get("value"), vb.get("reason")
        if not (isinstance(v, list) and all(isinstance(x, str) for x in v)): raise Fail(400, "value: the list of session classes to keep on")
        if not isinstance(why, str): raise Fail(400, "reason: why the classes go off (3 to 400 characters)")
        off = [x for x in WRITE_CLASSES if x not in v]
        if not off: raise Fail(400, "value keeps every class: nothing to take off")
        try: out = once(me, lambda c: c.execute("SELECT core_write_enforce_off(%s::text[], %s)", (off, why)).fetchone()[0], rid, dry, vb)
        except psycopg.Error as e: raise db_fail(e, me, []) from e
        _SETTINGS[1] = 0.0
        return s.send(200, dict(out, key="write_rules_enforce", effect_s=SETTING_TTL_S))
    def v_setting_get(s, m, parts, q, me):     # step 87: one core setting {key, value, default}, the operator (and its agents) only
        k = q.get("key", [None])[0]
        if not isinstance(k, str) or not k: raise Fail(400, "key: a core setting's name")
        try:
            with tx(me) as c:
                out = c.execute("SELECT core_setting_get(%s)", (k,)).fetchone()[0]
                if k == "write_rules_enforce":     # write-brake: a lift that went after the set shows here
                    out = dict(out, missing=c.execute("SELECT core_write_missing_lifts(%s::jsonb, %s::text[])",
                                                      (json.dumps(out.get("value")), list(own_keys.KINDS))).fetchone()[0])
        except psycopg.Error as e: raise db_fail(e, me, []) from e
        return s.send(200, out)
    def v_who(s, m, parts, q, me):
        """who a Person is, as far as trust goes (UI kinds step 7: a page's trust checks, which read record bodies
        before): {is_operator: the person is the operator (the install's own, core_operator; a member stepped up is a session, not
        a person), in_operator_group: the person is a member of the operator's group (core_operator_member: membership only, never
        a session's elevation; an agent's token acts for its person, so its writes carry that person), email_verified_matches:
        with ?email, whether the newest address a sign-in verified for the person (the verified_email fact, source signin, by the
        operator, on the operator's identity:<person>: signin.verified_email) is that one, null when none was verified or no email
        was asked}. It never answers an address. Any signed-in caller; a task (a bounded session) 403; ?email only the operator (a
        member stepped up: core_is_operator) or the person themself, anyone else 403, so a guessed address is never confirmed past the caller's rights. Read only, under the
        operator's own transaction (the facts signin writes, the operator group's membership); nothing is stored."""
        if s._agent == TASK_AGENT or getattr(AGENT, "bound", None): raise Fail(403, "a task may not ask who a person is")
        person = U(q.get("person", [None])[0], "person")
        email = q.get("email", [None])[0]
        if email is not None and (not isinstance(email, str) or not 3 <= len(email) <= 320 or "@" not in email):
            raise Fail(400, "email: one address")
        op = str(seedkeys.OPERATOR)
        if email is not None and str(me) != person:    # a verified address is confirmed only to the operator, or to its owner
            try:
                with tx(me) as c: mine = c.execute("SELECT core_is_operator(%s::uuid)", (str(me),)).fetchone()[0]
            except psycopg.Error as e: raise db_fail(e, me, []) from e
            if mine is not True: raise Fail(403, "only the operator asks whether a person's verified address is one named")
        try:
            with tx(op) as c:
                member = c.execute("SELECT core_operator_member(%s::uuid)", (person,)).fetchone()[0] is True
                f = None
                if email is not None:
                    f = c.execute("SELECT body FROM fact WHERE node = %s AND source = 'signin' AND by = %s AND body->>'kind' = 'verified_email' "
                                  "ORDER BY id DESC LIMIT 1", (seedkeys.key_id(op, "identity:" + person), op)).fetchone()
        except psycopg.Error as e: raise db_fail(e, me, []) from e
        match = None
        if f:
            fb = json.loads(f[0]) if isinstance(f[0], str) else f[0]
            got = fb.get("email") if isinstance(fb, dict) else None
            if isinstance(got, str) and got.strip(): match = got.strip().lower() == email.strip().lower()
        return s.send(200, {"is_operator": person == op, "in_operator_group": member, "email_verified_matches": match})
    def who_key(s):
        k = (signin.CFG or {}).get("k_who")
        if not k: raise Fail(503, "no sign-in key here: who-attest is off")
        return k
    def v_who_attest(s, m, parts, q, me):
        """GET /v1/who-attest?email=&record=&ctx= (who-attest): the signed-in person's own statement that a sign-in verified this address
        for them, bound to a record and an opaque ctx (up to 256 characters, never read here), for 24 h. Signed with signin's subkey
        k_who (HMAC of the session key with its own label). Only the person themself, never a task (a bounded session), and only for
        their newest verified address (the verified_email fact signin.verified_email writes); anything else 403. Nothing is stored."""
        if getattr(s, "_agent", None) == TASK_AGENT or getattr(AGENT, "bound", None): raise Fail(403, "a task may not attest an address")
        k = s.who_key()
        email, ctx = q.get("email", [None])[0], q.get("ctx", [""])[0]
        record = U(q.get("record", [None])[0], "record")
        if not isinstance(email, str) or not 3 <= len(email) <= 320 or "@" not in email: raise Fail(400, "email: one address")
        if not isinstance(ctx, str) or len(ctx) > 256: raise Fail(400, "ctx: up to 256 characters")
        op, person = str(seedkeys.OPERATOR), str(me)
        try:
            with tx(op) as c:
                f = c.execute("SELECT body FROM fact WHERE node = %s AND source = 'signin' AND by = %s AND body->>'kind' = 'verified_email' "
                              "ORDER BY id DESC LIMIT 1", (seedkeys.key_id(op, "identity:" + person), op)).fetchone()
        except psycopg.Error as e: raise db_fail(e, me, []) from e
        fb = (json.loads(f[0]) if isinstance(f[0], str) else f[0]) if f else None
        got = fb.get("email") if isinstance(fb, dict) else None
        if not (isinstance(got, str) and got.strip() and got.strip().lower() == email.strip().lower()):
            raise Fail(403, "that is not the address a sign-in last verified for you")
        now = int(time.time())
        claims = {"v": 1, "person": person, "email": got.strip().lower(), "record": record, "ctx": ctx, "iat": now, "exp": now + WHO_ATTEST_S}
        body = signin.b64e(json.dumps(claims, separators=(",", ":"), sort_keys=True).encode())
        return s.send(200, {"statement": body + "." + hmac.new(k, body.encode(), hashlib.sha256).hexdigest(), "exp": claims["exp"]})
    def v_who_verify(s, m, parts, q, me):
        """POST /v1/who-verify {statement, record} (who-attest): whether a statement from who-attest is genuine, unexpired, bound to this
        record, and the caller may change the record (core_may_change, in the caller's own transaction). -> {genuine: true, person,
        email, ctx}, or {genuine: false} with no reason. Any signed-in caller but a task (a bounded session, 403); nothing is stored or logged."""
        if getattr(s, "_agent", None) == TASK_AGENT or getattr(AGENT, "bound", None): raise Fail(403, "a task may not verify an address")
        b = s.jbody()
        if not isinstance(b, dict) or set(b) - {"statement", "record"}: raise Fail(400, "the body is {statement, record}")
        record = U(b.get("record"), "record")
        k, st, no = s.who_key(), b.get("statement"), {"genuine": False}
        if not isinstance(st, str) or len(st) > 4096 or st.count(".") != 1: return s.send(200, no)
        body, mac = st.split(".")
        if not (body.isascii() and mac.isascii()) or not hmac.compare_digest(hmac.new(k, body.encode(), hashlib.sha256).hexdigest(), mac): return s.send(200, no)   # a non-ASCII str would raise
        try: cl = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        except (ValueError, TypeError): return s.send(200, no)
        now = int(time.time())
        if not (isinstance(cl, dict) and cl.get("v") == 1 and isinstance(cl.get("exp"), int) and isinstance(cl.get("iat"), int)
                and cl["iat"] - 60 <= now < cl["exp"] and cl["exp"] - cl["iat"] <= WHO_ATTEST_S and cl.get("record") == record): return s.send(200, no)
        try:
            with tx(me) as c: may = c.execute("SELECT core_may_change(%s::uuid)", (record,)).fetchone()[0] is True
        except psycopg.Error: may = False
        if not may: return s.send(200, no)
        return s.send(200, {"genuine": True, "person": cl.get("person"), "email": cl.get("email"), "ctx": cl.get("ctx")})
    def v_sign(s, m, parts, q, me):
        if s._agent == TASK_AGENT: raise Fail(403, "a task may not press a signed act")   # step 23, review F2
        a, rid, dry = s.wbody(); return s.send(200, doors.sign(me, a, rid, dry))
    def v_erase(s, m, parts, q, me):
        if s._agent == TASK_AGENT: raise Fail(403, "a task may not press a signed act")   # step 23, review s3-4 F3
        a, rid, dry = s.wbody(); return s.send(200, doors.erase(me, a, rid, dry))

    def mcp(s, m, p=None, q=None):
        """the MCP face (core/api/mcp.py): same caller check, same functions as the REST face"""
        q = parse_qs(urlparse(s.path).query)
        coll = {U(x, "collection") for v in q.get("collections", []) for x in v.split(",") if x} or None   # only these parents' tools
        try: me = s.caller(connector=True) if m == "POST" or (m == "GET" and "text/event-stream" in s.headers.get("Accept", "")) else None
        except Fail as f:                                    # RFC 9728 § 5.1: the 401 names where a connector signs in
            if f.status != 401 or not mcpauth.CFG: raise
            bad = "invalid_token" if s.headers.get("Authorization") else None
            return s.send(401, {"error": f.msg}, headers=[mcpauth.challenge(mcpauth.CFG, bad)])
        # the session (toolsession.py): the id initialize handed out, sent back on every request.
        # Another caller's session, or one that is gone, answers 404.
        session = s.headers.get(toolsession.SESSION_HEADER)
        if session is not None and me is not None:
            session = toolsession.check_session(me, session)
        AGENT.session = session if me is not None else None             # step 56: tx() passes it to the core as core.session
        AGENT.roles = inbox.roles_of(me, s.headers.get(inbox.ROLES_HEADER)) if me is not None else ()   # the inbox block's roles
        if m == "GET" and "text/event-stream" in s.headers.get("Accept", ""):
            return mcp.sse(s, me, coll, session)            # tools/list_changed
        if m != "POST": return s.send(405, {"error": "POST JSON-RPC to /mcp, or GET with Accept: text/event-stream"}, headers=[("Allow", "GET, POST")])
        msg = s.jbody()
        if isinstance(msg, list):
            out = [r for r in (mcp.handle(me, x, coll, session) for x in msg) if r is not None]
            return s.send(200, out) if out else s.send(202, raw=b"", ctype="application/json")
        started = []
        if isinstance(msg, dict) and msg.get("method") == "initialize" and msg.get("id") is not None:
            session = toolsession.new_session(me)                # a new session for each initialize
            started = [(toolsession.SESSION_HEADER, session)]
        r = mcp.handle(me, msg, coll, session)
        return s.send(200, r, headers=started) if r is not None else s.send(202, raw=b"", ctype="application/json")

    SHELL_CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https://*.googleusercontent.com; "
                 "font-src 'self' data:; connect-src 'self'" + (" " + PANEL_CONNECT_SRC if PANEL_CONNECT_SRC else "") + "; frame-src 'self' blob: data:; form-action 'self'; base-uri 'none'")   # + the Person's Google picture (signin.profile); + BRAIN_PANEL_CONNECT_SRC

    def shell_map(s):
        """the declared shell ({served path: node id}: web.shell, landed on "all"); {} when nothing declares it"""
        return seed()["shell"] or {}

    def shell(s, m, p, q=None, root=False):
        """the panel shell: the files the declaration web.shell names ({served path: node id}).
        /panel and every client route under it (no file extension) get the page; /panel/<file> gets that file; root=True: a
        public file the shell names from the root (its paths list). Served unsandboxed on this origin: every node web.shell names is
        held by the setup that declares it, landed on "all" by its admin; else 404."""
        mp = s.shell_map()
        if not mp: raise Fail(404, "no such path")         # nothing declares the shell: fails closed
        key = p if root else "/panel" if p == "/app" else unquote(p).rstrip("/") or "/panel"   # the export names files like [[...rest]]
        nid = mp.get(key) or (None if root or re.search(r"\.[A-Za-z0-9]{1,6}$", key) else mp.get("/panel"))
        if not nid: raise Fail(404, "no such path")
        ct, b, _ = get_bytes(None, U(nid)); csp = ("Content-Security-Policy", s.SHELL_CSP)
        if "/_next/static/" in key:                      # content-hashed names: kept for a year
            return s.send(200, raw=b, ctype=ct, headers=[csp, ("Cache-Control", "public, max-age=31536000, immutable")])
        # any other file here: the browser keeps it and revalidates on every load; unchanged bytes answer a bodyless 304
        # (1 Dec 2026: a 135 KB script was fetched whole on every load). The tag is the bytes' sha256, so new bytes answer 200 at once.
        # private: never kept by a shared cache.
        h = hashlib.sha256(b).hexdigest()
        tag = 'W/"%s"' % h[:32]   # weak: the same bytes go out gzip or plain
        v = ((q or {}).get("v") or [""])[0]
        if 12 <= len(v) <= 64 and h.startswith(v):
            # a link that names the bytes' own sha256 (?v=<at least 12 hex of it>) can never name other bytes, so the
            # file is kept for a year with no revalidation, like /_next/static/ (a document that links its files this way loads them
            # with no round trip at all). Any other v, or none: as below.
            return s.send(200, raw=b, ctype=ct, headers=[csp, ("Cache-Control", "public, max-age=31536000, immutable"), ("ETag", tag)])
        hd = [csp, ("Cache-Control", "private, no-cache"), ("ETag", tag)]
        if tag in [t.strip() for t in (s.headers.get("If-None-Match") or "").split(",")]:
            return s.send(304, raw=b"", ctype=ct, headers=hd)
        s.send(200, raw=b, ctype=ct, headers=hd)

    def by_path(s, p, full):
        """a public path declared on "all" (web.path:<path>) is the operator's web page: never served on this origin, it answers 302
        to the operator's webapp origin (W), or 404 when that origin is not running or nothing declares the path."""
        web_target(p, full)
        if not WEBAPP_ORIGIN: raise Fail(404, "no such path")
        return s.send(302, raw=b"", ctype="text/plain", headers=[("Location", WEBAPP_ORIGIN + full)])

    def dev(s, m, p, q=None):
        """DEV STAND ONLY (DEV_MOCK_SIGNIN=1): mocked sign-in. Identity is a separate module; this stands in for its sign-in page."""
        if not DEV or not SIGNER: raise Fail(404, "no such path")
        if p == "/dev/signin" and m == "GET":
            # STAND ONLY, linked from nowhere: pick a person, get a mock-signed token, hand it to the shell the way its shim reads it
            # (sessionStorage brain.token -> /api/auth/me answers signed in), then open /panel. The shell is not edited.
            return s.send(200, raw=DEV_SIGNIN.encode(), ctype="text/html; charset=utf-8", headers=[("Content-Security-Policy",
                "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'")])
        if p == "/dev/people" and m == "GET":
            people = dev_people()
            return s.send(200, {"dev_stand": True, "people": people})
        if p == "/dev/token" and m == "POST":
            sub = U(s.jbody().get("sub"), "sub")
            return s.send(200, {"dev_stand": True, "token": testsigner.mint(SIGNER, SIGNER_PQ, sub, 8 * 3600)})
        raise Fail(404, "no such path")


def dev_people():
    """STAND ONLY: the people the stand's fixture cast names (fx.cast, loaded only by BOOTSTRAP_FIXTURE); none elsewhere"""
    people = []
    try:
        with tx(ALL) as c:
            for name, i in c.execute("SELECT name, id FROM fx.cast WHERE name IN ('root','admin_a','member_10','member_14','outsider','contractor') ORDER BY n"):
                people.append({"name": "fixture " + name, "id": str(i)})
    except psycopg.Error: pass
    return people


DEV_SIGNIN = """<!doctype html><meta charset="utf-8"><title>Dev sign-in</title>
<style>body{font:15px system-ui;margin:40px}button{display:block;margin:6px 0;padding:6px 12px;font:inherit}</style>
<h1>Dev stand sign-in</h1><div id="l"></div><script>
fetch("/dev/people").then(r=>r.json()).then(d=>d.people.forEach(p=>{var b=document.createElement("button");b.textContent=p.name;
b.onclick=async()=>{var t=(await (await fetch("/dev/token",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({sub:p.id})})).json()).token;
sessionStorage.setItem("brain.token",t);location.href="/panel"};document.getElementById("l").appendChild(b)}));
</script>"""

COOKIE = "vx_dev_session"
HOST_CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: https:; font-src 'self' data:; "
            "connect-src 'self'; frame-src 'none'; frame-ancestors 'none'; object-src 'none'; form-action 'self'; base-uri 'none'")   # a published host: fixed, no inline script (public.v1)
WEB_CSP_FALLBACK = "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; connect-src 'self'; frame-src 'none'; form-action 'self'; base-uri 'none'"


class W(H):
    """The webapp origin: published hosts by their web:host record (owner-only), else the operator's map; signed in only on the dev stand (dev mock sign-in). The operator's own webapp pages (lifted /account, /pricing, the landing and its assets) served
    UNSANDBOXED on their OWN origin (WEBAPP_PORT), separate from /panel's origin, which holds tokens. Serves only: web paths from
    `web:paths` (read as "all"), the declared /api/* routes (web:routes), and (DEV_MOCK_SIGNIN=1 only) /dev/signin, /dev/signout.
    Never /panel, /app, /v1, /mcp. The caller is the dev session cookie (HttpOnly) holding a stand-in signer token, verified like a
    Bearer token. How identity's signed caller reaches an operator page in the real design is NOT decided (docs/core-gaps.md)."""
    server_version = "brain-api-webapp/0.2"

    def do_OPTIONS(s): s.send(404, {"error": "no such path"})

    def web_token(s):
        for part in (s.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == COOKIE and v: return v
        return None

    def host(s):
        """the request's host name, lower case, without a port; '' when absent or not a plain name"""
        h = (s.headers.get("Host") or "").strip().lower()
        h = h.rsplit(":", 1)[0] if h.count(":") == 1 else h
        return h if HOST.match(h) else ""

    def host_ask(s, m, p, q):
        """the edge's question before it asks for a certificate (on-demand TLS): is this host published? 200 yes, 404 no"""
        if m != "GET": raise Fail(405, "GET only")
        if not web_host((q.get("domain") or [""])[0].strip().lower()): raise Fail(404, "no such host")
        return s.send(200, {"ok": True})

    def web_caller(s):
        # signed in only on the dev stand (its mock sign-in cookie); in production this origin serves signed-out until the
        # core's own sign-in reaches it (next slice): no cookie is honoured, so nothing here can act as a person
        if not DEV: return None
        t = s.web_token()
        return testsigner.verify(PUB, t) if t else None

    def route(s, m):
        try:
            u = urlparse(s.path); p = u.path; q = parse_qs(u.query)
            return getattr(s, (pick(WROUTES, m, p) or WROOT).run)(m, p, q)
        except Fail as f:
            s.send(f.status, dict({"error": f.msg}, **f.extra))
        except Exception:
            traceback.print_exc(); s.send(500, {"error": "server error"})

    def to_main(s, m, p, q):
        # never served here (the panel holds tokens and never shares an origin with lifted code): sent to the panel's
        # origin instead, so a lifted page's baked-in link (e.g. the landing's "<dashboard>/mcp") lands where it lives
        if not PANEL_ORIGIN: raise Fail(404, "no such path")
        return s.send(308, raw=b"", ctype="text/plain", headers=[("Location", PANEL_ORIGIN + s.path)])

    def web_api(s, m, p, q):
        if web_host(s.host()): raise Fail(404, "no such path")   # a declared host serves its map only, never the declared routes
        body = s.jbody() if m == "POST" else None
        r = web_route(m, p, s.web_caller(), body, s.web_token())
        return s.send(r[0], r[1])

    def web_get(s, m, p, q):
        if m != "GET": raise Fail(405, "GET only")
        return s.web_path(p, s.path)

    def web_path(s, p, full):
        """only nodes a declaration landed on "all" names (web.path:<path>) are served here, unsandboxed; anything else -> 404"""
        h = web_host(s.host())
        try: nid = host_target(h, p, full) if h else web_target(p, full)   # a declared host by its map; else the declared paths
        except Fail:
            # A Next RSC fetch (header RSC: 1: a <Link> prefetch or client navigation) of a page the map does not serve: the lifted
            # pages link to webapp pages not lifted yet (docs/core-gaps.md, row A1). 204 No Content, not a 404 and not a page: Next
            # reads a non-flight answer as "navigate the whole document", so a click still lands on the honest 404 of the real path,
            # and the prefetch is no error (21 Nov: `/blog?_rsc=…` 404s failed rendercheck's "/pricing renders styled" by timing).
            # Visible links are unchanged: the page is the site as lifted. A plain GET still answers 404.
            if s.headers.get("RSC") == "1": return s.send(204, raw=b"", ctype="text/plain", headers=[("Cache-Control", "no-store")])
            raise
        if h:
            ct, b, csp, etag = host_bytes(nid)          # id, revision and bytes in one read
            # public.v1 (publish design): what a published host serves is fixed bytes, so a cache in front may keep it 60 s,
            # then must ask again (no stale copy: an unpublished node is gone from any cache within 60 s, design section 4); the host's CSP is fixed (no inline script), a node's own csp only narrows it
            hd = [("Content-Security-Policy", HOST_CSP)] + ([("Content-Security-Policy", csp)] if csp else []) + [
                  ("Cache-Control", "public, max-age=0, s-maxage=60, must-revalidate"), ("ETag", etag), ("Vary", "Accept-Encoding")]
            inm = [t.strip() for t in (s.headers.get("If-None-Match") or "").split(",")]
            if "*" in inm or etag in inm or "W/" + etag in inm:   # a cache that compressed may send the tag back weak
                return s.send(304, raw=b"", ctype=ct, headers=hd)
            return s.send(200, raw=b, ctype=ct, headers=hd)
        else:
            ct, b, csp = get_bytes(None, nid)          # read as "all": only what is shared with everyone
        s.send(200, raw=b, ctype=ct, headers=[("Content-Security-Policy", csp or WEB_CSP_FALLBACK)])

    def webdev(s, m, p, q):
        if not DEV or not SIGNER or web_host(s.host()): raise Fail(404, "no such path")
        if p == "/dev/signin" and m == "GET":
            nxt = local_path(q.get("next", ["/"])[0])
            rows = "".join('<li><form method="post" action="/dev/signin"><input type="hidden" name="sub" value="%s"><input type="hidden" name="next" value="%s"><button>%s</button></form></li>'
                           % (x["id"], nxt, str(x.get("name") or x["id"]).replace("<", "&lt;")) for x in dev_people())
            html = ("<!doctype html><meta charset=utf-8><title>Dev sign-in (stand only)</title><h1>STAND ONLY — dev mock sign-in</h1>"
                    "<p>Not identity. Pick a person; an HttpOnly cookie with a stand-in signer token is set for this origin.</p><ul>%s</ul>" % rows)
            return s.send(200, raw=html.encode(), ctype="text/html; charset=utf-8")
        if p == "/dev/signin" and m == "POST":
            n = int(s.headers.get("Content-Length") or 0); raw = s.rfile.read(n).decode() if n else ""
            if (s.headers.get("Content-Type") or "").startswith("application/json"): sub = json.loads(raw or "{}").get("sub")
            else: sub = parse_qs(raw).get("sub", [None])[0]
            nxt = local_path((json.loads(raw or "{}") if (s.headers.get("Content-Type") or "").startswith("application/json") else {k: v[0] for k, v in parse_qs(raw).items()}).get("next") or "/")
            tok = testsigner.issue(SIGNER, U(sub, "sub"), 8 * 3600)   # v1: a v2 bearer (about 4.6 KB) is over a browser's 4096-byte cookie
            return s.send(303, raw=b"", ctype="text/plain", headers=[("Location", nxt),
                          ("Set-Cookie", "%s=%s; HttpOnly; SameSite=Lax; Path=/; Max-Age=28800" % (COOKIE, tok))])
        if p == "/dev/signout":
            return s.send(303, raw=b"", ctype="text/plain", headers=[("Location", "/"), ("Set-Cookie", "%s=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0" % COOKIE)])
        raise Fail(404, "no such path")



class C(H):
    """THE CONFIRM ORIGIN: its own listener on CONFIRM_PORT, its own rows (CROUTES), its own cookie (confirm.py).
    Serves only the fixed confirm view, its sign-in and sign-out, and POST /v1/confirm; never the main origin's rows, /mcp, the other /v1 doors or
    the path map. No bearer, connector, main-origin or dev cookie is read here."""
    server_version = "brain-api-confirm/0.1"

    def do_OPTIONS(s): s.send(404, {"error": "no such path"}, headers=confirm.OWN)

    def route(s, m):
        s._rid, s._status, t0 = obs.new_rid(), 0, time.monotonic(); s._agent = None; AGENT.v = None; AGENT.bound = None; AGENT.limited = None; AGENT.cred = None; AGENT.elevated = None; AGENT.klass = None   # never a task bound on the confirm origin
        AGENT.tool = None                                # a tools/call names its tool on the obs line
        AGENT.session = None; AGENT.roles = ()           # step 56: the tool session (its lease stamps the cause), the caller's roles (inbox)
        AGENT.db = [0.0, 0]                              # as H.route
        AGENT.signed = False; AGENT.timed = None         # statement timing: not on the confirm origin
        try:
            u = urlparse(s.path); p = u.path; q = parse_qs(u.query)
            if "\x00" in unquote(s.path): raise Fail(400, "a NUL character is not allowed")
            return getattr(s, (pick(CROUTES, m, p) or CROOT).run)(m, p, q)
        except Fail as f:
            s.send(f.status, dict({"error": f.msg}, **f.extra), headers=confirm.OWN)
        except Exception:
            traceback.print_exc(); s.send(500, {"error": "server error"}, headers=confirm.OWN)
        finally:
            obs.record("confirm " + obs.call_name(m, urlparse(s.path).path), s._status, (time.monotonic() - t0) * 1000, s._rid, AGENT.db)
            AGENT.db = None

    def c_view(s, m, p, q): return confirm.at_view(s, m, p, q)
    def c_confirm(s, m, p, q): return confirm.at_confirm(s, m, p, q)
    def c_auth(s, m, p, q): return confirm.at_auth(s, m, p, q)
    def c_none(s, m, p, q): return confirm.at_none(s, m, p, q)


# ---- the served doors: ONE table per origin ------------------------------------------------------------------------------
# _route and W.route dispatch from these rows and from nothing else. shared/checks/gates/seal reads them (with mcp.GENERIC, OPS, doors.ACTS
# and AUTH) and compares them, both ways, with the sealed contract shared/contracts/api.v1: a row that is neither in the contract nor
# in its NOT-IN-CONTRACT.json fails the gate, and so does a contract entry that no row serves. A Route is matched in order on the
# path: exact (any of paths), prefix (paths[0]) or version (the pattern paths[0]); its `run` is a method (m, p, q). `code` names
# what else the row runs; its source is pinned for rows outside the contract (a new branch inside them moves the pin).
ALLM = ("GET", "POST", "PUT", "DELETE")       # every method answered (OPTIONS: do_OPTIONS; any other: 501, send_error)
Route = namedtuple("Route", "methods match paths run code")
ROUTES = (                                     # the main origin (H), before /v1
    Route(ALLM, "exact", ("/healthz",), "at_healthz", ()),
    Route(ALLM, "exact", ("/readyz",), "at_readyz", ("readyz",)),
    Route(ALLM, "exact", ("/panel/approve", "/api/auth/instance", "/api/auth/pair/start", "/api/auth/pair/wait", "/api/auth/pair/look",
                          "/api/auth/pair/approve"), "pair", ("signin.pair_answer", "signin.pair_start", "signin.pair_wait", "signin.pair_look",
                          "signin.pair_approve", "signin.pair_html", "signin.pair_approver", "signin.attach_proof", "signin.attach_start",
                          "signin.attach_seen", "signin.attach_bind", "signin.credential_of", "signin._pair_route", "H.shell", "H.at_api")),
    Route(ALLM, "exact", ("/panel", "/app"), "shell", ("declared",)),
    Route(ALLM, "prefix", ("/panel/connect/",), "own_page", ("own_keys.page", "own_keys._scope", "own_keys._scope_result", "own_keys.broker_sees", "own_keys.form", "own_keys.record", "own_keys.teams", "own_keys.doc",
          "connections.door_session", "connections.call", "own_keys._door_sign_in", "own_keys._door_session", "own_keys._door_key",
          "own_keys._door_save", "H.shell")),
    Route(ALLM, "prefix", ("/panel/",), "shell", ("declared",)),
    Route(ALLM, "prefix", ("/dev/",), "dev", ("DEV_SIGNIN",)),
    Route(ALLM, "exact", ("/mcp",), "mcp", ()),
    Route(("GET",), "exact", ("/ops/counters",), "at_ops", ("obs.serve",)),
    Route(ALLM, "exact", ("/api/auth/providers", "/api/auth/signin/google", "/api/auth/callback/google", "/api/auth/callback/own", "/api/auth/signout",
                              "/api/auth/test/new", "/api/auth/test/switch", "/api/auth/test/back", "/api/auth/test/enter", "/api/auth/test/delete",
                              "/api/auth/delete", "/api/auth/delete/cancel"), "auth",
          ("signin.answer", "signin.start", "signin.callback", "signin.exchange", "signin.admitted", "signin.person_of", "signin.safe_callback",
           "signin.attach_back", "signin.credential_of", "signin.unused",
           "signin.cookie", "signin.strict", "signin.test_door", "signin.test_redeem", "signin.test_delete", "signin.own_delete_door", "H.at_api", "signin.google_person", "mcpauth.is_mine", "mcpauth.callback", "connections.is_connect", "connections.callback", "own_keys.callback")),
    Route(ALLM, "prefix", ("/api/auth/signin/",), "auth_added", ("signin.added_path", "signin.answer", "signin.start", "signin.every", "signin.doors",
          "provider.added", "provider._entry", "H.at_api")),
    Route(ALLM, "prefix", ("/api/auth/callback/",), "auth_added", ("signin.added_path", "signin.answer", "signin.callback", "signin.exchange", "signin.every",
          "signin.through", "signin.doors", "signin.issuer_of", "signin.open_id", "H.at_api")),
    Route(("GET",), "exact", ("/.well-known/oauth-protected-resource", "/.well-known/oauth-protected-resource/mcp", "/.well-known/oauth-authorization-server",
          "/.well-known/oauth-authorization-server/api/oauth", "/.well-known/openid-configuration/api/oauth"), "oauth_root",
          ("mcpauth.well_known", "mcpauth.prm", "mcpauth.asm", "H.at_root")),
    Route(ALLM, "prefix", ("/api/oauth/",), "oauth", ("mcpauth.answer", "mcpauth.authorize", "mcpauth.token", "mcpauth.register",
          "mcpauth.client_of", "mcpauth.redirect_ok", "mcpauth.pkce_ok", "mcpauth.person_ok", "mcpauth.unseal", "mcpauth.tokens",
          "mcpauth.revoke", "mcpauth.cimd", "mcpauth.is_cimd", "mcpauth.public", "mcpauth.pinned_get", "mcpauth.registered", "H.at_api")),
    Route(ALLM, "exact", ("/api/connections",), "connect", ("connections.answer", "connections.door_of", "connections.call", "H.at_api")),
    Route(ALLM, "prefix", ("/api/connections/",), "connect", ("connections.answer", "connections.door_of", "connections.call",
          "connections.state_of", "connections.the_session", "connections.connect", "connections.consent", "connections.gate",
          "connections.hook", "connections.presses", "connections.confirm", "connections.group_hook", "connections.may_own",
          "connections.member_of", "connections.door", "connections.door_settings", "connections.node_owner", "connections.door_body",
          "connections.feed_join", "connections.door_session", "connections.own_door", "connections.own_settings", "connections.own_stream",
          "connections.own_bytes", "connections._answer_doors", "connections._session_press", "H.at_api")),
    Route(ALLM, "prefix", ("/press/",), "server_press", ("connections.press", "connections.server_presses", "connections.presser",
          "connections.press_token", "connections.press_form", "connections.target_of", "connections.request_of", "connections.answered",
          "connections.pressed", "connections.shown", "connections.form_csp", "connections.call", "H.at_root")),
    Route(ALLM, "prefix", ("/api/",), "at_api", ("web_route",)),
)
ROOT = Route(ALLM, "else", ("/",), "at_root", ("H.root_answer", "H.shell_map", "H.by_path", "web_target", "declared", "one_segment"))   # any other unversioned path
WROUTES = (                                    # the second origin (W, stand only)
    Route(ALLM, "exact", ("/panel", "/app", "/mcp"), "to_main", ()),
    Route(ALLM, "version", (r"^/v\d+(/|$)",), "to_main", ()),
    Route(ALLM, "prefix", ("/dev/",), "webdev", ("W.host", "web_host", "declared")),
    Route(ALLM, "exact", ("/.well-known/vexa-host",), "host_ask", ("web_host", "declared")),
    Route(ALLM, "prefix", ("/api/",), "web_api", ("web_route", "W.web_caller", "W.web_token", "W.host", "web_host", "declared")),
)
WROOT = Route(ALLM, "else", ("/",), "web_get", ("W.web_path", "W.host", "web_target", "declared", "web_host", "host_target", "host_bytes"))
CROUTES = (                                    # the confirm origin (C, CONFIRM_ORIGIN): nothing else is served there
    Route(("GET",), "prefix", ("/r/",), "c_view", ("confirm.at_view", "confirm.read", "confirm.answer_of", "confirm.view", "confirm.label_of",
          "confirm.bound", "confirm.session_caller")),
    Route(("POST",), "exact", ("/v1/confirm",), "c_confirm", ("confirm.at_confirm", "confirm.press", "confirm.form_of", "confirm.same_origin_post",
          "confirm.read", "confirm.answer_of", "confirm.bound", "confirm.label_of", "confirm.session_caller")),
    Route(ALLM, "exact", ("/api/auth/signin/google", "/api/auth/callback/google", "/api/auth/signout"), "c_auth",
          ("confirm.at_auth", "confirm.same_origin_post", "signin.start", "signin.callback", "signin.google_person", "signin.exchange")),
)
CROOT = Route(ALLM, "else", ("/",), "c_none", ("confirm.at_none",))

# A Door is a row under /v1: matched on the first segment (call), the method and the number of segments (arity; None: any, the
# rest ignored). auth: none (no token read), optional (a token if sent, else "all"), required (401 without one; checked before
# the row runs, after NOT_BUILT) or session (the sign-in cookie only, from this site itself: H.own_site, then 401 without one). `doors` are the requests the row is for ("METHOD path"); query, body and out name the fields (a
# trailing ? = may be absent); status is the answer on success.
Door = namedtuple("Door", "name call methods arity auth run doors query body out status")
V1 = (
    Door("health", "health", ALLM, None, "none", "v_health", ("GET /v1/health",), (), (), ("ok", "version", "operator"), (200,)),
    Door("get-bytes", "bytes", ("GET",), (2,), "optional", "v_get_bytes", ("GET /v1/bytes/{id}",), (), (), ("<bytes>",), (200,)),
    Door("whoami", "whoami", ("GET",), (1,), "required", "v_whoami", ("GET /v1/whoami",), ("ended?", "space?"), (), ("caller", "node", "groups", "space", "elevated", "session_tools"), (200,)),
    Door("test-account-new", "test-account", ("POST",), (1,), "connector", "v_test_new", ("POST /v1/test-account",), (), ("person?", "request_id?"),
         ("person", "token", "expires", "replayed?"), (201,)),
    Door("test-account-enter", "test-account", ("POST",), (3,), "connector", "v_test_enter", ("POST /v1/test-account/{id}/enter",), (), ("request_id?",),
         ("person", "url", "expires"), (200,)),
    Door("test-accounts", "test-accounts", ("GET",), (1,), "connector", "v_test_list", ("GET /v1/test-accounts",), (), (), ("accounts",), (200,)),
    Door("get-node", "node", ("GET",), (2,), "required", "v_get_node", ("GET /v1/node/{id}",),
         ("facts_limit?", "facts_before?", "fact_kinds?", "links_limit?", "link_kind?", "links_after?", "ends?", "ends_kinds?", "last_fact_kinds?",
          "links_ended?", "grants_via?", "grants_ended?", "grants_limit?", "grants_after?", "include?", "fields?", "body_from?", "max_bytes?", "ended?"), (),
         ("id", "body?", "rev", "by", "at", "can_change", "facts?", "links?", "grants?", "grants_hidden?", "meter?", "filed_in?", "vouched", "facts_next?",
          "links_next?", "grants_next?", "body_next?", "fields_bytes?", "left_out?", "ended?"), (200,)),
    Door("get-revision", "node", ("GET",), (4,), "required", "v_get_revision", ("GET /v1/node/{id}/rev/{rev}",), (), (),
         ("id", "rev", "body", "sha256"), (200,)),
    Door("get-nodes", "nodes", ("GET",), (1,), "required", "v_get_nodes", ("GET /v1/nodes",),
         ("ids?", "key?", "of?", "space?", "facts_limit?", "facts_before?", "fact_kinds?", "links_limit?", "link_kind?", "links_after?", "ends?",
          "ends_kinds?", "last_fact_kinds?", "links_ended?", "grants_via?", "grants_ended?", "grants_limit?", "grants_after?", "include?", "fields?",
          "max_bytes?", "ended?"), (), ("nodes", "missing", "unread?", "ended?"), (200,)),
    Door("put-node", "node", ("POST",), (1,), "required", "v_put_node", ("POST /v1/node",), (), ("body", "key?", "id?", "as?", "request_id?", "dry_run?"),
         ("id", "rev", "existing?", "replayed?", "dry_run?"), (201, 200)),
    Door("edit-node", "node", ("PUT",), (2,), "required", "v_edit_node", ("PUT /v1/node/{id}",), (), ("body?", "rev", "set?", "unset?", "patch?", "request_id?", "dry_run?"),
         ("id", "rev", "replayed?", "dry_run?"), (200,)),
    Door("put-link", "link", ("POST",), None, "required", "v_link", ("POST /v1/link",), (), ("src", "dst", "kind", "until?", "request_id?", "dry_run?"),
         ("src", "dst", "kind", "replayed?", "dry_run?"), (201, 200)),
    Door("end-link", "link", ("DELETE",), None, "required", "v_unlink", ("DELETE /v1/link",), (), ("src", "dst", "kind", "request_id?", "dry_run?"),
         ("ended", "replayed?", "dry_run?"), (200,)),
    Door("add-fact", "fact", ("POST",), None, "required", "v_fact", ("POST /v1/fact",), (), ("node", "body", "source", "request_id?", "dry_run?"),
         ("node", "id", "replayed?", "dry_run?"), (201, 200)),
    Door("batch", "batch", ("POST",), None, "required", "v_batch", ("POST /v1/batch",), (), ("ops", "request_id?", "dry_run?"), ("results",), (200,)),
    Door("tool", "tool", ("POST",), (1,), "session", "v_tool", ("POST /v1/tool",), (), ("name", "args?", "attest?"), ("content", "structuredContent", "isError"), (200,)),
    Door("count", "count", ("GET",), None, "required", "v_count", ("GET /v1/count",), ("node", "kind", "dir?", "ended?"), (), ("node", "kind", "dir", "count"), (200,)),
    Door("put-bytes", "bytes", ("PUT", "POST"), (2,), "required", "v_put_bytes", ("PUT /v1/bytes/{id}", "POST /v1/bytes/{id}"), (),
         ("content", "content_type?", "rev", "request_id?", "dry_run?"), ("id", "rev", "size", "sha256", "replayed?", "dry_run?"), (200,)),
    Door("put-bytes", "bytes", ("PUT", "POST"), None, "required", "v_put_bytes", ("POST /v1/bytes", "PUT /v1/bytes"), (),
         ("content", "content_type?", "request_id?", "dry_run?"), ("id", "rev", "size", "sha256", "replayed?", "dry_run?"), (201, 200)),
    Door("find", "find", ("GET",), None, "required", "v_find", ("GET /v1/find",),
         ("kind?", "q?", "where?", "in?", "held_by?", "held?", "order?", "desc?", "lim?", "cursor?", "max_bytes?",
          "body_bytes?", "fields?", "ended?"), (), ("results", "cursor?", "left_out?"), (200,)),
    Door("search", "search", ("GET",), None, "required", "v_search", ("GET /v1/search",), ("q", "lim?", "cursor?", "max_bytes?", "ended?"), (), ("q", "results", "cursor?", "left_out?"), (200,)),
    Door("walk", "walk", ("GET",), None, "required", "v_walk", ("GET /v1/walk",), ("node", "kind", "dir?", "depth?", "lim?", "cap?", "cursor?", "order?", "type?", "ended?"), (),
         ("node", "kind", "dir", "results", "type?", "order?", "cursor?"), (200,)),
    Door("sum", "sum", ("GET",), None, "required", "v_sum", ("GET /v1/sum",), ("node", "kind", "field", "group", "dir?", "of?"), (),
         ("node", "kind", "dir", "field", "group", "of?", "sum", "counted", "skipped"), (200,)),
    Door("tally", "tally", ("GET",), None, "required", "v_tally", ("GET /v1/tally",), ("kind?", "where?", "time?", "bucket?", "within?", "before?", "split?", "of?", "agg?", "by?",
         "group_by?", "count_where?"), (),
         ("buckets", "scanned", "partial", "skipped?"), (200,)),
    Door("stream", "stream", ("GET",), None, "required", "v_stream", ("GET /v1/stream",), ("cursor?", "nodes?", "wait?", "lim?"), (), ("events", "cursor"), (200,)),
    Door("claim", "claim", ("POST",), None, "required", "v_claim", ("POST /v1/claim",), (), ("queue", "seconds?", "request_id?", "dry_run?"),
         ("item", "lease", "until", "body", "rev", "replayed?", "dry_run?"), (200, 204)),
    Door("done", "done", ("POST",), None, "required", "v_done", ("POST /v1/done",), (), ("item", "lease", "result?", "request_id?", "dry_run?"),
         ("item", "done", "replayed?", "dry_run?"), (200,)),
    Door("vouch", "vouch", ("POST",), None, "required", "v_vouch", ("POST /v1/vouch",), (), ("node", "rev", "request_id?", "dry_run?"),
         ("node", "rev", "vouched", "replayed?", "dry_run?"), (200,)),
    Door("setting", "setting", ("POST",), None, "required", "v_setting", ("POST /v1/setting",), (), ("key", "value", "reason?", "request_id?", "dry_run?"),
         ("key", "value?", "before?", "after?", "effect_s?", "replayed?", "dry_run?"), (200,)),
    Door("setting-get", "setting", ("GET",), None, "required", "v_setting_get", ("GET /v1/setting",), ("key",), (), ("key", "value", "default", "missing?"), (200,)),
    Door("who", "who", ("GET",), None, "required", "v_who", ("GET /v1/who",), ("person", "email?"), (), ("is_operator", "in_operator_group", "email_verified_matches"), (200,)),
    Door("who-attest", "who-attest", ("GET",), None, "required", "v_who_attest", ("GET /v1/who-attest",), ("email", "record", "ctx?"), (), ("statement", "exp"), (200,)),
    Door("who-verify", "who-verify", ("POST",), None, "required", "v_who_verify", ("POST /v1/who-verify",), (), ("statement", "record"), ("genuine", "person?", "email?", "ctx?"), (200,)),
    Door("sign", "sign", ("POST",), None, "required", "v_sign", ("POST /v1/sign",), (), ("content", "signer?", "sig?", "sig_pq?", "presses?", "request_id?", "dry_run?"),
         ("signer?", "hash", "results?", "record?", "receipt?", "joined?", "person?", "group?", "signers?", "node?", "id?", "replayed?", "dry_run?"), (200,)),
    Door("erase", "erase", ("POST",), None, "required", "v_erase", ("POST /v1/erase",), (), ("content", "signer", "sig", "sig_pq?", "request_id?", "dry_run?"),
         ("signer", "hash", "receipt", "replayed?", "dry_run?"), (200,)),
)
# the forms a caller may come in (the code that reads them is pinned: SEAL_PINS)
AUTH = (("bearer", "Authorization: Bearer <b64url payload>.<b64url Ed25519 signature>, payload {v, sub, exp, agent?}, checked with BRAIN_PUBKEY. "
                   "Form v2, when BRAIN_PQ_MODE is accept or require: <payload>.<Ed25519 signature>.<ML-DSA-65 signature>, same encoding as v1, "
                   "both signatures over the payload bytes (the ML-DSA one under the domain string brain/bearer/v2), payload {v: 2, kid, sub, exp, "
                   "agent?}, kid the first 8 bytes (hex) of sha256 of the ML-DSA public key's SubjectPublicKeyInfo, checked with BRAIN_PUBKEY_PQ; "
                   "each must verify"),
        ("none", "no token: the caller is «all»; only on a door whose auth is none or optional"),
        ("session", "Cookie __Host-brain-session (brain-session on loopback): HMAC-SHA256 seal of {g, p, e, hd, x, s}, set at the end of a "
                    "Google sign-in (GET /api/auth/callback/google); read only on /v1 doors whose auth is required and only with no "
                    "Authorization header; a write needs this site's Origin; carries the agent claim «browser»"),
        ("connector", "/mcp, and the /v1 doors whose auth is «connector»: Authorization: Bearer vxa.<HMAC-SHA256 seal of {p, e, hd, c, aud, x}>, "
                      "issued by POST /api/oauth/token (mcpauth.py) after a Google sign-in; the person must still be admitted; carries the agent "
                      "claim «connector». A test token (POST /v1/test-account): the same form, sealed {p, m: t, w, n, o, aud, gi, x}, its "
                      "test person while the owner's credential o (its ids only) lives and neither is erased, 1 h at most"),
        ("confirm-session", "the confirm origin only (CONFIRM_ORIGIN; rows CROUTES): Cookie __Host-brain-confirm (brain-confirm on "
                            "loopback), an HMAC-SHA256 seal with a key derived for this origin from the sign-in key, set at the end of a Google "
                            "sign-in on that origin; read only there, never with an Authorization header; POST /v1/confirm also needs that "
                            "origin's Origin and Sec-Fetch-Site: same-origin; the one way a confirm record is written (core.via = 'confirm')"),
        ("press", "an act's signature: Ed25519 over the exact content with the signer's own key (BRAIN_PERSON_KEYS/<id>.pub). "
                  "Form v2, when BRAIN_PQ_MODE is accept or require: content {v: 2, ...} and sig_pq, ML-DSA-65 over the same text under the "
                  "domain string brain/press/v2 with the key BRAIN_PERSON_KEYS/<id>.mldsa65.pub, beside sig; each must verify, and a person "
                  "with that key file must send both"))
# the code every request passes through before a row runs; its source is pinned in the contract, so a door added past the tables
# (a new branch in a dispatcher, a new listener in main, a new token form) moves a pin and fails the gate
SEAL_PINS = ("H.route", "H._route", "H.do_OPTIONS", "H.send_error", "H.caller", "H.jbody", "H.mcp", "W.route", "W.do_OPTIONS",
             "pick", "door", "main", "testsigner.verify", "testsigner.check", "testsigner.agent_of", "mcp.handle", "mcp.call_tool", "doors.verify_press",
             "signin.session_caller", "signin.session", "signin.configure",
             "mcpauth.bearer_caller", "mcpauth.configure", "connections.configure",
             "C.route", "C.do_OPTIONS", "confirm.configure", "confirm.session_caller", "confirm.same_origin_post",
             # helpers split out of the pinned door functions, pinned with them
             "connections_setup.press_key", "connections_doors.reader_calls_ok", "connections_doors.door_refusal", "connections_doors.owner_node",
             "connections_doors.group_owners", "connections_doors.feed_get", "connections_doors.feed_right", "connections_hooks.hook_read",
             "connections_hooks.hook_write", "connections_hooks.state_invalid", "connections_hooks.state_reused", "connections_hooks.grant_read",
             "connections_press.press_input", "connections._answer_doors", "connections_hooks.answer_body", "connections._session_press",
             "connections_hooks.sensor_actor", "connections_press.answered_ok", "connections_press.press_ok", "connections_press.server_press_ok",
             "connections_press.server_number_ok", "connections_press.server_target_ok", "confirm._check_origin", "confirm._check_port",
             "confirm._session_keys", "confirm._read_bound", "confirm._read_freed", "confirm._view_info", "confirm._view_state",
             "mcpauth._cimd_addrs", "mcpauth._cimd_doc", "mcpauth._grant_code", "mcpauth._grant_refresh", "own_keys._callback_valid",
             "own_keys._callback_used", "own_keys._callback_failed", "own_keys._door_sign_in", "own_keys._door_session",
             "own_keys._door_key", "own_keys._door_save", "own_keys._read_check", "own_keys._read_signed", "signin_config.cfg_origin",
             "signin_config.cfg_lists", "signin_config.cfg_people", "signin_config.cfg_door", "signin_config.cfg_keys", "signin_config.cfg_open", "signin_config.cfg_added", "signin_session.signout", "signin_session.mode_live",
             "signin_callback.state_bad", "signin_callback.state_used", "signin._pair_route", "signin_pair.pair_take", "signin_pair.pair_session",
             "signin_redeem.redeem_link", "signin_redeem.redeem_owner", "signin_redeem.redeem_use")


def pick(rows, m, p):
    """the first row whose method and path match, or None"""
    for r in rows:
        if m in r.methods and (p in r.paths if r.match == "exact" else p.startswith(r.paths[0]) if r.match == "prefix"
                               else re.match(r.paths[0], p) is not None if r.match == "version" else True):
            return r
    return None


def door(m, call, parts, auths):
    """the first V1 row for this call, method and number of segments whose auth is one of auths, or None"""
    for d in V1:
        if d.call == call and m in d.methods and d.auth in auths and (d.arity is None or len(parts) in d.arity): return d
    return None


def readyz():
    """(status, body): the change listener is connected and its last tick answered within READY_STALE_S (core/api/listen.py), and,
    when BRAIN_SCHEMA_SEQ is set (deploy/), the recorded schema step runs this code. Nothing here waits on the request pool: the
    listener's own connection is the database check (corefast.1: a busy pool made the 1 s probe fail on a 2 s pool wait)."""
    want = os.environ.get("BRAIN_SCHEMA_SEQ", "")
    # the change listener (core/api/listen.py) is one more connection of this process, outside the pool (at most BRAIN_POOL_MAX + 1;
    # deploy/capcheck.py counts it). It starts with the first readiness probe or the first waiting stream, whichever comes first
    # (main is pinned in the sealed contract and stays as it is); the process is not ready until it is connected.
    L = listen.ensure(listen.dsn())
    if not L.up: return 503, {"ok": False, "error": "listener: not connected"}
    if time.monotonic() - L.last_ok > READY_STALE_S: return 503, {"ok": False, "error": "database: no answer for %.0f s" % (time.monotonic() - L.last_ok)}
    p = pool.get_stats() if pool else {}             # C3b: the pool is shown here, never judged (corefast.1: judged, it took a loaded pod out)
    seen = {"pool": {"size": p.get("pool_size"), "free": p.get("pool_available"), "max": p.get("pool_max")},
            "busy_s": round(time.monotonic() - _busy[0], 1) if _busy[0] else None,
            "leader": bool(L.leader),            # pool-leader E: this process has the worker lock; two "true" at once = a double leader
            "pooled": L.pooled,                  # F: why the listener's session is pooled (then never leader), else None
            "worker_phase_errors": worker.phase_errors(),   # worker-priority: failures a tick's phase caught, by phase (never silent)
            "write_rules": writerules.seen(),
            "write_rules_coverage": writerules.coverage(),   # lifts-rows: how often the rules were asked beside the open fence, each side    # write-rule-seat: where the declared write rules would answer otherwise (a shadow)
            "worker": dict(worker.seen(), leader=bool(L.leader)),   # worker-seen: the worker's own counters and timings, from memory (no query)
            "search_queue": L.search_queue}   # step 98: the leader's last drain: pairs queued (read up to 10000), oldest age in s; from memory
    if not want: return 200, dict({"ok": True}, **seen)
    r = L.schema
    # forward-only schema: this code runs on the database's step if that step is at least ours and still runs code of our step
    ok = bool(r) and r[0] >= int(want) and (r[1] if r[1] is not None else r[0]) <= int(want)
    body = dict({"ok": ok, "schema": r[0] if r else None, "compat_min": r[1] if r else None, "code_step": int(want)}, **seen)
    return (200 if ok else 503), body


READY_STALE_S = 3.0   # the listener ticks 4 times a second; no answer for this long and the pod is not ready


def origin(v, strict):
    """an origin from the environment; strict (the webapp origin runs outside the dev stand): https://<host> or refuse to start,
    so nothing ever redirects a visitor to localhost"""
    if strict and not re.match(r"^https://[a-z0-9.-]+$", v): raise SystemExit("refused: with WEBAPP_PORT set outside the dev stand, an origin must be https://<host>, not %r" % v)
    return v


class Server(ThreadingHTTPServer):
    """the API's server: a held MCP stream's socket, handed to mcp's stream hub after its handshake (mcp.DETACHED), is not shut down or
    closed when its request's thread returns (corefast.2: a held stream holds no thread); the hub closes it"""
    def shutdown_request(s, request):
        if request in mcp.DETACHED: mcp.DETACHED.discard(request); return
        super().shutdown_request(request)


def stoppable():
    """term-exit: SIGTERM (a roll) only sets LEAVING; worker.leave, waiting on its own thread, sees it, gives the worker's items back, lets
    what is running and being answered finish and ends the process. This thread goes on accepting requests meanwhile"""
    import signal
    def term(signum, frame): LEAVING[0] = True
    threading.Thread(target=worker.leave, daemon=True, name="leave").start()
    signal.signal(signal.SIGTERM, term)


def main(on_worker=None):
    global pool, PUB, SIGNER, SIGNER_PQ, WEBAPP_ORIGIN, PANEL_ORIGIN, SELF_API
    PUB = testsigner.load_pub(os.environ["BRAIN_PUBKEY"])
    testsigner.configure_pq(os.environ.get("BRAIN_PUBKEY_PQ"))
    if DEV and os.environ.get("BRAIN_SIGNER_KEY"): SIGNER = testsigner.load_key(os.environ["BRAIN_SIGNER_KEY"])
    if DEV and os.environ.get("BRAIN_SIGNER_KEY_PQ") and testsigner.MODE != "off": SIGNER_PQ = testsigner.load_key(os.environ["BRAIN_SIGNER_KEY_PQ"])
    # prepared statements (A9c V0p): the walls' policies cost ~3 ms of PLANNING per statement; a prepared statement plans once per
    # connection. core.caller is read at execution (set_config per transaction), so a cached plan never carries a caller.
    prep = {"prepare_threshold": 0} if os.environ.get("BRAIN_PREPARE", "1") != "0" else {}
    # the pool is this process's whole use of the database: at most BRAIN_POOL_MAX connections (default 16), BRAIN_POOL_MIN kept
    # open (default 2, never above the maximum). A shared server sets them low: deploy/README.md § Connections.
    pmax = max(1, int(os.environ.get("BRAIN_POOL_MAX", "16"))); pmin = min(pmax, max(0, int(os.environ.get("BRAIN_POOL_MIN", "2"))))
    pool = ConnectionPool(os.environ["BRAIN_DSN"], min_size=pmin, max_size=pmax, open=True, kwargs=dict(prep, cursor_factory=TimedCursor),
                          configure=writerules.listen)
    with pool.connection() as c:                           # the operator is the database's (named at install), never an environment value
        op = c.execute("SELECT CASE WHEN to_regprocedure('core_operator()') IS NULL THEN NULL ELSE core_operator() END").fetchone()[0]
    if op is None: raise SystemExit("refused: the database names no operator (install it first: migrate names the first admin)")
    seedkeys.OPERATOR = str(op)
    gatebatch.S = sys.modules[__name__]
    ThreadingHTTPServer.request_queue_size = 256         # the stdlib default backlog (5) resets connections under 64 concurrent callers
    BIND = os.environ.get("BIND_HOST", "127.0.0.1")   # deploy/ sets 0.0.0.0 inside the pod
    port = int(os.environ.get("API_PORT", "18640"))
    wport = int(os.environ.get("WEBAPP_PORT", "0") or 0)
    SELF_API = os.environ.get("BRAIN_SELF_API", "http://127.0.0.1:%d" % port)
    PANEL_ORIGIN = origin(os.environ.get("PANEL_ORIGIN", "http://localhost:%d" % port).rstrip("/"), wport and not DEV)
    signin.CFG = signin.configure()                          # Google sign-in: None (off) unless BRAIN_GOOGLE_CLIENT_ID; unsafe settings refuse start
    mcpauth.CFG = mcpauth.configure(signin.CFG)              # the MCP connector's sign-in: on with Google sign-in (BRAIN_MCP_OAUTH=0: off)
    connections.CFG = connections.configure()                # the credential broker: None (off) unless BRAIN_BROKER; needs sign-in
    signin.start_sweep()                                     # the end-to-end test people's hour (test_e2e.py): off unless BRAIN_TEST_E2E_PERSON
    confirm.CFG = confirm.configure(signin.CFG)              # the confirm origin: None (off) unless CONFIRM_ORIGIN; needs sign-in
    if confirm.CFG:                                         # its own listener: the confirm view, its sign-in, POST /v1/confirm (nothing else)
        import threading
        threading.Thread(target=ThreadingHTTPServer((BIND, confirm.CFG["port"]), C).serve_forever, daemon=True).start()
        print("confirm origin %s on %s:%d" % (confirm.CFG["origin"], BIND, confirm.CFG["port"]), flush=True)
    if wport: WEBAPP_ORIGIN = origin(os.environ.get("WEBAPP_ORIGIN", "http://localhost:%d" % wport).rstrip("/"), not DEV)
    if wport:                                               # the operator's own web files on their own origin; signed in only on the dev stand (web_caller)
        import threading
        threading.Thread(target=ThreadingHTTPServer((BIND, wport), W).serve_forever, daemon=True).start()
        print("webapp origin on %s:%d (%s)" % (BIND, wport, "dev mock sign-in" if DEV else "signed-out only"), flush=True)
    if os.environ.get("BRAIN_OPERATOR"):                    # the worker: a thread, idle until the core setting worker_on is true
        worker.start(sys.modules[__name__], os.environ["BRAIN_OPERATOR"], float(os.environ.get("WORKER_TICK", "2")))
        if on_worker is not None: on_worker(sys.modules[__name__])
        stoppable()
    print("brain-api %s on 127.0.0.1:%d (dev mock sign-in: %s)" % (VERSION, port, "ON" if SIGNER else "off"), flush=True)
    Server((BIND, port), H).serve_forever()


if __name__ == "__main__":
    main()
