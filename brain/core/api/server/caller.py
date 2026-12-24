"""Who is asking: a token or a session, and what each may reach."""

import base64
import hashlib
import hmac
import json
import psycopg
import time
from urllib.parse import parse_qs, urlparse

from core.api.connections import calls
from core.api.connections import own_apps
from core.api.connections import press
from core.api.mcp import auth
from core.api.mcp import auth_tokens
from core.api.records import erase
from core.api.records import keys
from core.api.records import writers
from core.api.request import caller_tokens
from core.api.request import context
from core.api.request import errors
from core.api.request import transaction
from core.api.signin import config
from core.api.signin import pair_pages
from core.api.signin import sealed_values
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
                # (mcp/auth_tokens.py), its person still admitted; the agent claim "connector" (the same refusals as a browser session)
                me = auth_tokens.bearer_caller(h[7:].strip())
                if not me: raise errors.Fail(401, "the connector token is not valid, expired or no longer admitted")
                context.AGENT.cred = ("c", auth_tokens.claims(h[7:].strip()))   # the test-account doors tell an owner's token from a test token
                erase.not_ended(me); s._agent = context.AGENT.v = context.CONNECTOR_CLAIM; context.AGENT.signed = True; return me
            if not h.startswith("Bearer "):
                # session: a door that reads one, and no Authorization header at all: the sign-in cookie (signin/session.py),
                # with the agent claim "browser" (no vouch, no limits, releases or caps, nothing landed on "all")
                me = signin_session.session_caller(s) if session and not h else None
                if me:
                    context.AGENT.cred = ("s", sealed_values.unseal(config.CFG["k_session"], signin_session.cookies(s).get(config.CFG["session_cookie"]) or ""))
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
                if not transaction.bounded_core(): raise errors.Fail(503, "this brain's core cannot bound a task yet (schema step 23)")
            context.AGENT.signed = True   # statement timing is answered only to a caller signed in here (stmt_timing)
            return c
        finally: context.AGENT.seen = None
    def auth(s, m, p, q):                          # off: any undeclared path. State vxm_: the MCP sign-in; vxc_: a connection's consent
        if auth_tokens.CFG and p == "/api/auth/callback/google" and auth.is_mine(q): return auth.callback(s, q)
        if calls.CFG and p == "/api/auth/callback/google" and calls.is_connect(q): return press.callback(s, q)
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
    def v_who(s, m, parts, q, me):
        """who a Person is, as far as trust goes (for a page's trust checks): {is_operator: the person is the operator (the install's
        own, core_operator; a member stepped up is a session, not
        a person), in_operator_group: the person is a member of the operator's group (core_operator_member: membership only, never
        a session's elevation; an agent's token acts for its person, so its writes carry that person), email_verified_matches:
        with ?email, whether the newest address a sign-in verified for the person (the verified_email fact, source signin, by the
        operator, on the operator's identity:<person>: new_account.verified_email) is that one, null when none was verified or no email
        was asked}. It never answers an address. Any signed-in caller; a task (a bounded session) 403; ?email only the operator (a
        member stepped up: core_is_operator) or the person themself, anyone else 403, so a guessed address is never confirmed past the
        caller's rights. Read only, under the operator's own transaction; nothing is stored."""
        if s._agent == context.TASK_AGENT or getattr(context.AGENT, "bound", None): raise errors.Fail(403, "a task may not ask who a person is")
        person = transaction.U(q.get("person", [None])[0], "person")
        email = q.get("email", [None])[0]
        if email is not None and (not isinstance(email, str) or not 3 <= len(email) <= 320 or "@" not in email):
            raise errors.Fail(400, "email: one address")
        op = str(keys.OPERATOR)
        if email is not None and str(me) != person:    # a verified address is confirmed only to the operator, or to its owner
            try:
                with transaction.tx(me) as c: mine = c.execute("SELECT core_is_operator(%s::uuid)", (str(me),)).fetchone()[0]
            except psycopg.Error as e: raise errors.db_fail(e, me, []) from e
            if mine is not True: raise errors.Fail(403, "only the operator asks whether a person's verified address is one named")
        try:
            with transaction.tx(op) as c:
                member = c.execute("SELECT core_operator_member(%s::uuid)", (person,)).fetchone()[0] is True
                f = None
                if email is not None:
                    f = c.execute("SELECT body FROM fact WHERE node = %s AND source = 'signin' AND by = %s AND body->>'kind' = 'verified_email' "
                                  "ORDER BY id DESC LIMIT 1", (keys.key_id(op, "identity:" + person), op)).fetchone()
        except psycopg.Error as e: raise errors.db_fail(e, me, []) from e
        match = None
        if f:
            fb = json.loads(f[0]) if isinstance(f[0], str) else f[0]
            got = fb.get("email") if isinstance(fb, dict) else None
            if isinstance(got, str) and got.strip(): match = got.strip().lower() == email.strip().lower()
        return s.send(200, {"is_operator": person == op, "in_operator_group": member, "email_verified_matches": match})
    def who_key(s):
        k = (config.CFG or {}).get("k_who")
        if not k: raise errors.Fail(503, "no sign-in key here: who-attest is off")
        return k
    def v_who_attest(s, m, parts, q, me):
        """GET /v1/who-attest?email=&record=&ctx=: the signed-in person's own statement that a sign-in verified this address
        for them, bound to a record and an opaque ctx (up to 256 characters, never read here), for 24 h. Signed with the sign-in's subkey
        k_who (HMAC of the session key with its own label). Only the person themself, never a task (a bounded session), and only for
        their newest verified address (the verified_email fact new_account.verified_email writes); anything else 403. Nothing is stored."""
        if getattr(s, "_agent", None) == context.TASK_AGENT or getattr(context.AGENT, "bound", None): raise errors.Fail(403, "a task may not attest an address")
        k = s.who_key()
        email, ctx = q.get("email", [None])[0], q.get("ctx", [""])[0]
        record = transaction.U(q.get("record", [None])[0], "record")
        if not isinstance(email, str) or not 3 <= len(email) <= 320 or "@" not in email: raise errors.Fail(400, "email: one address")
        if not isinstance(ctx, str) or len(ctx) > 256: raise errors.Fail(400, "ctx: up to 256 characters")
        op, person = str(keys.OPERATOR), str(me)
        try:
            with transaction.tx(op) as c:
                f = c.execute("SELECT body FROM fact WHERE node = %s AND source = 'signin' AND by = %s AND body->>'kind' = 'verified_email' "
                              "ORDER BY id DESC LIMIT 1", (keys.key_id(op, "identity:" + person), op)).fetchone()
        except psycopg.Error as e: raise errors.db_fail(e, me, []) from e
        fb = (json.loads(f[0]) if isinstance(f[0], str) else f[0]) if f else None
        got = fb.get("email") if isinstance(fb, dict) else None
        if not (isinstance(got, str) and got.strip() and got.strip().lower() == email.strip().lower()):
            raise errors.Fail(403, "that is not the address a sign-in last verified for you")
        now = int(time.time())
        claims = {"v": 1, "person": person, "email": got.strip().lower(), "record": record, "ctx": ctx, "iat": now, "exp": now + context.WHO_ATTEST_S}
        body = sealed_values.b64e(json.dumps(claims, separators=(",", ":"), sort_keys=True).encode())
        return s.send(200, {"statement": body + "." + hmac.new(k, body.encode(), hashlib.sha256).hexdigest(), "exp": claims["exp"]})
    def v_who_verify(s, m, parts, q, me):
        """POST /v1/who-verify {statement, record}: whether a statement from who-attest is genuine, unexpired, bound to this
        record, and the caller may change the record (core_may_change, in the caller's own transaction). -> {genuine: true, person,
        email, ctx}, or {genuine: false} with no reason. Any signed-in caller but a task (a bounded session, 403); nothing is stored or logged."""
        if getattr(s, "_agent", None) == context.TASK_AGENT or getattr(context.AGENT, "bound", None): raise errors.Fail(403, "a task may not verify an address")
        b = s.jbody()
        if not isinstance(b, dict) or set(b) - {"statement", "record"}: raise errors.Fail(400, "the body is {statement, record}")
        record = transaction.U(b.get("record"), "record")
        k, st, no = s.who_key(), b.get("statement"), {"genuine": False}
        if not isinstance(st, str) or len(st) > 4096 or st.count(".") != 1: return s.send(200, no)
        body, mac = st.split(".")
        if not (body.isascii() and mac.isascii()) or not hmac.compare_digest(hmac.new(k, body.encode(), hashlib.sha256).hexdigest(), mac): return s.send(200, no)   # a non-ASCII str would raise
        try: cl = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        except (ValueError, TypeError): return s.send(200, no)
        now = int(time.time())
        if not (isinstance(cl, dict) and cl.get("v") == 1 and isinstance(cl.get("exp"), int) and isinstance(cl.get("iat"), int)
                and cl["iat"] - 60 <= now < cl["exp"] and cl["exp"] - cl["iat"] <= context.WHO_ATTEST_S and cl.get("record") == record): return s.send(200, no)
        try:
            with transaction.tx(me) as c: may = c.execute("SELECT core_may_change(%s::uuid)", (record,)).fetchone()[0] is True
        except psycopg.Error: may = False
        if not may: return s.send(200, no)
        return s.send(200, {"genuine": True, "person": cl.get("person"), "email": cl.get("email"), "ctx": cl.get("ctx")})
