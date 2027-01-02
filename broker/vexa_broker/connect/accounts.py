"""The connection routes (credential-broker.v1) the brain's broker mounts: a person's OAuth grants —
list, set up, consent (authorize and the callback), disconnect and delete. A grant's store name is a
running node's `credential.provider`, made as its `credential.oauth2` says.

None of these routes sends anything or hands out a credential. The routes that read an account, make a draft
or an event, or call a custom service are those of `own_caller/`, in the deployment `own` alone; a brain
reads and drafts mail by the calls of a Connection (`calls/request.py`).
`broker-routes.v1.json` lists every mounted route with its owner.

No route returns a stored credential. Errors are fixed sentences and never echo input.
"""
from __future__ import annotations

import contextlib
import json
import threading
import time
import uuid
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from ..google import providers
from ..broker import Broker
from ..connections import own_address
from ..outside.faults import UpstreamFault
from ..connections.grants import Failed, Refused
from ..hooks.receive import end_all_hooks
from ..models import AuthorizeBody, SetupBody
from . import consent


#: How long a ready calendar with no recorded address waits before its address is asked for again.
ACCOUNT_RETRY = 600


def build(b: Broker) -> APIRouter:
    router = APIRouter()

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
                with b.connection_lock(row["id"]):
                    value = b.must_get(row["id"], row["version"], owner=who["actor"])["value"]
                    value = b.refreshed(who, row["id"], row, value, uuid.uuid4().hex)
            except (providers.ProviderError, UpstreamFault, HTTPException):
                b.audit(who, row["id"], "connection.account", "failed")
                continue
            account = account_address(who, row["id"], conn, o, value)
            if account:
                with b.lock:                                 # one that ended while it was asked stays without its address
                    b.sql("UPDATE connections SET account=? WHERE id=? AND account='' AND status='ready'", (account, row["id"]))

    @router.get("/api/connections")
    def connection_list(request: Request):
        who = b.identity(request, {"agent", "human"}, unwatched_ok=True)
        if who.get("role") == "human":
            fill_accounts(who)
        # An unfinished setup left alone past PENDING_SETUP_TTL is not listed (nothing is stored for it).
        rows = b.sql("SELECT id,provider,label,status,created,setup_request,account,setup_spec,oauth_app_version,approved_host,grants"  # nosec B608: PENDING is a constant
                     f" FROM connections WHERE actor=? AND status!='deleted' AND NOT ({consent.PENDING} AND MAX(created,touched)<?)"
                     " ORDER BY created DESC", (who["actor"], consent.stale_before()), rows=True)
        for row in rows:
            row["setup"] = json.loads(row.pop("setup_spec") or "{}")
            row["application_configured"] = bool(row.pop("oauth_app_version"))
            row["permissions"] = (row.pop("grants") or "").split()
        return {"connections": rows}

    @router.post("/api/setup")
    def setup(request: Request, body: SetupBody):
        who = b.identity(request, {"agent", "human"})
        if b.nodes is not None and not b.nodes.current():
            # nothing was read from the brain yet: that a provider is not offered is not known
            raise HTTPException(503, "What can be connected here could not be read. Try again in a minute")
        if not b.offers(body.provider):
            # only what a running Connection names in its `credential`
            b.audit(who, "", "setup.request", "refused")
            raise HTTPException(409, "This provider is not offered here")
        return consent.set_up(b, who, body.provider, body.label)

    # Authorization starts only from the trusted human panel. The agent gets no URL carrying
    # state, code or token, and cannot complete or submit the human callback.
    @router.post("/api/connections/{cid}/authorize")
    def begin_authorize(cid: str, request: Request, body: Optional[AuthorizeBody] = None):
        who = b.identity(request, {"human"})
        row = b.connection(who, cid)
        grant = body.grant if body is not None else ""
        if grant:
            raise HTTPException(409, "This permission is not offered here")
        try:
            _, o, client = b.oauth(row["provider"])
        except providers.ProviderError as e:
            raise HTTPException(409, str(e)) from None
        where = body.where.strip().lower() if body is not None else ""
        try:
            at = own_address.sign_in_at(o, where)
        except ValueError:
            raise HTTPException(400, "This is not an address where people sign in to this service") from None
        return consent.begin(b, who, cid, lambda state, challenge: providers.authorize(at, client, b.redirect(), state, challenge), where)

    @router.get(consent.CALLBACK)
    def oauth_callback(request: Request, state: str = "", code: str = "", error: str = ""):
        who = b.identity(request, {"human"})
        # the sign-in of a Grant (sign_in.py, a brain's broker alone): its own one-use state,
        # its own checked exchange; never this function's providers.tokens path
        sign_in = getattr(b, "sign_in", None)
        if sign_in is not None and sign_in.owns(state):
            try:
                return sign_in.complete(who, state, code, error)
            except Refused as exc:
                b.fault("oauth", "sign_in_" + exc.reason)
                # `reason` is a fixed word (grants.Refused), never input
                return JSONResponse({"detail": "The service was not connected", "reason": exc.reason},
                                    403 if exc.reason == "consent_state" else 409)
            except Failed:
                return JSONResponse({"detail": "The service was not connected; start the connect again",
                                     "reason": "try_again"}, 503)
        node: dict = {}

        def exchange(row, verifier, where):
            conn, o, client = b.oauth(row["provider"])
            o = own_address.sign_in_at(o, where)          # where the state says that this person was sent
            node.update(provider=row["provider"], conn=conn, o=o)
            return providers.tokens(o, client, ceiling=b.ceiling(conn), unechoed=b.unechoed(conn), code=code, verifier=verifier,
                                    redirect=b.redirect())

        def describe(row, value):
            return account_address(who, row["id"], node["conn"], node["o"], value), ""

        done = consent.finish(b, who, state, code, error, exchange=exchange, describe=describe)
        return {**done, "provider": node["provider"]} if done["status"] == "connected" else done

    @router.post("/api/connections/{cid}/disconnect")
    def disconnect(cid: str, request: Request):
        who = b.identity(request, {"human"})
        _account(b, who, b.end_account(who, cid), cid, "disconnected")
        return {"connection_id": cid, "status": "disconnected"}

    @router.post("/api/connections/{cid}/delete")
    def delete_connection(cid: str, request: Request):
        who = b.identity(request, {"human"})
        b.end_there(who, cid)
        with b.connection_lock(cid), b.lock:
            b.connection(who, cid)
            b.audit(who, cid, "connection.delete", "requested")
            # The credential and the OAuth application, every stored version, before the row says so.
            b.remove_account(cid)
            b.remove("oauth-app-" + cid)
            b.sql("UPDATE connections SET status=?,version=0,oauth_app_version=0,touched=? WHERE id=?", ("deleted", time.time(), cid))
            b.sql("DELETE FROM oauth_states WHERE connection=?", (cid,))
            b.audit(who, cid, "connection.delete", "disabled_and_removed")
            provider = b.sql("SELECT provider FROM connections WHERE id=?", (cid,), one=True)["provider"]
        _account(b, who, provider, cid, "disconnected")
        return {"connection_id": cid, "status": "deleted"}

    @router.post("/api/connections/erase")
    def erase_connections(request: Request):
        """brain core's erase of a person, before it erases them: each connection of theirs is deleted as the delete route
        deletes one, and its grant is revoked at the provider after the lock (_revoke_ended). Their hooks end with them, first:
        where the store does not answer, no connection is ended yet and the caller asks again. Last go the
        rows of all that is theirs, of what ended before too; the audit stays its year (ends.py). -> {ended: n}, the connections"""
        me = b.identity(request, {"human"})
        for one in b.sql("SELECT id FROM connections WHERE actor=? AND status='ready'", (me["actor"],), rows=True):
            b.end_there(me, one["id"])
        out = []
        held: set = set()
        for _round in range(ERASE_ROUNDS):
            listed = {r["id"] for r in b.sql("SELECT id FROM connections WHERE actor=? AND status<>'deleted'", (me["actor"],),
                                             rows=True)}
            stack = contextlib.ExitStack()
            try:
                # each of the person's connection locks, in one order, before the broker's lock
                for cid in sorted(held | listed):
                    stack.enter_context(b.connection_lock(cid))
                stack.enter_context(b.lock)
                found = b.sql("SELECT * FROM connections WHERE actor=? AND status<>'deleted'", (me["actor"],), rows=True)
            except BaseException:
                stack.close()
                raise
            if {c["id"] for c in found} <= held | listed:
                break
            # a connection set up while the locks were taken: list again, so that its lock is held too
            stack.close()
            held |= listed
        else:
            # connections kept appearing: nothing was ended; the caller retries the whole erase
            b.fault("erase", "still_changing", route="/api/connections/erase")
            raise HTTPException(503, "Connections kept changing during the erase; nothing was ended, try again")
        with stack:
            end_all_hooks(b, me)
            for c in found:
                cid = c["id"]
                b.audit(me, cid, "connection.erase", "requested")
                rec = b.get(cid, version=c["version"], owner=me["actor"]) if c["version"] else None
                v = (rec.data.get("value") if rec else None) or {}
                out.append((c["provider"], [x for x in (v.get("refresh_token"), v.get("access_token")) if isinstance(x, str) and x]))
                b.remove_account(cid)
                b.remove("oauth-app-" + cid)
                b.sql("UPDATE connections SET status=?,version=0,oauth_app_version=0 WHERE id=?", ("deleted", cid))
                b.sql("DELETE FROM oauth_states WHERE connection=?", (cid,))
                b.audit(me, cid, "connection.erase", "disabled_and_removed")
            for table in OF_A_PERSON:
                b.sql(f"DELETE FROM {table} WHERE actor=?", (me["actor"],))  # nosec B608: the names stand in this file
        for provider, grant in out:
            if grant:
                _revoke_ended(b, provider, grant)
        return {"ended": len(found)}

    return router


