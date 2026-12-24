"""What is known of the caller for this request's thread: the session's class, its agent and its bounds."""

import json
import os
import threading

from core.api.request import above
from core.api.request import caller_tokens

SESSION_WORKERS: dict = {}


def thread_state():
    """what a thread that works for the current request carries (toolsession.run_reads): the caller's claims and credential, a
    task's bound, the request's arrival, its tool session and roles, its request id and dry run, the worker's cause and run_as"""
    return (getattr(AGENT, "v", None), getattr(AGENT, "bound", None), getattr(AGENT, "limited", None), getattr(AGENT, "cred", None),
            getattr(AGENT, "t0", None), getattr(AGENT, "session", None), getattr(AGENT, "roles", ()), getattr(AGENT, "rid", None),
            getattr(AGENT, "dry", False), getattr(LOCAL, "cause", None), getattr(LOCAL, "run_as", None), getattr(AGENT, "elevated", None))


def take_thread_state(state, db=None):
    """this thread works for the request whose thread_state() is `state` (None: for no request); db: its own database time"""
    (AGENT.v, AGENT.bound, AGENT.limited, AGENT.cred, AGENT.t0, AGENT.session, AGENT.roles, AGENT.rid, AGENT.dry,
     LOCAL.cause, LOCAL.run_as, AGENT.elevated) = state or (None, None, None, None, None, None, (), None, False, None, None, None)
    AGENT.db = db


def timing_state():
    """what the request's one log line and its timing headers are made from: kept with thread_state() when another thread answers"""
    return (getattr(AGENT, "db", None), getattr(AGENT, "stmts", None), getattr(AGENT, "signed", False), getattr(AGENT, "timed", None), getattr(AGENT, "tool", None))


def take_timing_state(state):
    """this thread notes for the request whose timing_state() is `state` (None: for no request)"""
    AGENT.db, AGENT.stmts, AGENT.signed, AGENT.timed, AGENT.tool = state or (None, None, False, None, None)


def elevated_for(caller):
    """This request's caller is stepped up, and the transaction is its own. AGENT.elevated names the caller of a sign-in session with a
    live step-up stamp; nothing else sets it. Never true for a connector token, a bearer, a test or paired session, an automation's step, or a
    transaction the API opens as anyone else (the operator's own identity needs no mark). The mark names the caller, so core_is_operator
    counts it for that id alone."""
    e = getattr(AGENT, "elevated", None)
    return bool(e) and caller is not None and str(caller) == e


def fenced(caller):
    """An open session writing as itself (AGENT.limited): its write budget (records/budget.py) and its fence (open_guard) hold, unless
    that session is stepped up, which an open session may do only when the operator invited it and it holds the operator's role. Everything
    else that reads AGENT.limited (the body cap, the broker, the queues) is not changed by a step-up"""
    me = str(caller)
    return getattr(AGENT, "limited", None) == me and not elevated_for(me)


def session_class(caller):
    """The one class of the session that writes as caller, by which the database reads the declared write rules. Only from what the API
    itself found out (the worker's thread, the verified credential), never from a body, a header, a tool or a package. An open person's
    MCP connector is "connector" only while it passes connector_files; one that fails it is "open"."""
    if getattr(LOCAL, "cause", None): return "automation"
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


def acting(caller):
    """Who acts in a transaction of this thread and how they came in, as the database's core_act takes it. Made only of what the API
    itself found out: the verified credential, the worker's own thread, the deployment. What does not hold is left out; what contradicts
    itself (a run that is also bound to a task's end), and nobody at all, the database refuses:
      caller, class   who signs the writes, and the class of the session (session_class);
      until           when a task's right ends;
      run             the run a step belongs to: only the worker's thread has one;
      session         the tool session the request carries: a write in a session with a lease has it as its cause;
      broker          the deploy's broker"""
    run = getattr(LOCAL, "cause", None)
    said = {"caller": str(caller) if caller else None, "class": session_class(caller), "until": getattr(AGENT, "bound", None), "run": json.loads(run) if run else None,
            "session": getattr(AGENT, "session", None), "broker": BROKER_IDENTITY_ENV}
    return {k: v for k, v in said.items() if v}


def connector_files(caller):
    """An open person's MCP connector token, writing as itself, whose person passes the very test a cookie session must pass to step up
    (step_up.open_may_step_up: invited or named by the operator, and holding the operator's role; read again on every request, any fault
    False). For such a caller open_guard lifts one fence only: filing (in) into a collection others hold. Budget, grants, member links, the
    key-space check, the body cap, the broker and the queues stay as for any open person. Never an elevation: elevated_for stays false, so
    core_is_operator does not count it. Each filing it lets through is recorded (connector_record)"""
    me, cred = str(caller), getattr(AGENT, "cred", None)
    if getattr(AGENT, "v", None) != CONNECTOR_CLAIM or getattr(AGENT, "limited", None) != me or elevated_for(me): return False
    if not (isinstance(cred, tuple) and len(cred) == 2 and cred[0] == "c" and isinstance(cred[1], dict)): return False
    d = cred[1]
    if d.get("m") != "c" or d.get("p") != me: return False
    return above.step_up.open_may_step_up(me, d.get("e"), d.get("u"))


AGENT = threading.local(); AGENT.v = None   # the request's `agent` claim, read by the write operations
# bound: a task token's end (ISO time). limited: an open person's id. cred: the caller's own credential, ("s", session fields) or ("c",
# connector claims). elevated: the stepped-up caller's id (elevated_for)
AGENT.bound = None; AGENT.limited = None; AGENT.cred = None; AGENT.elevated = None
TASK_AGENT, BOUND_MAX_S = "task", 3 * 3600  # the database refuses a bound past or over 3 h away too (core_bounded_until)
WHO_ATTEST_S = 24 * 3600                    # a statement of who the caller is holds for 24 h at most


def task_bound(token):
    """-> the `bound` claim of a verified task token as an ISO time the core accepts, or None when it is missing or out of range"""
    import datetime
    try: v = json.loads(caller_tokens.b64d(token.split(".")[0])).get("bound")
    except Exception: return None
    if not isinstance(v, str) or len(v) > 40: return None
    try: t = datetime.datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError: return None
    if t.tzinfo is None: return None
    left = (t - datetime.datetime.now(datetime.timezone.utc)).total_seconds()
    return t.isoformat() if 0 < left <= BOUND_MAX_S else None


BROKER_IDENTITY_ENV = os.environ.get("BRAIN_BROKER_IDENTITY") or None   # the deploy's own broker, for when no setting names one
BROWSER_CLAIM = "browser"   # the `agent` claim a session's calls carry (server.AGENT): its refusals are the agent refusals
LOCAL = threading.local()
CONNECTOR_CLAIM = "connector"
