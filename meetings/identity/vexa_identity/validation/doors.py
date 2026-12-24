"""The gateway's authz oracle — `POST /internal/validate`: a bearer in, the identity it names out.

Every resolver asks here (the gateway, flows, the terminal's server), so none of them holds a token
table or the delegation key. Two kinds of bearer answer the same shape, `ValidatedIdentity`:

  * an API key (`vxa_…`): the account behind it, its scopes (`["legacy"]` for an unscoped row) and
    THE admin test (`admin_claim.is_admin`). An expired key is 401; a hit stamps `last_used_at`, at
    most once a minute (`api_keys.LAST_USED_RESOLUTION`).
  * a delegation token (`vxd_…`, delegation.v1), minted per dispatch by a service that holds the
    same key and verified with `VEXA_MCP_DELEGATION_SECRET`. It
    says WHO the worker acts for and the ceiling the dispatch was granted. The account must still
    exist: a token minted for a deleted user names nobody. Scopes are the two service domains a
    person's agent acts in (`bot`, `tx`) — never `browser`, never admin — and the ceiling travels on
    as `delegation`, for the services to enforce.

A DELEGATION ANSWER GOES ONLY TO A CALLER THAT ASKED FOR ONE. A worker's 200 looks like a person's
200 plus two fields, so a resolver that predates delegation reads it as the person and drops the
ceiling. A caller therefore declares that it reads `delegation`, with `ACCEPTS_DELEGATION_HEADER`
set to `1` (identity.v1 `AcceptsDelegationHeader`); to any other caller a `vxd_` bearer is refused
exactly like a bearer nobody answers to (401 `Invalid token`). An old resolver in front of this
identity fails closed instead of forwarding the worker as its person.

Internal tier, failing closed (`callers/internal_secret.py`). The request and the response are
named models, so this wire is declared here once. A field that does not apply to a bearer is OMITTED,
never sent as null (`response_model_exclude_unset`) — the shape every caller has always read.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from vexa_identity.callers.internal_secret import check_internal
from vexa_identity.db import get_db
from vexa_identity.validation import api_keys, delegation_tokens
from vexa_identity.validation.answer import INVALID_TOKEN, ValidatedIdentity, ValidateRequest

#: The request header a resolver sets, to `ACCEPTS_DELEGATION_VALUE`, to say it reads `delegation`
#: (identity.v1 `AcceptsDelegationHeader`). In the `x-vexa-internal-` family, which the gateway never
#: forwards from a client.
ACCEPTS_DELEGATION_HEADER = "x-vexa-internal-accepts-delegation"
ACCEPTS_DELEGATION_VALUE = "1"

router = APIRouter()


@router.post("/internal/validate", include_in_schema=False, response_model=ValidatedIdentity,
             response_model_exclude_unset=True)
async def validate_token(payload: ValidateRequest, request: Request,
                         db: AsyncSession = Depends(get_db)):
    check_internal(request)  # fail closed: no secret configured → 503
    token = payload.token or ""
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Missing token")
    await api_keys.bound_reads(db)
    if not delegation_tokens.is_delegation_token(token):
        return ValidatedIdentity.model_validate(await api_keys.judge(token, db))
    if not accepts_delegation(request):
        # A caller that did not declare it reads `delegation` would take the worker for its person: to that
        # caller this bearer names nobody.
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail=INVALID_TOKEN)
    return ValidatedIdentity.model_validate(await delegation_tokens.judge(token, db))


def accepts_delegation(request: Request) -> bool:
    """Did the caller declare that it reads a delegation answer? Exactly `1`; anything else is no."""
    return (request.headers.get(ACCEPTS_DELEGATION_HEADER) or "").strip() == ACCEPTS_DELEGATION_VALUE
