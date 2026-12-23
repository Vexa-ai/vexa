"""The connection routes (credential-broker.v1) the brain's broker mounts: a person's OAuth grants —
list, set up, consent (authorize and the callback), disconnect and delete. A grant's store name is a
running node's `credential.provider`, made as its `credential.oauth2` says.

Every route that could send or hand out a credential (the account reads, Gmail drafts, calendar
events that mail guests, custom-service calls, custom secrets and OAuth applications, the
preferences they read) was deleted on R21 (delete, not switch off); the
brain's Gmail is the per-Grant broker.v1 `/request` of `routes_request.py` and `brain_gmail.py`.
`broker-routes.v1.json` lists every mounted route with its owner.

No route returns a stored credential. Errors are fixed sentences and never echo input.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import threading
import time
import uuid
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from . import providers
from .broker import Broker
from .faults import UpstreamFault
from .grants import Failed, Refused
from .models import AuthorizeBody, SetupBody


#: An unfinished setup — awaiting the person, no credential stored, no OAuth application saved —
#: that nobody has asked for in this long is hidden from Connections and is never reused.
PENDING_SETUP_TTL = 24 * 3600
#: The SQL condition for an unfinished setup. A saved credential or OAuth application never matches.
PENDING = "status='awaiting_user' AND version=0 AND oauth_app_version=0"
#: How long a ready calendar with no recorded address waits before its address is asked for again.
ACCOUNT_RETRY = 600


def _same_label(a: str, b: str) -> bool:
    return " ".join((a or "").split()).casefold() == " ".join((b or "").split()).casefold()


def build(b: Broker) -> APIRouter:
    router = APIRouter()

    def stale_before() -> float:
        return time.time() - PENDING_SETUP_TTL

    def live_pending(actor: str, provider: str) -> list:
        return b.sql(f"SELECT id,label,session,setup_spec FROM connections WHERE actor=? AND provider=? AND {PENDING}"  # nosec B608: PENDING is a constant
                     " AND MAX(created,touched)>=? ORDER BY created DESC", (actor, provider, stale_before()), rows=True)

    def account_address(who, cid: str, conn: dict, o: dict, value: dict) -> str:
        """Whose grant this is: the node's declared call (its `oauth2`), made with the fresh grant, and the string at its path; ""
        when the answer names none or the call fails: a missing address is shown as missing and never blocks the connection."""
        try:
            account = providers.owner_of(conn, o, value, str(who["actor"]))
        except (Refused, Failed):
            b.audit(who, cid, "connection.account", "failed")
            return ""
        b.audit(who, cid, "connection.account", "stored" if account else "absent")
        return account

    #: When each ready calendar without an address was last asked for one (connection id -> time), so a
    #: connection made before the address was recorded gets it on the person's next look, at most once a window.
    asked: dict = {}

    def fill_accounts(who) -> None:
        """The person's own ready grants that have no address yet (connected before it was recorded): read it
        with their own stored grant, at most once per ACCOUNT_RETRY per connection."""
        now = time.time()
        rows = b.sql("SELECT * FROM connections WHERE actor=? AND status='ready' AND account=''", (who["actor"],), rows=True)
        for row in [r for r in rows if b.offers(r["provider"])][:5]:
            if asked.get(row["id"], 0) > now - ACCOUNT_RETRY:
                continue
            asked[row["id"]] = now
            try:
                conn, o, _ = b.oauth(row["provider"])
                with b.lock:
                    value = b.must_get(row["id"], row["version"], owner=who["actor"])["value"]
                    value = b.refreshed(who, row["id"], row, value, uuid.uuid4().hex)
            except (providers.ProviderError, UpstreamFault, HTTPException):
                b.audit(who, row["id"], "connection.account", "failed")
                continue
            account = account_address(who, row["id"], conn, o, value)
            if account:
                with b.lock:
                    b.sql("UPDATE connections SET account=? WHERE id=? AND account=''", (account, row["id"]))

    @router.get("/api/connections")
    def connection_list(request: Request):
        who = b.identity(request, {"agent", "human"}, unwatched_ok=True)
        if who.get("role") == "human":
            fill_accounts(who)
        # An unfinished setup left alone past PENDING_SETUP_TTL is not listed (nothing is stored for it).
        rows = b.sql("SELECT id,provider,label,status,created,setup_request,account,setup_spec,oauth_app_version,approved_host,grants"  # nosec B608: PENDING is a constant
                     f" FROM connections WHERE actor=? AND status!='deleted' AND NOT ({PENDING} AND MAX(created,touched)<?)"
                     " ORDER BY created DESC", (who["actor"], stale_before()), rows=True)
        for row in rows:
            row["setup"] = json.loads(row.pop("setup_spec") or "{}")
            row["application_configured"] = bool(row.pop("oauth_app_version"))
            row["permissions"] = (row.pop("grants") or "").split()
        return {"connections": rows}

    @router.post("/api/setup")
    def setup(request: Request, body: SetupBody):
        who = b.identity(request, {"agent", "human"})
        if not b.offers(body.provider):
            # only a running node's grants: the brain's Gmail access is the per-Grant consent of brain_gmail.py
            # (exact scope), never a readonly+compose provider; custom services were deleted (R21)
            b.audit(who, "", "setup.request", "refused")
            raise HTTPException(409, "This provider is not offered here")
        with b.lock:
            # Asking again for a service whose setup is still unfinished reuses that setup.
            again = next((r for r in live_pending(who["actor"], body.provider) if _same_label(r["label"], body.label)), None)
            if again is not None:
                b.audit(who, again["id"], "setup.request", "requested")
                b.sql("UPDATE connections SET setup_request=?,touched=? WHERE id=?", (uuid.uuid4().hex, time.time(), again["id"]))
                return {"connection_id": again["id"], "status": "awaiting_user"}
            cid = uuid.uuid4().hex
            b.audit(who, cid, "setup.request", "requested")
            now = time.time()
            b.sql("INSERT INTO connections(id,actor,session,label,status,created,provider,setup_request,touched) VALUES (?,?,?,?,?,?,?,?,?)",
                  (cid, who["actor"], who["session"], body.label, "awaiting_user", now, body.provider, uuid.uuid4().hex, now))
        return {"connection_id": cid, "status": "awaiting_user"}

    # Authorization starts only from the trusted human panel. The agent gets no URL carrying
    # state, code or token, and cannot complete or submit the human callback.
    @router.post("/api/connections/{cid}/authorize")
    def begin_authorize(cid: str, request: Request, body: Optional[AuthorizeBody] = None):
        who = b.identity(request, {"human"})
        row = b.connection(who, cid)
        grant = body.grant if body is not None else ""
        if grant:
            # the extra Google permissions (drafts, calendar changes) served only deleted routes (R21)
            raise HTTPException(409, "This permission is not offered here")
        try:
            _, o, client = b.oauth(row["provider"])
        except providers.ProviderError as e:
            raise HTTPException(409, str(e)) from None
        state = "vxc_" + secrets.token_urlsafe(32)
        _, challenge = b.pkce(state)
        url = providers.authorize(o, client, b.redirect(), state, challenge)
        b.sql("DELETE FROM oauth_states WHERE connection=? OR expires<?", (cid, time.time()))
        b.sql("INSERT INTO oauth_states(state_hash,actor,session,connection,expires,grant_name) VALUES (?,?,?,?,?,?)",
              (hashlib.sha256(state.encode()).hexdigest(), who["actor"], who["session"], cid, time.time() + 600, grant))
        b.audit(who, cid, "oauth.authorize", "requested")
        return {"authorize_url": url}

    @router.get("/api/auth/callback/google")
    def oauth_callback(request: Request, state: str = "", code: str = "", error: str = ""):
        who = b.identity(request, {"human"})
        # a brain Gmail Grant's consent (gmail_connect.py, brain profile only): its own one-use state,
        # its own checked exchange; never this function's providers.tokens path
        gmail = getattr(b, "gmail_connect", None)
        if gmail is not None and gmail.owns(state):
            from . import brain_gmail  # noqa: PLC0415
            try:
                return gmail.complete(who, state, code, error)
            except brain_gmail.Refused as exc:
                b.fault("oauth", "gmail_" + exc.reason)
                # `reason` is a fixed word (brain_gmail.Refused), never input
                return JSONResponse({"detail": "The mailbox was not connected", "reason": exc.reason},
                                    403 if exc.reason == "consent_state" else 409)
            except brain_gmail.Failed:
                return JSONResponse({"detail": "The mailbox was not connected; start the connect again",
                                     "reason": "try_again"}, 503)
        state_hash = hashlib.sha256(state.encode()).hexdigest()
        with b.lock:
            pending = b.sql("SELECT * FROM oauth_states WHERE state_hash=?", (state_hash,), one=True)
            if not pending or pending["actor"] != who["actor"] or pending["session"] != who["session"] or pending["expires"] < time.time():
                b.fault("oauth", "state_mismatch")
                raise HTTPException(403, "Authorization expired or does not belong to this session")
            b.sql("DELETE FROM oauth_states WHERE state_hash=?", (state_hash,))
        cid = pending["connection"]
        with b.lock:
            row = b.connection(who, cid)
            if error or not code:
                b.audit(who, cid, "oauth.authorize", "refused")
                return {"connection_id": cid, "status": "refused"}
            try:
                verifier, _ = b.pkce(state)
                conn, o, client = b.oauth(row["provider"])
                value = providers.tokens(o, client, ceiling=b.ceiling(conn), unechoed=b.unechoed(conn), code=code, verifier=verifier,
                                         redirect=b.redirect())
                saved = b.put(cid, {"value": value}, owner=who["actor"])
                b.audit(who, cid, "oauth.authorize", "stored", receipt_id=saved.receipt, version=saved.version)
                b.sql("UPDATE connections SET status=?,version=?,account=?,grants=? WHERE id=?",
                      ("ready", saved.version, account_address(who, cid, conn, o, value), "", cid))
            except (providers.ProviderError, HTTPException):
                b.refused("oauth", "exchange_refused", "/api/auth/callback/google")
                b.audit(who, cid, "oauth.authorize", "refused")
                return {"connection_id": cid, "status": "refused"}
            except UpstreamFault as exc:
                # The consent did not complete because the token endpoint was down: a fault, typed.
                b.fault(exc.source, exc.kind, route="/api/auth/callback/google")
                b.audit(who, cid, "oauth.authorize", "failed")
                return {"connection_id": cid, "status": "refused"}
        return {"connection_id": cid, "status": "connected", "provider": row["provider"]}

    @router.post("/api/connections/{cid}/disconnect")
    def disconnect(cid: str, request: Request):
        who = b.identity(request, {"human"})
        with b.lock:
            b.connection(who, cid)
            b.audit(who, cid, "connection.disconnect", "requested")
            # Every stored version of the account's credential is destroyed first; a store that
            # does not answer leaves the connection as it was (503), to be retried. An OAuth
            # application stays, so the person can reconnect. No provider-side revoke is implied.
            b.remove(cid)
            b.sql("UPDATE connections SET status=?,version=0 WHERE id=?", ("disconnected", cid))
            b.sql("DELETE FROM oauth_states WHERE connection=?", (cid,))
            b.audit(who, cid, "connection.disconnect", "disabled_and_credential_removed")
            provider = b.sql("SELECT provider FROM connections WHERE id=?", (cid,), one=True)["provider"]
        _account(b, who, provider, cid, "disconnected")
        return {"connection_id": cid, "status": "disconnected"}

    @router.post("/api/connections/{cid}/delete")
    def delete_connection(cid: str, request: Request):
        who = b.identity(request, {"human"})
        with b.lock:
            b.connection(who, cid)
            b.audit(who, cid, "connection.delete", "requested")
            # The credential and the OAuth application, every stored version, before the row says so.
            b.remove(cid)
            b.remove("oauth-app-" + cid)
            b.sql("UPDATE connections SET status=?,version=0,oauth_app_version=0 WHERE id=?", ("deleted", cid))
            b.sql("DELETE FROM oauth_states WHERE connection=?", (cid,))
            b.audit(who, cid, "connection.delete", "disabled_and_removed")
            provider = b.sql("SELECT provider FROM connections WHERE id=?", (cid,), one=True)["provider"]
        _account(b, who, provider, cid, "disconnected")
        return {"connection_id": cid, "status": "deleted"}

    @router.post("/api/connections/erase")
    def erase_connections(request: Request):
        """brain core's erase of a person, before it erases them: each connection of theirs is deleted as the delete route
        deletes one, and its grant is revoked at the provider after the lock (_revoke_ended). -> {ended: n}"""
        me = b.identity(request, {"human"})
        out = []
        with b.lock:
            found = b.sql("SELECT * FROM connections WHERE actor=? AND status<>'deleted'", (me["actor"],), rows=True)
            for c in found:
                cid = c["id"]
                b.audit(me, cid, "connection.erase", "requested")
                rec = b.get(cid, version=c["version"], owner=me["actor"]) if c["version"] else None
                v = (rec.data.get("value") if rec else None) or {}
                out.append((c["provider"], [x for x in (v.get("refresh_token"), v.get("access_token")) if isinstance(x, str) and x]))
                b.remove(cid)
                b.remove("oauth-app-" + cid)
                b.sql("UPDATE connections SET status=?,version=0,oauth_app_version=0 WHERE id=?", ("deleted", cid))
                b.sql("DELETE FROM oauth_states WHERE connection=?", (cid,))
                b.audit(me, cid, "connection.erase", "disabled_and_removed")
        for provider, grant in out:
            if grant:
                _revoke_ended(b, provider, grant)
        return {"ended": len(found)}

    return router


def _revoke_ended(b, provider: str, grant: list) -> None:
    """an ended connection's grant, revoked at the revoke endpoint that the reviewed own-OAuth provider list names for the
    connection's exchange endpoint, in a thread after the lock; none named: the credential is deleted, nothing is revoked"""
    from .own_oauth import PROVIDERS, OwnOAuth  # noqa: PLC0415
    try:
        _node, o, client = b.oauth(provider)
    except Exception:  # noqa: BLE001 — a provider no longer offered
        return
    p = next((x for x in PROVIDERS.values() if isinstance(x, dict) and x.get("token") == o.get("token") and x.get("revoke")), None)
    if p is not None:
        threading.Thread(target=OwnOAuth._revoke, args=(p, grant, "erase", client), name="erase-revoke", daemon=True).start()


def _account(b, who, provider: str, cid: str, state: str) -> None:
    """the account's state as an event on the person's hook of each Connection that uses this provider's accounts (connection_hooks.py);
    a broker with no Connection hooks (no VEXA_BROKER_HOOK_BASE) writes none"""
    hooks = getattr(b, "connection_hooks", None)
    if hooks is not None:
        hooks.account(str(who["actor"]), provider, cid, state)
