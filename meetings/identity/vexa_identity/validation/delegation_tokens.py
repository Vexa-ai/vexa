"""Checking a worker's delegation token: who the worker acts for, and the ceiling its dispatch was granted.

The token is minted per dispatch (delegation.v1) and verified with `VEXA_MCP_DELEGATION_SECRET`; it is admitted
only while its minter still holds it live. The answer is the person's, narrowed: scopes are the two service
domains only, memberships are cut to the ceiling, and `is_admin` is always False. Whether the person is an admin
travels as a fact about them (`person_is_admin`), never as a role the worker holds.

| detail                                                  | Status | When                                                       |
|---------------------------------------------------------|--------|------------------------------------------------------------|
| `Delegation tokens are not accepted on this deployment` | 401    | the secret is unset                                        |
| `Invalid delegation: <reason>`                          | 401    | the contract's own reasons, no `jti`, or not admitted      |
| `Invalid delegation: malformed`                         | 401    | `sub` is not an account id                                 |
| `Invalid delegation: scope`                             | 401    | regime, workspaces, audience or grants describe no ceiling |
| `Invalid delegation: principal`                         | 401    | the principal claims disagree with identity's table        |
| `Invalid delegation: no such user`                      | 401    | the account is gone                                        |
| `Delegation revocation store unavailable`               | 503    | the store cannot be read; API keys are unaffected          |
"""
from __future__ import annotations

import os
from typing import Any, Dict

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from vexa_identity import delegation as contract
from vexa_identity import logs as obs
from vexa_identity.bot_limits.limits import bot_cap
from vexa_identity.delegation import is_delegation_token
from vexa_identity.membership import principals
from vexa_identity.people import pending_deletion
from vexa_identity.schema.models import User
from vexa_identity.signin import admin_claim
from vexa_identity.validation import delegation_revocation as revocation
from vexa_identity.validation.answer import identity_of

__all__ = ["DELEGATED_SCOPES", "REVOCATION_UNAVAILABLE", "is_delegation_token", "judge"]

#: What a worker may do at the edge: act in the two service domains for the person it names. Never `browser`,
#: never anything operator-shaped.
DELEGATED_SCOPES = ("bot", "tx")

#: Whether the token's unit ended cannot be known, so the token is not answered for.
REVOCATION_UNAVAILABLE = "Delegation revocation store unavailable"


def refused(reason: str) -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detail=f"Invalid delegation: {reason}")


async def judge(token: str, db: AsyncSession) -> Dict[str, Any]:
    """The `ValidatedIdentity` fields of the account a delegation token names."""
    claims = await verified_claims(token)
    try:
        uid = int(str(claims["sub"]))
    except (TypeError, ValueError):
        raise refused("malformed")
    ceiling = ceiling_of(claims.get("scope"))
    room = await workspace_principal(db, uid, claims, ceiling)
    user = (await db.execute(select(User).where(User.id == uid))).scalar_one_or_none()
    if user is None or pending_deletion.is_pending(user.data):
        raise refused("no such user")
    resp = identity_of(user, scopes=list(DELEGATED_SCOPES), is_admin=False)
    narrow_to_ceiling(resp, ceiling, subject=str(uid))
    resp["delegation"] = ceiling
    if room is not None:
        principal_workspaces(resp, [str(w) for w in ceiling["workspaces"]])
        ceiling["principal_kind"] = contract.PRINCIPAL_KIND_WORKSPACE
        ceiling["principal_workspace"] = room.workspace_id
        ceiling["on_behalf_of"] = contract.principal_of(claims)["on_behalf_of"]
        ceiling["bills_to"] = int(room.bills_to)
        resp["max_concurrent"] = await payer_bot_cap(db, int(room.bills_to))
    if claims.get("target"):
        ceiling["target"] = str(claims["target"])
    # The session the token was minted for, passed on so the gateway signs it into the identity it forwards;
    # never a grant.
    if isinstance(claims.get("unit"), str) and claims["unit"].strip():
        ceiling["unit"] = claims["unit"].strip()
        obs.set_session(ceiling["unit"])
    obs.log_event("delegation_validated", audience="system", user_id=str(uid),
                  fields={"regime": ceiling["regime"],
                          **({"principal_kind": "workspace"} if room is not None else {})})
    # A workspace is never the admin: the payer's admin bit is not the room's to borrow.
    resp["person_is_admin"] = room is None and admin_claim.is_admin(
        user.email, user.data, admin_claim.admin_emails()[0])
    resp["person_admin_account"] = room is None and bool(resp["admin_account"])
    resp["admin_account"] = False
    resp["credential_class"] = "delegation"
    return resp


async def verified_claims(token: str) -> Dict[str, Any]:
    """The token's claims, once its signature verifies and its minter still holds it live."""
    secret = os.environ.get("VEXA_MCP_DELEGATION_SECRET", "")
    if not secret:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED,
                            detail="Delegation tokens are not accepted on this deployment")
    try:
        claims = contract.verify_delegation(secret, token)
        jti = claims.get("jti")
        if not isinstance(jti, str) or not jti:
            raise contract.Malformed("delegation token names no jti")
        # An evicted or never-written live record refuses the token, as a revocation does.
        if not await revocation.is_admitted(jti):
            raise contract.Revoked("delegation token has been revoked")
    except contract.DelegationError as e:
        raise refused(e.reason)
    except revocation.Unavailable:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=REVOCATION_UNAVAILABLE)
    return claims


