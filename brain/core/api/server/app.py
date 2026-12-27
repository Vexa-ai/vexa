"""Starts the process: settings, the pool, the listeners and the worker."""

import os
import re
import threading
from collections import namedtuple
from http.server import ThreadingHTTPServer

from core.api import ports
from core.api.connections import broker
from core.api.connections import calls
from core.api.connections import reader
from core.api.mcp import auth
from core.api.mcp import auth_tokens
from core.api.mcp import endpoint
from core.api.records import erase
from core.api.records import keys
from core.api.records import kinds
from core.api.records import listener
from core.api.records import nodes
from core.api.records import settings
from core.api.records import used
from core.api.records import write_rules
from core.api.request import caller_tokens
from core.api.request import context
from core.api.request import errors
from core.api.request import held
from core.api.request import postgres
from core.api.request import time_bound
from core.api.request import transaction
from core.api.runs import worker
from core.api.server import confirm_site
from core.api.server import dev_signin
from core.api.server import handler
from core.api.server import web_paths
from core.api.server import web_site
from core.api.server import wiring
from core.api.signin import config
from core.api.signin import confirm
from core.api.signin import accounts_for_tests
from core.api.tools import call
from core.api.tools import declared_tools
from core.api.tools import input_keys
from core.api.tools import reads
from core.api.tools import session

wiring.wire()


def origin(v, strict):
    """an origin from the environment; strict (the webapp origin runs outside the dev stand): https://<host> or refuse to start,
    so nothing ever redirects a visitor to localhost"""
    if strict and not re.match(r"^https://[a-z0-9.-]+$", v): raise SystemExit("refused: with WEBAPP_PORT set outside the dev stand, an origin must be https://<host>, not %r" % v)
    return v


class Server(ThreadingHTTPServer):
    """the API's server: a socket that a request handed on (request/held.py) stays open when the request's thread returns"""
    request_queue_size = 128       # pages that connect together: a full queue makes the client try again after a second or more

    def shutdown_request(s, request):
        if held.kept(request): return
        super().shutdown_request(request)


def stoppable():
    """SIGTERM (a roll) only sets LEAVING; worker.leave, waiting on its own thread, sees it, gives the worker's items back, lets
    what is running and being answered finish and ends the process. This thread goes on accepting requests meanwhile"""
    import signal
    def term(signum, frame): time_bound.LEAVING[0] = True
    threading.Thread(target=worker.leave, daemon=True, name="leave").start()
    signal.signal(signal.SIGTERM, term)


def named(**values):
    """the values under their names, read as attributes"""
    return namedtuple("Named", values)(**values)


def kinds_written(person, ids):
    """the kinds of these records, of those this person may see"""
    with transaction.tx(person) as c:
        return [k for (k,) in c.execute("SELECT DISTINCT kind FROM core_node_heads(%s::uuid[])", (ids,)).fetchall()]


def agent_core():
    """what the agent in runs/agent takes from the API, in one value: its threads act as a person, by the same calls as a request"""
    return named(
        Fail=errors.Fail, AGENT=context.AGENT, KIND_NAMES=kinds.KIND_NAMES, SESSION_WORKERS=context.SESSION_WORKERS, R=transaction.R, not_ended=erase.not_ended, thread_state=context.thread_state,
        take_thread_state=context.take_thread_state, core_setting=settings.core_setting, session_submission=nodes.session_submission, audience_allows=nodes.audience_allows,
        mcp=named(call_tool=call.call_tool, handle=endpoint.handle, declared=declared_tools.declared, unwrap=call.unwrap),
        toolsession=named(new_session=session.new_session, check_session=session.check_session, lease_of=session.lease_of,
                                          open_in_session=session.open_in_session, input_key_text=input_keys.input_key_text, is_read_tool=reads.is_read_tool),
        mcpauth=named(AGENT=context.CONNECTOR_CLAIM), seedkeys=keys, connections=named(door_settings=reader.door_settings, node_owner=reader.node_owner),
        worker=named(signed=broker.signed, OPENER=ports.wired().broker),
        changes=named(subscribe=lambda fn: listener.ensure(listener.dsn()).subscribe_nodes(fn), up=lambda: bool(listener.L and listener.L.up), kinds=kinds_written))


