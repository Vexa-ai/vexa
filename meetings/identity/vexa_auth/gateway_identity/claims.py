"""What a gateway identity says (gateway-identity.v1): who owns the request, which scopes and
workspaces the key holds, and, for a worker, the ceiling its person delegated.

One table maps each claim to the header a route reads it from; the signer and the guard both use it.
The readers below are trustworthy only behind IdentityGuard, which rebuilds every header from
verified claims.
"""
from __future__ import annotations

import json
from typing import Any, Iterable, Mapping, Optional

#: The prefix every identity header the services read carries.
USER_HEADER_PREFIX = "x-user-"
#: claim -> the header a service reads it from. The ONE mapping, used by the signer to stamp the
#: plain headers it sends beside the token and by the guard to rebuild them from verified claims.
CLAIM_HEADERS = {
    "sub": "x-user-id",
    "email": "x-user-email",
    "scopes": "x-user-scopes",
    "limits": "x-user-limits",
    "workspaces": "x-user-workspaces",
    "writable_workspaces": "x-user-writable-workspaces",
    "webhook_url": "x-user-webhook-url",
    "webhook_secret": "x-user-webhook-secret",
    "webhook_events": "x-user-webhook-events",
    # THE CREDENTIAL CLASS (0.13.4): `session` (the terminal's signed-in browser), `key` (every
    # other API key) or `delegation` (a worker), as identity's /internal/validate stated it.
    "credential_class": "x-user-credential-class",
    # The API key's row id as identity stated it (never the key); absent for a delegation token. A
    # service that acts later on the request asks identity whether that key is still live.
    "key_id": "x-user-key-id",
}
#: The three credential classes identity answers (identity.v1 ValidateResponse `credential_class`).
#: A value outside them is never carried, so a reader sees one of these words or nothing.
CREDENTIAL_SESSION = "session"
CREDENTIAL_KEY = "key"
CREDENTIAL_DELEGATION = "delegation"
CREDENTIAL_CLASSES = (CREDENTIAL_SESSION, CREDENTIAL_KEY, CREDENTIAL_DELEGATION)
#: The delegation ceiling a worker's token carried, stated to the service so it can refuse a verb
#: that needs a person in the loop. Present only on a delegated identity.
DELEGATION_HEADERS = {
    "regime": "x-user-regime",
    "workspaces": "x-user-delegation-workspaces",
    "target": "x-user-delegation-target",
    # The agent unit (session) the worker runs as — correlation, never a grant (Vexa-ai/vexa#1783).
    "unit": "x-user-delegation-unit",
    "shared": "x-user-delegation-shared",
    # A ROUTINE'S DELEGATED AUTHORITY (delegation.v1 scope.grants + scope.flow): the
    # unattended verbs its person granted it, comma-joined, and the routine they belong to.
    "grants": "x-user-delegation-grants",
    "flow": "x-user-delegation-flow",
    # A WORKSPACE PRINCIPAL (0.13.4): a room's turn runs as its workspace's agent, a numeric
    # principal of kind `workspace` (identity's `principals`) — `x-user-id` is that principal's own
    # account, which owns nothing of a person's. These say what it is, which workspace it is the
    # agent of, the person it answered, and the account its spend debits.
    "principal_kind": "x-user-principal-kind",
    "principal_workspace": "x-user-principal-workspace",
    "on_behalf_of": "x-user-delegation-on-behalf-of",
    "bills_to": "x-user-bills-to",
}
#: The one non-person principal kind (delegation.v1 `principal_kind`).
PRINCIPAL_KIND_WORKSPACE = "workspace"
#: The verbs a routine may be granted (delegation.v1 ``UNATTENDED_GRANTS``): a header naming anything
#: else grants nothing.
UNATTENDED_GRANTS = ("bot.request", "bot.stop", "flow.retire_self")
#: The answer a service gives a worker dispatched without a person in the loop when it asks for a
#: verb that needs one. One body everywhere, so a worker reads one refusal whichever service it hit.
#: ``remedy`` is the stable machine field (the one way through: the person asks in chat, where the
#: regime is ``human``); ``tell_your_person`` is the sentence the agent relays to them word for word.
#: Both are additive: ``status``, ``reason`` and ``instruction`` read exactly as before.
REMEDY_ASK_IN_CHAT = "ask_in_chat"
REFUSAL = {
    "status": "refused",
    "reason": "human_session_required",
    "instruction": "This session runs without a person in the loop. Record what you wanted to do "
                   "and stop; do not retry it another way.",
    "remedy": "ask_in_chat",
    "tell_your_person": "This ran without you present (a scheduled routine, a background flow or a "
                        "meeting run), and mail, calendar and connection actions only work when you "
                        "ask in chat. Nothing is wrong with your connection, and signing in again "
                        "will not change it.",
}
#: The answer a service gives a worker whose turn other people read (``delegation.shared``) when it
#: asks for something only its person may see: their mail, calendar or other connections, their
#: meetings, transcripts or recordings. One body everywhere, like REFUSAL.
SHARED_REFUSAL = {
    "status": "refused",
    "reason": "shared_conversation",
    "instruction": "Other people read this conversation, so its answer may use only what every one "
                   "of them can read. Say you cannot use it here, and offer to answer in the "
                   "person's private chat; do not retry it another way.",
}


