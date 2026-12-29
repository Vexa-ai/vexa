"""The who doors: who a Person is as far as trust goes (v_who), and a signed-in person's statement that a sign-in verified an address
for them (v_who_attest), checked by whoever may change its record (v_who_verify). Nothing here is stored."""

import base64
import hashlib
import hmac
import json
import psycopg
import time

from core.api.records import keys
from core.api.request import context
from core.api.request import errors
from core.api.request import transaction
from core.api.signin import config
from core.api.signin import sealed_values


class Who:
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
                got = verified_email(c, op, person) if email is not None else None
        except psycopg.Error as e: raise errors.db_fail(e, me, []) from e
        match = got.strip().lower() == email.strip().lower() if isinstance(got, str) and got.strip() else None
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
            with transaction.tx(op) as c: got = verified_email(c, op, person)
        except psycopg.Error as e: raise errors.db_fail(e, me, []) from e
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
        except psycopg.Error as e: raise errors.db_fail(e, me) from e
        if not may: return s.send(200, no)
        return s.send(200, {"genuine": True, "person": cl.get("person"), "email": cl.get("email"), "ctx": cl.get("ctx")})



def verified_email(c, op, person):
    """the newest address a sign-in verified for the person (the verified_email fact new_account.verified_email writes, by the
    operator, on the operator's identity:<person>), or None; c: the operator's transaction"""
    f = c.execute("SELECT body FROM fact WHERE node = %s AND source = 'signin' AND by = %s AND body->>'kind' = 'verified_email' "
                  "ORDER BY at DESC, id DESC LIMIT 1", (keys.key_id(op, "identity:" + person), op)).fetchone()
    fb = (json.loads(f[0]) if isinstance(f[0], str) else f[0]) if f else None
    return fb.get("email") if isinstance(fb, dict) else None
