"""One HTTP request, from its first line to its answer."""

import gzip
import io
import json
import os
import re
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, unquote, urlparse

from core.api.oauth import auth
from core.api.oauth import tokens
from core.api.mcp import endpoint
from core.api.mcp import live_sessions
from core.api.records import operations
from core.api.request import context
from core.api.request import errors
from core.api.request import statement_times
from core.api.request import time_bound
from core.api.request import transaction
from core.api.server import caller
from core.api.server import who
from core.api.server import doors as server_doors
from core.api.server import counters
from core.api.server import ready
from core.api.server import routes
from core.api.pages import serve
from core.api.server import waiting
from core.api.pages import web_paths
from core.api.signin import config
from core.api.tools import inbox
from core.api.tools import session as tools_session



# ---- HTTP ----------------------------------------------------------------------------------------------------------------
# Requests at work at once: above the pool they wait their turn for a connection, as a page's many requests do; at AT_WORK_MAX, the
# number server/app.py's listener also gives its queue, one more is answered 503 with Retry-After. /readyz and the stream are answered
# at the cap: the probe must see a busy process, and a stream's thread returns when the stream is handed on.
AT_WORK_MAX = 256
AT_WORK, AT_WORK_LOCK = [0], threading.Lock()
AT_WORK_FREE = ("/readyz", "/v1/stream")