# -- from a validation answer to claims to headers --


def claims_from_validation(user: Mapping[str, Any]) -> dict:
    """The claims for a ``/internal/validate`` answer — the shape the gateway already holds.

    Carries every field a service behind the gateway reads, and nothing the services do not."""
    claims: dict = {"sub": str(user["user_id"])}
    if user.get("email"):
        claims["email"] = str(user["email"])
    claims["scopes"] = [str(s) for s in (user.get("scopes") or [])]
    # 0 is a real limit (quota depleted); None (the bot limit switch off), an absent field or anything
    # that is not a number states no limit at all, which meeting-api reads as "no pre-check". The
    # gateway never invents a cap: identity alone answers it.
    limits = user.get("max_concurrent")
    if isinstance(limits, int) and not isinstance(limits, bool):
        claims["limits"] = limits
    if user.get("workspaces"):
        claims["workspaces"] = [str(w) for w in user["workspaces"]]
    # The memberships that may WRITE (contributor or owner) — the set a service checks before it
    # lets the caller put something INTO a workspace, e.g. bind a meeting to it. A subset of
    # `workspaces`; absent when there is none, which reads as "may write nowhere".
    if user.get("writable_workspaces"):
        claims["writable_workspaces"] = [str(w) for w in user["writable_workspaces"]]
    if user.get("webhook_url"):
        claims["webhook_url"] = str(user["webhook_url"])
        if user.get("webhook_secret"):
            claims["webhook_secret"] = str(user["webhook_secret"])
        if user.get("webhook_events"):
            claims["webhook_events"] = user["webhook_events"]
    # The credential class, carried only when it is one of the three words identity answers.
    cc = user.get("credential_class")
    if isinstance(cc, str) and cc in CREDENTIAL_CLASSES:
        claims["credential_class"] = cc
    kid = user.get("key_id")
    if (isinstance(kid, int) and not isinstance(kid, bool) and kid > 0
            and not isinstance(user.get("delegation"), Mapping)):
        claims["key_id"] = kid
    dlg = user.get("delegation")
    if isinstance(dlg, Mapping):
        ws = dlg.get("workspaces")
        claims["delegation"] = {
            "regime": str(dlg.get("regime") or ""),
            "workspaces": "*" if ws == "*" else [str(w) for w in (ws or [])],
        }
        if dlg.get("target"):
            claims["delegation"]["target"] = str(dlg["target"])
        if dlg.get("unit"):
            claims["delegation"]["unit"] = str(dlg["unit"])
        if dlg.get("shared") is True:
            claims["delegation"]["shared"] = True
        if dlg.get("principal_kind") == PRINCIPAL_KIND_WORKSPACE:
            claims["delegation"]["principal_kind"] = PRINCIPAL_KIND_WORKSPACE
            for k in ("principal_workspace", "on_behalf_of"):
                if dlg.get(k):
                    claims["delegation"][k] = str(dlg[k])
            if isinstance(dlg.get("bills_to"), int) and not isinstance(dlg.get("bills_to"), bool):
                claims["delegation"]["bills_to"] = int(dlg["bills_to"])
        grants = dlg.get("grants")
        if isinstance(grants, list) and str(dlg.get("flow") or "").strip():
            kept = sorted({str(g) for g in grants if str(g) in UNATTENDED_GRANTS})
            if kept:
                claims["delegation"]["grants"] = kept
                claims["delegation"]["flow"] = str(dlg["flow"]).strip()
    return claims


def headers_from_claims(claims: Mapping[str, Any]) -> dict:
    """The plain ``x-user-*`` headers a set of claims stands for, lower-cased names."""
    out: dict = {}
    for claim, header in CLAIM_HEADERS.items():
        if claim not in claims or claims[claim] in (None, "", []):
            continue
        value = claims[claim]
        if claim in ("scopes", "workspaces", "writable_workspaces"):
            out[header] = _join(value)
        elif claim == "webhook_events":
            out[header] = value if isinstance(value, str) else json.dumps(value)
        else:
            out[header] = str(value)
    dlg = claims.get("delegation")
    if isinstance(dlg, Mapping):
        if dlg.get("regime"):
            out[DELEGATION_HEADERS["regime"]] = str(dlg["regime"])
        ws = dlg.get("workspaces")
        if ws == "*":
            out[DELEGATION_HEADERS["workspaces"]] = "*"
        elif isinstance(ws, list):
            out[DELEGATION_HEADERS["workspaces"]] = _join(ws)
        if dlg.get("target"):
            out[DELEGATION_HEADERS["target"]] = str(dlg["target"])
        if dlg.get("unit"):
            out[DELEGATION_HEADERS["unit"]] = str(dlg["unit"])
        if dlg.get("shared") is True:
            out[DELEGATION_HEADERS["shared"]] = "1"
        for k in ("principal_kind", "principal_workspace", "on_behalf_of"):
            if dlg.get(k):
                out[DELEGATION_HEADERS[k]] = str(dlg[k])
        if dlg.get("bills_to") not in (None, ""):
            out[DELEGATION_HEADERS["bills_to"]] = str(dlg["bills_to"])
        if dlg.get("grants") and dlg.get("flow"):
            out[DELEGATION_HEADERS["grants"]] = _join(dlg["grants"])
            out[DELEGATION_HEADERS["flow"]] = str(dlg["flow"])
    return out