def main(on_worker=None):
    caller_tokens.PUB = caller_tokens.load_pub(os.environ["BRAIN_PUBKEY"])
    caller_tokens.configure_pq(os.environ.get("BRAIN_PUBKEY_PQ"))
    if dev_signin.DEV and os.environ.get("BRAIN_SIGNER_KEY"): caller_tokens.SIGNER = caller_tokens.load_key(os.environ["BRAIN_SIGNER_KEY"])
    if dev_signin.DEV and os.environ.get("BRAIN_SIGNER_KEY_PQ") and caller_tokens.MODE != "off": caller_tokens.SIGNER_PQ = caller_tokens.load_key(os.environ["BRAIN_SIGNER_KEY_PQ"])
    # prepared statements: the access rules' policies cost ~3 ms of planning per statement; a prepared statement plans once per
    # connection. core.caller is read at execution (set_config per transaction), so a cached plan never carries a caller.
    prep = {"prepare_threshold": 0} if os.environ.get("BRAIN_PREPARE", "1") != "0" else {}
    # the pool is this process's whole use of the database but the listener's one connection: at most BRAIN_POOL_MAX connections
    # (default 16), BRAIN_POOL_MIN kept open (default 2, never above the maximum). A shared server sets them low.
    pmax = max(1, int(os.environ.get("BRAIN_POOL_MAX", "16"))); pmin = min(pmax, max(0, int(os.environ.get("BRAIN_POOL_MIN", "2"))))
    postgres.pool = ports.wired().database.pool(os.environ["BRAIN_DSN"], pmin, pmax, dict(prep, cursor_factory=postgres.TimedCursor), write_rules.listen)
    with postgres.pool.connection() as c:                           # the operator is the database's (named at install), never an environment value
        op = c.execute("SELECT CASE WHEN to_regprocedure('core_operator()') IS NULL THEN NULL ELSE core_operator() END").fetchone()[0]
    if op is None: raise SystemExit("refused: the database names no operator (install it first: migrate names the first admin)")
    keys.OPERATOR = str(op)
    ThreadingHTTPServer.request_queue_size = 256         # the stdlib default backlog (5) resets connections under 64 concurrent callers
    BIND = os.environ.get("BIND_HOST", "127.0.0.1")   # deploy/ sets 0.0.0.0 inside the pod
    port = int(os.environ.get("API_PORT", "18640"))
    wport = int(os.environ.get("WEBAPP_PORT", "0") or 0)
    web_paths.SELF_API = os.environ.get("BRAIN_SELF_API", "http://127.0.0.1:%d" % port)
    settings.PANEL_ORIGIN = origin(os.environ.get("PANEL_ORIGIN", "http://localhost:%d" % port).rstrip("/"), wport and not dev_signin.DEV)
    web_paths.pages_apart(web_paths.PAGES_HOST, settings.PANEL_ORIGIN)
    config.CFG = config.configure()                          # Google sign-in: None (off) unless BRAIN_GOOGLE_CLIENT_ID; unsafe settings refuse start
    auth_tokens.CFG = auth.configure(config.CFG)              # the MCP connector's sign-in: on with Google sign-in (BRAIN_MCP_OAUTH=0: off)
    calls.CFG = calls.configure()                # the credential broker: None (off) unless BRAIN_BROKER; needs sign-in
    accounts_for_tests.start_sweep()                                     # the test people's hour (off unless BRAIN_TEST_E2E_PERSON) and the own-delete sweep
    confirm.CFG = confirm.configure(config.CFG)              # the confirm origin: None (off) unless CONFIRM_ORIGIN; needs sign-in
    if confirm.CFG:                                         # its own listener: the confirm view, its sign-in, POST /v1/confirm (nothing else)
        import threading
        threading.Thread(target=ThreadingHTTPServer((BIND, confirm.CFG["port"]), confirm_site.C).serve_forever, daemon=True).start()
        print("confirm origin %s on %s:%d" % (confirm.CFG["origin"], BIND, confirm.CFG["port"]), flush=True)
    if wport: web_paths.WEBAPP_ORIGIN = origin(os.environ.get("WEBAPP_ORIGIN", "http://localhost:%d" % wport).rstrip("/"), not dev_signin.DEV)
    if wport:                                               # the operator's own web files on their own origin; signed in only on the dev stand (web_caller)
        import threading
        threading.Thread(target=ThreadingHTTPServer((BIND, wport), web_site.W).serve_forever, daemon=True).start()
        print("webapp origin on %s:%d (%s)" % (BIND, wport, "dev mock sign-in" if dev_signin.DEV else "signed-out only"), flush=True)
    if os.environ.get("BRAIN_OPERATOR"):                    # the worker: a thread, idle until the core setting worker_on is true
        worker.start(os.environ["BRAIN_OPERATOR"], float(os.environ.get("WORKER_TICK", "2")))
        if on_worker is not None: on_worker(agent_core())
    used.start()                                            # openings of records counted once a minute (records/used.py)
    stoppable()                                             # SIGTERM ends the process in order, with or without the worker
    print("brain-api %s on 127.0.0.1:%d (dev mock sign-in: %s)" % (endpoint.VERSION, port, "ON" if caller_tokens.SIGNER else "off"), flush=True)
    Server((BIND, port), handler.H).serve_forever()


if __name__ == "__main__":
    main()