class H(caller.Caller, who.Who, serve.Sites, server_doors.Calls, routes.test_doors.TestDoors, BaseHTTPRequestHandler):
    server_version = "brain-api/0.1"
    timeout = 30   # seconds a read of the request may wait for the client; a silent one is let go
    sys_version = ""

    def log_message(s, fmt, *a): pass   # the request line carries paths and queries; counters.py writes one JSON line per call instead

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
        # are read as one list, and its no-store wins, so a file sent with both is fetched again on every load
        s.send_header("X-Content-Type-Options", "nosniff")
        t0 = getattr(s, "_t0", None)   # the request's time in this process up to its answer (nothing more named)
        if t0 is not None:
            wanted = status < 400 and getattr(context.AGENT, "signed", False) is True and getattr(s, "headers", None) is not None and statement_times.timing_wanted(s.headers)
            more = (statement_times.stmt_timing() + ", " + statement_times.db_timing()).strip(", ") if wanted else ""
            s.send_header("Server-Timing", "app;dur=%.1f" % ((time.monotonic() - t0) * 1000) + (", " + more if more else ""))
            if wanted: s.send_header("Preference-Applied", statement_times.TIMING_PREF)
        if not any(k.lower() == "cache-control" for k, _ in headers): s.send_header("Cache-Control", "no-store")
        for k, v in headers: s.send_header(k, v)
        if getattr(s, "session_renewed", None): s.send_header(*s.session_renewed)   # a session in use, sealed again (signin/session.py renewed)
        s.end_headers(); s.wfile.write(b)
        s._status = status   # only once the answer went out; a client gone before that is "dropped" (counters.py)

    def jbody(s):
        cl = s.headers.get("Content-Length") or "0"
        if not re.fullmatch(r"[0-9]{1,12}", cl): s.close_connection = True; raise errors.Fail(400, "Content-Length is digits")
        n, cap = int(cl), (config.CFG or {}).get("open_body", operations.BODY_MAX) if getattr(context.AGENT, "limited", None) else operations.BODY_MAX
        if n > cap: s.close_connection = True; raise errors.Fail(413, "the request body is over %d bytes" % cap)
        if not n: return {}
        try: b = json.loads(s.rfile.read(n))
        except ValueError as exc: raise errors.Fail(400, "body is not JSON") from exc
        if not isinstance(b, dict): raise errors.Fail(400, "the request body is a JSON object")
        return b

    def do_GET(s): s.held("GET")
    def do_POST(s): s.held("POST")
    def do_PUT(s): s.held("PUT")
    def do_DELETE(s): s.held("DELETE")

    def held(s, m):
        """the request is counted while route() answers it, on every origin (C and W have their own route), so a roll does
        not cut it. A held MCP stream is not: its thread returns at the handover to the stream hub"""
        counted = urlparse(s.path).path not in AT_WORK_FREE
        if counted:
            with AT_WORK_LOCK:
                full = AT_WORK[0] >= AT_WORK_MAX
                if not full: AT_WORK[0] += 1
            if full:
                s.close_connection = True
                return s.send(503, {"error": "busy: %d requests at work, retry" % AT_WORK_MAX}, headers=[("Retry-After", "1")])
        time_bound.REQS.add(s)
        try: s.route(m)
        finally:
            if s.later is None: time_bound.REQS.discard(s)
            if counted:
                with AT_WORK_LOCK: AT_WORK[0] -= 1

    def send_error(s, code, message=None, explain=None):
        """http.server's own refusals (unknown method 501, URL too long 414, bad request line 400) in the usual JSON shape"""
        s.close_connection = True
        try: s.send(code, {"error": {501: "method not allowed", 414: "the URL is too long"}.get(code, "bad request")})
        except Exception: pass

    def do_OPTIONS(s):
        """CORS preflight for the webapp's /api/* calls only (its sandboxed page has origin null and sends Content-Type)"""
        if not urlparse(s.path).path.startswith("/api/"): return s.send(404, {"error": "no such path"})
        s.send(204, raw=b"", headers=[("Access-Control-Allow-Origin", "*"), ("Access-Control-Allow-Methods", "GET, POST"),
                                     ("Access-Control-Allow-Headers", "Content-Type")])

    def begin(s, timing=True):
        """the state every request starts from, on either origin: the caller's identity and rights, cleared; the request's
        one time bound from now; statement timing only where `timing` is on. Returns the start time."""
        s._rid, s._status, t0 = counters.new_rid(), 0, time.monotonic(); s._agent = s._me = None; context.AGENT.v = None; context.AGENT.bound = None; context.AGENT.limited = None; context.AGENT.cred = None; context.AGENT.elevated = None; context.AGENT.klass = None
        context.AGENT.t0 = s._t0 = t0   # the request's one time bound runs from here (left(), Slot)
        context.AGENT.tool = None   # a tools/call names its tool on the log line
        context.AGENT.session = None; context.AGENT.roles = ()   # the tool session (its lease stamps the cause), the caller's roles (inbox)
        context.AGENT.db = [0.0, 0]   # its database time and transactions (db_time), on its log line
        context.AGENT.stmts = {} if timing else None; context.AGENT.signed = False   # statement timing: its statements by name (stmt_time), and whether caller() signed it in
        context.AGENT.timed = {} if timing and getattr(s, "headers", None) is not None and statement_times.timing_wanted(s.headers) else None   # db_timed
        return t0

    def route(s, m):
        """every request on this origin: counted per call name and logged as one JSON line (counters.py)"""
        s.begin()
        try: s._route(m)
        finally:
            if s.later is None: s.noted()

    def noted(s):
        """the request's one log line, once it is answered"""
        counters.record(counters.call_name(s.command, urlparse(s.path).path), s._status, (time.monotonic() - s._t0) * 1000, s._rid, context.AGENT.db,
                   getattr(context.AGENT, "tool", None))
        context.take_timing_state(None)

    later = None                # a reader that waits (server/waiting.py): this request's thread returns, and another gives the answer

    def finish(s):
        super().finish()
        if s.later is not None: waiting.take(s.later)      # the thread's last act: from here the request is another's

    def answer_later(s, status, obj):
        """answers a request whose thread is gone, on the thread that has the answer: the same headers, the same log line, and the
        socket is closed as the server would have"""
        try:
            s.wfile = io.BytesIO(); s.send(status, obj)
            s.connection.sendall(s.wfile.getbuffer())   # its timeout bounds the whole answer, where a file's bounds each piece
        except OSError: s._status = 0          # the client is gone
        finally:
            s.noted(); time_bound.REQS.discard(s)
            for end in (s.wfile.close, lambda: s.connection.shutdown(socket.SHUT_WR), s.connection.close):
                try: end()
                except OSError: pass

    def _route(s, m):
        """the served doors come from ONE table each (ROUTES, then V1 under /v1, then ROOT); nothing is dispatched past them"""
        try:
            u = urlparse(s.path); p = u.path; q = parse_qs(u.query)
            if "\x00" in unquote(s.path): raise errors.Fail(400, "a NUL character is not allowed")
            r = routes.pick(routes.ROUTES, m, p)
            if r: return getattr(s, r.run)(m, p, q)
            v = re.match(r"^/(v\d+)(/.*)?$", p)
            if not v: return getattr(s, routes.ROOT.run)(m, p, q)
            if v.group(1) != endpoint.VERSION: raise errors.Fail(400, "this brain speaks %s; a caller built for %s is refused" % (endpoint.VERSION, v.group(1)))
            parts = [x for x in (v.group(2) or "/").split("/") if x]
            call = parts[0] if parts else ""
            d = routes.door(m, call, parts, ("none", "optional"))
            if d: return getattr(s, d.run)(m, parts, q, None)
            d = routes.door(m, call, parts, ("required", "connector", "session"))
            name = d.name if d else call
            if d and d.auth == "session" and not s.own_site():   # "session": the sign-in cookie from this site itself, checked before any credential is read
                raise errors.Fail(403, "this door reads the sign-in cookie from this site only: its Origin, Sec-Fetch-Site same-origin, "
                                "no Authorization header")
            me = s.caller(session=True, connector=bool(d) and d.auth == "connector")   # "connector": also the MCP connector's token
            s._me = me     # who is signed in now: a write's `expect` is held against it (doors.py wbody)
            if d: return getattr(s, d.run)(m, parts, q, me)
            raise errors.Fail(404, "no such call")
        except errors.Fail as f:
            s.send(f.status, dict({"error": f.msg}, **f.extra))
        except Exception as e:
            errors.log_fault("a request", e); s.send(500, {"error": "server error"})

    # ---- the doors under /v1 (rows of V1): (m, parts, q, me); me is None for a door that needs no token
    def at_healthz(s, m, p, q): return s.send(200, {"ok": True, "version": endpoint.VERSION, "build": os.environ.get("BRAIN_BUILD", "")})   # deploy probe: the process is up
    def at_readyz(s, m, p, q): return s.send(*ready.readyz())                                 # deploy probe: database reachable, schema as expected
    def at_ops(s, m, p, q): return counters.serve(s)   # operator only; anyone else 404 (counters.py)
    def at_api(s, m, p, q):   # the webapp's own API paths: declared routes (web.route:<METHOD path>)
        r = web_paths.web_route(m, p)                          # no caller on this origin: the sandboxed page sends no cookie or token
        return s.send(r[0], r[1], headers=[("Access-Control-Allow-Origin", "*")])

    def mcp(s, m, p=None, q=None):
        """the MCP face (mcp/endpoint.py): same caller check, same functions as the REST face"""
        q = parse_qs(urlparse(s.path).query)
        coll = {transaction.U(x, "collection") for v in q.get("collections", []) for x in v.split(",") if x} or None   # only these parents' tools
        try: me = s.caller(connector=True) if m == "POST" or (m == "GET" and "text/event-stream" in s.headers.get("Accept", "")) else None
        except errors.Fail as f:                                    # RFC 9728 § 5.1: the 401 names where a connector signs in
            if f.status != 401 or not tokens.CFG: raise
            bad = "invalid_token" if s.headers.get("Authorization") else None
            return s.send(401, {"error": f.msg}, headers=[auth.challenge(tokens.CFG, bad)])
        # the session (tools/session.py): the id initialize handed out, sent back on every request.
        # Another caller's session, or one that is gone, answers 404.
        session = s.headers.get(tools_session.SESSION_HEADER)
        if session is not None and me is not None:
            session = tools_session.check_session(me, session)
        context.AGENT.session = session if me is not None else None   # tx() passes it to the core as core.session
        context.AGENT.roles = inbox.roles_of(me, s.headers.get(inbox.ROLES_HEADER)) if me is not None else ()   # the inbox block's roles
        if m == "GET" and "text/event-stream" in s.headers.get("Accept", ""):
            return live_sessions.sse(s, me, coll, session)            # tools/list_changed
        if m != "POST": return s.send(405, {"error": "POST JSON-RPC to /mcp, or GET with Accept: text/event-stream"}, headers=[("Allow", "GET, POST")])
        msg = s.jbody()                                              # one JSON-RPC object: jbody refuses a batch (an array)
        started = []
        if msg.get("method") == "initialize" and msg.get("id") is not None:
            session = tools_session.new_session(me)                # a new session for each initialize
            started = [(tools_session.SESSION_HEADER, session)]
        r = endpoint.handle(me, msg, coll, session)
        return s.send(200, r, headers=started) if r is not None else s.send(202, raw=b"", ctype="application/json")
