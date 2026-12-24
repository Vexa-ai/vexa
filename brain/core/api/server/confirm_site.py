"""The confirm page on its own origin."""

import time
import traceback
from urllib.parse import parse_qs, unquote, urlparse

from core.api.request import context
from core.api.request import errors
from core.api.server import counters
from core.api.server import handler
from core.api.server import routes
from core.api.signin import confirm

class C(handler.H):
    """The confirm origin: its own listener on CONFIRM_PORT, its own rows (routes.CROUTES), its own cookie (signin/confirm.py).
    Serves only the fixed confirm view, its sign-in and sign-out, and POST /v1/confirm; never the main origin's rows, /mcp, the other
    /v1 doors or the path map. No bearer, connector, main-origin or dev cookie is read here."""
    server_version = "brain-api-confirm/0.1"

    def do_OPTIONS(s): s.send(404, {"error": "no such path"}, headers=confirm.OWN)

    def route(s, m):
        s._rid, s._status, t0 = counters.new_rid(), 0, time.monotonic(); s._agent = None; context.AGENT.v = None; context.AGENT.bound = None; context.AGENT.limited = None; context.AGENT.cred = None; context.AGENT.elevated = None; context.AGENT.klass = None   # never a task bound on the confirm origin
        context.AGENT.tool = None   # a tools/call names its tool on the log line
        context.AGENT.session = None; context.AGENT.roles = ()   # the tool session (its lease stamps the cause), the caller's roles (inbox)
        context.AGENT.db = [0.0, 0]   # as handler.H.route
        context.AGENT.signed = False; context.AGENT.timed = None         # statement timing: not on the confirm origin
        try:
            u = urlparse(s.path); p = u.path; q = parse_qs(u.query)
            if "\x00" in unquote(s.path): raise errors.Fail(400, "a NUL character is not allowed")
            return getattr(s, (routes.pick(routes.CROUTES, m, p) or routes.CROOT).run)(m, p, q)
        except errors.Fail as f:
            s.send(f.status, dict({"error": f.msg}, **f.extra), headers=confirm.OWN)
        except Exception:
            traceback.print_exc(); s.send(500, {"error": "server error"}, headers=confirm.OWN)
        finally:
            counters.record("confirm " + counters.call_name(m, urlparse(s.path).path), s._status, (time.monotonic() - t0) * 1000, s._rid, context.AGENT.db)
            context.AGENT.db = None

    def c_view(s, m, p, q): return confirm.at_view(s, m, p, q)
    def c_confirm(s, m, p, q): return confirm.at_confirm(s, m, p, q)
    def c_auth(s, m, p, q): return confirm.at_auth(s, m, p, q)
    def c_none(s, m, p, q): return confirm.at_none(s, m, p, q)