def _join(values: Iterable[Any]) -> str:
    return ",".join(str(v) for v in values)


def claims_shared(claims: Mapping[str, Any]) -> bool:
    """The same answer, read off verified claims (a service that holds the claims, not the headers)."""
    dlg = claims.get("delegation") if isinstance(claims, Mapping) else None
    return isinstance(dlg, Mapping) and dlg.get("shared") is True


# -- reading the rebuilt headers --


def is_delegated(headers: Mapping[str, str]) -> bool:
    """Is the caller a worker acting for a person? Any delegation header marks it, an empty
    ``x-user-regime`` included: the identity door writes them only from a signed ``delegation``
    claim, and a person's own credential and the internal tier carry none."""
    return any(name in headers for name in DELEGATION_HEADERS.values())


def is_unwatched(headers: Mapping[str, str]) -> bool:
    """A delegated worker whose regime is not ``human``: nobody is in the loop this turn. A verb that
    needs a person refuses it with :data:`REFUSAL`."""
    regime = (headers.get(DELEGATION_HEADERS["regime"]) or "").strip().lower()
    return is_delegated(headers) and regime != "human"


def is_shared(headers: Mapping[str, str]) -> bool:
    """A delegated worker whose answer other people read: ``x-user-delegation-shared: 1``, written by
    the identity door only from a signed ``delegation.shared``. A person-wide read refuses it with
    :data:`SHARED_REFUSAL`."""
    return is_delegated(headers) and (headers.get(DELEGATION_HEADERS["shared"]) or "").strip() == "1"


def principal_kind_of(headers: Mapping[str, str]) -> str:
    """``"workspace"`` when a delegated worker runs as a WORKSPACE principal (a room's turn),
    from ``x-user-principal-kind``; ``""`` for a person and a worker that acts as its person."""
    if not is_delegated(headers):
        return ""
    return (headers.get(DELEGATION_HEADERS["principal_kind"]) or "").strip()


def is_workspace_principal(headers: Mapping[str, str]) -> bool:
    """Does a delegated worker run as a WORKSPACE principal rather than as a person? Such a caller
    is shared by construction: the minter refuses a workspace principal without `shared`."""
    return principal_kind_of(headers) == PRINCIPAL_KIND_WORKSPACE


def grants_of(headers: Mapping[str, str]) -> frozenset:
    """The unattended verbs a delegated routine's identity carries, written by the identity door only
    from a signed ``delegation.grants`` beside a ``delegation.flow``; empty otherwise."""
    if not is_delegated(headers) or not (headers.get(DELEGATION_HEADERS["flow"]) or "").strip():
        return frozenset()
    raw = headers.get(DELEGATION_HEADERS["grants"]) or ""
    return frozenset(g.strip() for g in raw.split(",") if g.strip() in UNATTENDED_GRANTS)


def granted(headers: Mapping[str, str], action: str) -> bool:
    """Did this routine's person grant it ``action`` to run with nobody in the loop?"""
    return action in grants_of(headers)


def refuses(headers: Mapping[str, str], action: str = "") -> bool:
    """Must a verb that needs a person refuse this caller? An unwatched worker, unless the verb is
    ``action`` and the routine it runs for was granted it. The one test every guarded verb asks."""
    return is_unwatched(headers) and not (action and granted(headers, action))


def session_of(headers: Mapping[str, str]) -> str:
    """The agent session (unit) a request was made in, from the ``x-user-delegation-unit`` header —
    trustworthy only where the guard rebuilt it from a verified identity, which is the only place a
    service should call this. ``""`` for a person's own request."""
    return (headers.get(DELEGATION_HEADERS["unit"]) or "").strip()


def key_id_of(headers: Mapping[str, str]) -> Optional[int]:
    """The caller's API key id, from ``x-user-key-id`` — trustworthy only where the guard rebuilt it
    from a verified identity. None when absent (a delegation, an older identity, the internal tier)."""
    raw = (headers.get(CLAIM_HEADERS["key_id"]) or "").strip()
    return int(raw) if raw.isdigit() and int(raw) > 0 else None


def credential_class_of(headers: Mapping[str, str]) -> str:
    """The caller's credential class, from ``x-user-credential-class`` — trustworthy only where the
    guard rebuilt it from a verified identity. A delegated identity always reads ``delegation``,
    whatever else it carries; a value outside :data:`CREDENTIAL_CLASSES`, or none (an older
    identity, the internal tier), reads ``""``. A decision that must be a person's own act asks for
    ``session`` and nothing else (positive evidence)."""
    if is_delegated(headers):
        return CREDENTIAL_DELEGATION
    value = (headers.get(CLAIM_HEADERS["credential_class"]) or "").strip().lower()
    return value if value in CREDENTIAL_CLASSES else ""
