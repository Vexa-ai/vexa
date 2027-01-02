"""A person's consent at a provider's page, and the unfinished setup before it: one place for every deployment.

The routes (`accounts.py`, `../own_caller/routes_setup.py`) say what differs: the consent link, the exchange of the code, the
account's name and the permissions a grant carries. Here is what must not differ: a state is used once, by the person and the
session that began it, within `connect_minutes`; and a grant is stored before its connection says it is ready.
"""
from __future__ import annotations

import hashlib
import secrets
import time
import uuid
from typing import Callable

from fastapi import HTTPException

from .sign_in import STATE_PREFIX
from ..broker import Broker
from ..connections.limits import connect_seconds
from ..outside.faults import ProviderError, UpstreamFault

#: An unfinished setup — awaiting the person, no credential stored, no OAuth application saved —
#: that nobody has asked for in this long is hidden from Connections and is never reused.
PENDING_SETUP_TTL = 24 * 3600
#: The SQL condition for an unfinished setup. A saved credential or OAuth application never matches.
PENDING = "status='awaiting_user' AND version=0 AND oauth_app_version=0"
#: where the brain brings what came back from any sign-in; it says by its state whose it is
CALLBACK = "/api/auth/callback"


def same_label(a: str, b: str) -> bool:
    return " ".join((a or "").split()).casefold() == " ".join((b or "").split()).casefold()


def stale_before() -> float:
    return time.time() - PENDING_SETUP_TTL


def live_pending(b: Broker, actor: str, provider: str) -> list:
    return b.sql("SELECT id,label,session,setup_spec FROM connections WHERE actor=? AND provider=?"  # nosec B608: PENDING is a constant
                 f" AND {PENDING}"
                 " AND MAX(created,touched)>=? ORDER BY created DESC", (actor, provider, stale_before()), rows=True)


def set_up(b: Broker, who: dict, provider: str, label: str) -> dict:
    """A new unfinished setup, or the one the person already has under this name."""
    with b.lock:
        again = next((r for r in live_pending(b, who["actor"], provider) if same_label(r["label"], label)), None)
        if again is not None:
            b.audit(who, again["id"], "setup.request", "requested")
            b.sql("UPDATE connections SET setup_request=?,touched=? WHERE id=?", (uuid.uuid4().hex, time.time(), again["id"]))
            return {"connection_id": again["id"], "status": "awaiting_user"}
        cid = uuid.uuid4().hex
        b.audit(who, cid, "setup.request", "requested")
        now = time.time()
        b.sql("INSERT INTO connections(id,actor,session,label,status,created,provider,setup_request,touched) VALUES (?,?,?,?,?,?,?,?,?)",
              (cid, who["actor"], who["session"], label, "awaiting_user", now, provider, uuid.uuid4().hex, now))
    return {"connection_id": cid, "status": "awaiting_user"}


def begin(b: Broker, who: dict, cid: str, link: Callable[[str, str], str], grant: str = "") -> dict:
    """The consent link, ``link(state, challenge)``. Its state is kept as a hash, bound to this person and session; one begun
    earlier for the connection ends."""
    state = STATE_PREFIX + secrets.token_urlsafe(32)
    _, challenge = b.pkce(state)
    url = link(state, challenge)
    b.sql("DELETE FROM oauth_states WHERE connection=? OR expires<?", (cid, time.time()))
    b.sql("INSERT INTO oauth_states(state_hash,actor,session,connection,expires,grant_name) VALUES (?,?,?,?,?,?)",
          (hashlib.sha256(state.encode()).hexdigest(), who["actor"], who["session"], cid, time.time() + connect_seconds(), grant))
    b.audit(who, cid, "oauth.authorize", "requested")
    return {"authorize_url": url}


def _taken(b: Broker, who: dict, state: str) -> dict:
    """The state this person's session began, used up by this call."""
    state_hash = hashlib.sha256(state.encode()).hexdigest()
    with b.lock:
        pending = b.sql("SELECT * FROM oauth_states WHERE state_hash=?", (state_hash,), one=True)
        if not pending or pending["actor"] != who["actor"] or pending["session"] != who["session"] or pending["expires"] < time.time():
            b.fault("oauth", "state_mismatch")
            raise HTTPException(403, "Authorization expired or does not belong to this session")
        b.sql("DELETE FROM oauth_states WHERE state_hash=?", (state_hash,))
    return pending


def finish(b: Broker, who: dict, state: str, code: str, error: str, *, exchange: Callable, describe: Callable,
           refusals: tuple = (), route: str = CALLBACK) -> dict:
    """The provider's page sent the person back. ``exchange(row, verifier, grant)`` turns the code into the grant to keep;
    ``describe(row, value)`` says whose it is and the permissions it carries. ``refusals`` are the caller's own errors that mean
    the consent did not hold; ``route`` is the address it came back to, for the log."""
    pending = _taken(b, who, state)
    cid = pending["connection"]
    refused = {"connection_id": cid, "status": "refused"}
    with b.connection_lock(cid):
        row = b.connection(who, cid)
        if error or not code:
            b.audit(who, cid, "oauth.authorize", "refused")
            return refused
        try:
            verifier, _ = b.pkce(state)
            value = exchange(row, verifier, pending.get("grant_name") or "")
            account, permissions = describe(row, value)
            with b.lock:
                saved = b.put(cid, {"value": value}, owner=who["actor"])
                b.audit(who, cid, "oauth.authorize", "stored", receipt_id=saved.receipt, version=saved.version)
                b.sql("UPDATE connections SET status=?,version=?,account=?,grants=? WHERE id=?",
                      ("ready", saved.version, account, permissions, cid))
        except HTTPException as exc:
            if exc.status_code < 500:
                b.refused("oauth", "exchange_refused", route)
                b.audit(who, cid, "oauth.authorize", "refused")
                return refused
            # The store failed (503, store_unavailable), or the callback address is not set (503): an outage, answered as one.
            b.audit(who, cid, "oauth.authorize", "failed")
            raise
        except (ProviderError, *refusals):
            b.refused("oauth", "exchange_refused", route)
            b.audit(who, cid, "oauth.authorize", "refused")
            return refused
        except UpstreamFault:
            # The token endpoint was down or answered unusably: the app's handler answers 503 or 502 and logs the fault.
            b.audit(who, cid, "oauth.authorize", "failed")
            raise
    return {"connection_id": cid, "status": "connected"}