def ceiling_of(scope: Any) -> Dict[str, Any]:
    """A signed token's `scope` as the sealed ceiling (identity.v1 ValidateDelegation), or a 401: a
    regime outside `human`/`autonomous`, or workspaces that are neither `"*"` nor a list of slugs,
    describe no ceiling the services behind the gateway could enforce."""
    scope = scope if isinstance(scope, dict) else {}
    regime, workspaces = scope.get("regime"), scope.get("workspaces")
    if regime not in ("human", "autonomous") or not (
            workspaces == "*" or (isinstance(workspaces, list)
                                  and all(isinstance(w, str) for w in workspaces))):
        raise refused("scope")
    out: Dict[str, Any] = {"regime": regime, "workspaces": workspaces}
    if contract.is_shared(scope):
        out["shared"] = True    # carried on, so every service can refuse a person-wide read
    # WHO READS IT, BEYOND "OTHER PEOPLE" (rooms): carried on only beside `shared`, so a service can
    # answer a cross-org room with public fields only. A value that is not the one word is refused.
    if "audience" in scope:
        if not contract.is_cross_org(scope) or not out.get("shared"):
            raise refused("scope")
        out["audience"] = contract.AUDIENCE_CROSS_ORG
    # A ROUTINE'S GRANTS, carried on only when well-formed: a list inside the closed vocabulary,
    # beside the routine that holds them, on an autonomous turn. Anything else names no grant a
    # service could honour, so the token is refused rather than read generously.
    grants, flow = scope.get("grants"), scope.get("flow")
    if grants is not None or flow is not None:
        try:
            clean = contract.clean_grants(grants if isinstance(grants, list) else None)
        except ValueError:
            raise refused("scope")
        if (not clean or not isinstance(grants, list) or clean != grants or regime != "autonomous"
                or not isinstance(flow, str) or not flow.strip()):
            raise refused("scope")
        out["grants"] = clean
        out["flow"] = flow.strip()
    return out


async def workspace_principal(db: AsyncSession, uid: int, claims: Dict[str, Any], ceiling: Dict[str, Any]) -> Any:
    """The principal's row when the token names a workspace principal (a room's turn), None for a person.

    A principal's `sub` is its own account id, a row that owns nothing of a person's, so no service reaches a
    member's things through it. The claims must agree with identity's table: kind, workspace, active, a payer, a
    shared turn with a listed ceiling, and no grants."""
    principal = contract.principal_of(claims)
    if principal["kind"] != contract.PRINCIPAL_KIND_WORKSPACE:
        if claims.get("principal_kind") is not None:
            raise refused("principal")
        return None
    row = await principals.lookup(db, uid)
    if (row is None or row.kind != principals.KIND_WORKSPACE or row.status != principals.STATUS_ACTIVE
            or row.workspace_id != principal["workspace"] or not row.bills_to
            or not principal["on_behalf_of"] or not ceiling.get("shared")
            or not isinstance(ceiling.get("workspaces"), list) or "grants" in ceiling):
        raise refused("principal")
    return row


def narrow_to_ceiling(resp: Dict[str, Any], ceiling: Dict[str, Any], *, subject: str) -> None:
    """Cut the person's memberships to the ceiling: services grant a read of a meeting bound to any workspace
    listed here. Writes are narrowed by their own rule, never by the read result: reads include `_global`, which
    a worker must not write because its person happens to edit it."""
    for field, allows in (("workspaces", contract.ceiling_reads), ("writable_workspaces", contract.ceiling_allows)):
        if field in resp:
            resp[field] = [w for w in resp[field] if allows(ceiling["workspaces"], w, subject=subject)]


def principal_workspaces(resp: Dict[str, Any], listed: list) -> None:
    """A workspace principal holds no memberships: it reads its own workspace and what the ceiling mounts
    read-only, and writes only what the ceiling lists without the read-only prefix."""
    read_only = contract.READ_ONLY_PREFIX
    resp["workspaces"] = sorted({w[len(read_only):] if w.startswith(read_only) else w for w in listed})
    writable = sorted({w for w in listed if not w.startswith(read_only)})
    if writable:
        resp["writable_workspaces"] = writable
    else:
        resp.pop("writable_workspaces", None)


async def payer_bot_cap(db: AsyncSession, bills_to: int) -> int | None:
    """A room's bots are its payer's: the payer's cap, or 0 (no bots) when the payer's row is gone or going."""
    payer = (await db.execute(select(User).where(User.id == bills_to))).scalar_one_or_none()
    return bot_cap(int(payer.max_concurrent_bots), data=payer.data) \
        if payer is not None and not pending_deletion.is_pending(payer.data) else 0
