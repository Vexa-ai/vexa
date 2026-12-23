"""`ValidatedIdentity`, the declared answer of `/internal/validate`, and the request that asks for it (identity.v1).

`identity_of` fills the fields both kinds of credential share; each kind adds its own.
"""
from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict

from vexa_identity.bot_limits.limits import bot_cap
from vexa_identity.person.profile.company_verification import email_is_verified
from vexa_identity.schema.models import User
from vexa_identity.signin import admin_account

#: The refusal for a bearer nobody answers to, and for a delegation token presented by a caller that
#: did not declare it reads one. One string, so the two cannot be told apart.
INVALID_TOKEN = "Invalid token"

#: The membership roles that may write into a shared workspace (viewer < contributor < owner).
WRITE_ROLES = frozenset({"contributor", "owner"})


class ValidateRequest(BaseModel):
    """The bearer to resolve. A missing or empty `token` is a 401 ("Missing token"), not a 422: it is
    an answer about the bearer, which is what every caller branches on."""
    model_config = ConfigDict(extra="forbid")
    token: Optional[str] = None


class DelegationCeiling(BaseModel):
    """The dispatch's ceiling, copied from the delegation token's `scope` and `target`, and its `unit`."""
    regime: Literal["human", "autonomous"]        # as minted (delegation.regime_for_trigger)
    workspaces: Union[Literal["*"], List[str]]    # "*" (human regime) or the isolation set
    target: Optional[str] = None                  # the chat's default workspace; omitted when none
    unit: Optional[str] = None                    # the agent unit (session) it was minted for
    # a turn other people read (delegation.v1 scope.shared); omitted on a private turn
    shared: Optional[Literal[True]] = None
    # some readers of that shared turn are outside the org (delegation.v1 scope.audience, rooms)
    audience: Optional[Literal["cross_org"]] = None
    # a routine's delegated authority (delegation.v1 scope.grants + scope.flow):
    # the unattended verbs its person granted it, and the routine they belong to; omitted when none
    grants: Optional[List[str]] = None
    flow: Optional[str] = None
    # Since 0.13.4 the token may name a WORKSPACE principal (a room's turn); `user_id` is then that
    # principal's own id, `bills_to` the account it debits. Omitted for a person's worker.
    principal_kind: Optional[Literal["workspace"]] = None
    principal_workspace: Optional[str] = None
    on_behalf_of: Optional[str] = None
    bills_to: Optional[int] = None


class ValidatedIdentity(BaseModel):
    """Who the bearer is. The first five fields and `credential_class` are always present; the rest
    only when they apply."""
    user_id: int
    scopes: List[str]
    # the per-user bot cap; None for a pay-as-you-go account while the bot limit switch is off (no cap:
    # meeting-api runs no pre-check)
    max_concurrent: Optional[int]
    email: str
    # THE admin test (admin_claim.is_admin) for an API key; always False for a worker's delegation.
    # The terminal's admin gate reads this and holds no list of its own.
    is_admin: bool
    webhook_url: Optional[str] = None             # the account's webhook, when one is set
    webhook_secret: Optional[str] = None          # only beside a webhook_url
    webhook_events: Optional[Dict[str, Any]] = None
    # The caller's shared-workspace membership ids (from the derived users.data.memberships[]), so
    # the gateway can inject x-user-workspaces → meeting-api authorizes a member's transcript
    # subscribe. Present when the account carries a membership list. For a delegation token, only
    # the memberships inside the dispatch's ceiling (`delegation_tokens`).
    workspaces: Optional[List[str]] = None
    # The subset the caller may WRITE into (contributor or owner), so meeting-api can refuse to bind
    # a meeting into a workspace its owner only reads. Bounded by the same ceiling for a delegation.
    writable_workspaces: Optional[List[str]] = None
    delegation: Optional[DelegationCeiling] = None   # delegation tokens only
    # WHO THE WORKER ACTS FOR, as a fact about that person — never a role the worker holds
    # (`is_admin` stays False). The MCP edge spends the deployment's operator key for a worker only
    # when its person is the instance admin AND the person is in the loop (regime `human`); it asks
    # the gateway, which reads this beside the regime. Delegation tokens only.
    person_is_admin: Optional[bool] = None
    # THE ADMIN ACCOUNT (signin/admin_account.py): the deployment's dedicated account, the only one
    # that writes `_global`. Always stated for an API key — positive evidence, so a resolver that
    # finds it missing (an older identity) reads "no". False for a worker's delegation token: a
    # worker is never the account; `person_admin_account` says whether its person is.
    admin_account: Optional[bool] = None
    person_admin_account: Optional[bool] = None
    # THE CREDENTIAL CLASS (MIGRATION-0010) — always stated, positive evidence: `session` for the
    # terminal's signed-in browser (minted only by `POST /internal/sessions`), `key` for every other
    # API key (legacy rows included), `delegation` for a worker's `vxd_` token. A decision that must
    # be a person's own act asks for `session`; a resolver that finds it missing reads "not one".
    credential_class: Literal["session", "key", "delegation"]
    # THE KEY, by its row id (never the key itself) — stated for an API key or a session, absent for a
    # worker's delegation token. A service that acts on a request later asks
    # `/internal/users/{id}/api-keys/{key_id}` whether the key is still live.
    key_id: Optional[int] = None
    # THE ADDRESS WAS PROVEN: `email` is the address a sign-in proved the person holds — an
    # emailed link they redeemed, or a provider that vouched for it (`email_is_verified`,
    # kept with the address it proves). Always stated, positive evidence: an account made with an
    # API call, or one whose address changed since, is `false`. Anything keyed by the address alone
    # (a CRM Person claim) asks for `true`; a resolver that finds it missing reads `false`.
    email_verified: bool = False


def identity_of(user: User, *, scopes: List[str], is_admin: bool) -> Dict[str, Any]:
    """The fields of a `ValidatedIdentity` for `user` — only the ones that apply."""
    data_blob = user.data if isinstance(user.data, dict) else {}
    is_account = admin_account.is_admin_account(user.email, data_blob)
    resp: Dict[str, Any] = {
        "user_id": user.id,
        "scopes": scopes,
        # The admin account launches no bot, whatever its row says: 0 is meeting-api's "no bots".
        "max_concurrent": bot_cap(user.max_concurrent_bots, is_account=is_account, data=data_blob),
        "email": user.email,
        "is_admin": is_admin,
        "admin_account": is_account,
        "email_verified": email_is_verified(data_blob, str(user.email or "")),
    }
    if data_blob.get("webhook_url"):
        resp["webhook_url"] = data_blob["webhook_url"]
        if data_blob.get("webhook_secret"):
            resp["webhook_secret"] = data_blob["webhook_secret"]
        if data_blob.get("webhook_events"):
            resp["webhook_events"] = data_blob["webhook_events"]
    memberships = data_blob.get("memberships")
    if isinstance(memberships, list):
        resp["workspaces"] = [str(m["workspace_id"]) for m in memberships
                              if isinstance(m, dict) and m.get("workspace_id")]
        writable = [str(m["workspace_id"]) for m in memberships
                    if isinstance(m, dict) and m.get("workspace_id")
                    and str(m.get("role") or "").lower() in WRITE_ROLES]
        if writable:   # present only when there is one, like the webhook fields
            resp["writable_workspaces"] = writable
    return resp
