"""Who is asking: a token or a session, and what each may reach."""

from urllib.parse import parse_qs, urlparse

from core.api.connections import calls
from core.api.connections import own_apps
from core.api.connections import connect_page
from core.api.oauth import auth
from core.api.oauth import tokens
from core.api import erase
from core.api.records import writers
from core.api.request import caller_tokens
from core.api.request import context
from core.api.request import errors
from core.api.signin import config
from core.api.signin import pair_pages
from core.api.signin import session as signin_session
from core.api.signin import step_up

class Caller:
    """The part of the handler that says who is asking."""

    def caller(s, required=True, session=False, connector=False):
        context.AGENT.seen = {}   # each person's erase receipt and end are read once while deciding (person_state)
        try:
            h = s.headers.get("Authorization", "")
            if connector and h.startswith("Bearer vxa."):
                # connector: only the doors that ask for it (/mcp, the test-account doors), a token from the MCP connector's sign-in
                # (mcp/tokens.py), its person still admitted; the agent claim "connector" (the same refusals as a browser session)
                me = tokens.bearer_caller(h[7:].strip())
                if not me: raise errors.Fail(401, "the connector token is not valid, expired or no longer admitted")
                context.AGENT.cred = ("c", tokens.claims(h[7:].strip()))   # the test-account doors tell an owner's token from a test token
                erase.not_ended(me); s._agent = context.AGENT.v = context.CONNECTOR_CLAIM; context.AGENT.signed = True; return me
            if not h.startswith("Bearer "):
                # session: a door that reads one, and no Authorization header at all: the sign-in cookie (signin/session.py),
                # with the agent claim "browser" (no vouch, no limits, releases or caps, nothing landed on "all")
                me = signin_session.session_caller(s) if session and not h else None
                if me:
                    erase.not_ended(me); s._agent = context.AGENT.v = context.BROWSER_CLAIM
                    context.AGENT.elevated = me if step_up.elevated(context.AGENT.cred[1], me) else None   # a stepped-up session only
                    context.AGENT.signed = True
                    return me
                if required: raise errors.Fail(401, "no signed statement of who is calling")
                return None
            c, why = caller_tokens.check(caller_tokens.PUB, h[7:].strip())
            if not c: raise errors.Fail(401, "the signed statement is refused: " + why if why else "the signed statement is forged, malformed or expired")
            if writers.sealed_identity(c): raise errors.Fail(401, "a sealed automation's identity signs nothing: only the worker acts as it")
            if str(c) == writers.worker_identity(): raise errors.Fail(401, "the worker's identity signs nothing: only brain-api's own worker acts as it")
            erase.not_ended(erase.not_erased(c))
            s._agent = caller_tokens.agent_of(h[7:].strip()); context.AGENT.v = s._agent
            if s._agent == context.TASK_AGENT:   # a task never runs unbounded
                context.AGENT.bound = context.task_bound(h[7:].strip())
                if not context.AGENT.bound: raise errors.Fail(401, "a task token carries no valid bound")
            context.AGENT.signed = True   # statement timing is answered only to a caller signed in here (stmt_timing)
            return c
        finally: context.AGENT.seen = None
    def auth(s, m, p, q):                          # off: any undeclared path. State vxm_: the MCP sign-in; vxc_: a connection's consent
        if tokens.CFG and p == "/api/auth/callback/google" and auth.is_mine(q): return auth.callback(s, q)
        if calls.CFG and p == "/api/auth/callback/google" and calls.is_connect(q): return connect_page.callback(s, q)
        if p == own_apps.CALLBACK: return own_apps.callback(s, q) if calls.CFG and config.CFG else s.at_api(m, p, q)   # a person's own OAuth app's return
        if config.CFG and m == "POST" and p in ("/api/auth/delete", "/api/auth/delete/cancel"):
            # The normal parser drops empty values. Only an absent expectation may
            # go without the check, so duplicates are refused even when one is blank.
            expected = parse_qs(urlparse(s.path).query, keep_blank_values=True).get("expect")
            if expected is not None:
                q = dict(q, expect=expected)
        return signin_session.answer(s, m, p, q) if config.CFG else s.at_api(m, p, q)
    def auth_added(s, m, p, q):   # a provider the operator added (config.added_path); none: any undeclared path
        return signin_session.answer(s, m, p, q) if config.added_path(p) else s.at_api(m, p, q)
    def pair(s, m, p, q):   # sign in with a code (pair_pages.pair_answer); off: the front end, or any undeclared path
        if config.CFG: return pair_pages.pair_answer(s, m, p, q)
        return s.shell(m, p, q) if p.startswith("/panel/") else s.at_api(m, p, q)