#: rounds of listing and locking an erase takes before it answers that the person's connections kept changing
ERASE_ROUNDS = 5
#: the tables that hold what is one person's
OF_A_PERSON = ("connections", "hooks", "sensor_grants", "preferences", "drafts", "draft_requests")


def _revoke_ended(b, provider: str, grant: list) -> None:
    """an ended connection's grant, revoked at the revoke endpoint that the reviewed own-OAuth provider list names for the
    connection's exchange endpoint, in a thread after the lock; none named: the credential is deleted, nothing is revoked"""
    from .own_app import PROVIDERS, OwnOAuth
    try:
        _node, o, client = b.oauth(provider)
    except Exception:  # noqa: BLE001 — a provider no longer offered
        return
    p = next((x for x in PROVIDERS.values() if isinstance(x, dict) and x.get("token") == o.get("token") and x.get("revoke")), None)
    if p is not None:
        threading.Thread(target=OwnOAuth.revoke_at_provider, args=(p, grant, "erase", client), name="erase-revoke", daemon=True).start()


def _account(b, who, provider: str, cid: str, state: str) -> None:
    """the account's state as an event on the person's hook of each Connection that uses this provider's accounts (connection_hooks.py);
    a broker with no Connection hooks (no VEXA_BROKER_HOOK_BASE) writes none"""
    hooks = getattr(b, "connection_hooks", None)
    if hooks is not None:
        hooks.account(str(who["actor"]), provider, cid, state)
