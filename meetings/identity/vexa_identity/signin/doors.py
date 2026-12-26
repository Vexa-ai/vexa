"""The sign-in doors other services ask: the state of the instance, admission, claiming and releasing the
administrator role, and the provider identity an account is bound to.

The reason words come from `wire.py`, generated from `signin.v1`, so an answer never carries a reason the
contract does not know. An instance starts with no administrator unless `VEXA_ADMIN_EMAILS` names them;
`admin_claim.may_claim` alone decides who may claim the role, and the claim takes a database lock, so of
several concurrent claims exactly one wins.
"""
import logging
import socket
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import text as sa_text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import attributes

from vexa_identity import allow_list
from vexa_identity.callers.admin_key import verify_admin_token
from vexa_identity.callers.internal_secret import check_internal
from vexa_identity.db import get_db
from vexa_identity.deployment_settings.settings import read_platform_setting
from vexa_identity.people.load import load_user
from vexa_identity.signin import (admin_account, admin_claim, admission, claim_code,
                                  provider_subjects as provider_subjects_mod, wire as signin_wire)
from vexa_identity.signin.admin_claim import (ADMIN_CLAIM_LOCK, admin_claimed, claim_record, issue_admin_claim_code,
                                              write_claim_record)
from vexa_identity.signin.allowed_now import effective_allow

claim_log = logging.getLogger("admin_api.claim")
router = APIRouter()


class SigninAdmissionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(max_length=signin_wire.EMAIL_MAX_LENGTH)
    claim_code: Optional[str] = Field(default=None, max_length=signin_wire.CLAIM_CODE_MAX_LENGTH)
    via_invite: bool = False


class SigninAdmissionResponse(BaseModel):
    admitted: bool
    why: signin_wire.SigninReason

    @model_validator(mode="after")
    def _reason_matches_verdict(self):
        if self.admitted != (self.why in signin_wire.ADMITTED_REASONS):
            raise ValueError(f"admitted={self.admitted} cannot carry why={self.why!r}")
        return self


class NewAccountRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(max_length=allow_list.MAX_ENTRY_LEN)


class NewAccountAnswer(BaseModel):
    admitted: bool
    #: Is a sign-in list set at all? Without one a door that has a rule of its own goes by that.
    list_set: bool


class AdminClaimRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_id: int | str
    claim_code: Optional[str] = Field(default=None, max_length=signin_wire.CLAIM_CODE_MAX_LENGTH)


class AdminClaimResponse(BaseModel):
    claimed: bool
    admin_exists: bool
    why: signin_wire.ClaimReason


class ProviderSubjectBindRequest(BaseModel):
    """signin.v1 ``ProviderSubjectBindRequest``."""
    model_config = {"extra": "forbid"}

    subject: str = Field(pattern=provider_subjects_mod.SUBJECT_RE.pattern)


class ClaimCodeCheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claim_code: str = Field(max_length=signin_wire.CLAIM_CODE_MAX_LENGTH)


class ClaimCodeCheckResponse(BaseModel):
    valid: bool


class InstanceState(BaseModel):
    admin_exists: bool


async def _instance_state(db: AsyncSession) -> dict:
    """THE INSTANCE STATE, computed in exactly ONE place: does this instance have an admin — a
    claimed one, or the addresses VEXA_ADMIN_EMAILS names? It used to carry the company-layer
    gate as well; that gate is gone."""
    admins, _ = admin_claim.admin_emails()
    return {"admin_exists": bool(admins) or await admin_claimed(db)}


@router.get("/internal/instance", include_in_schema=False, response_model=InstanceState)
async def instance_status(request: Request, db: AsyncSession = Depends(get_db)):
    check_internal(request)
    return await _instance_state(db)


@router.get("/admin/instance", include_in_schema=False,
         dependencies=[Depends(verify_admin_token)])
async def instance_status_v012(db: AsyncSession = Depends(get_db)):
    """UPGRADE COMPATIBILITY for a 0.12 flows engine kept beside this tier. That engine gates
    every reaction on this read (admin key, fail-closed) and opens only on
    `global_setup == "completed"`. The answer is the 0.12 document, computed by the 0.12 rule
    from the `global_setup` row the instance already stores: an upgraded instance keeps exactly
    the gate it had, a fresh one (no row) reads `missing`. Nothing in 0.13 writes that row."""
    value = await read_platform_setting("global_setup", db)
    state = "completed" if str(value.get("state", "")).strip() == "completed" else "missing"
    return {"admin_exists": (await _instance_state(db))["admin_exists"],
            "global_setup": state, "company": value.get("company") or None}


@router.post("/internal/bootstrap-admin", include_in_schema=False, response_model=AdminClaimResponse)
async def bootstrap_admin(payload: AdminClaimRequest, request: Request,
                          db: AsyncSession = Depends(get_db)):
    """Claim the admin role for `user_id` IF `admin_claim.may_claim` allows it — which needs
    the one-time claim code (`claim_code`) unless VEXA_ADMIN_EMAILS already names the admins.
    Race-safe: under the advisory lock the first permitted caller claims and the code is retired
    in the same transaction, so every later caller gets claimed=False.

    Answers {"claimed", "admin_exists", "why"}; `why` is `claimed`, `admin-exists` (somebody
    holds the role, or VEXA_ADMIN_EMAILS names the admins), `bad-code` (no code, a wrong one, or
    one already used) or `not-allowed` (an allow-list is configured and this address is not on
    it)."""
    from sqlalchemy import text as sa_text
    from sqlalchemy.orm import attributes

    check_internal(request)
    user = await load_user(
        str(payload.user_id),
        db,
        for_update=True,
    )
    await db.execute(sa_text("SELECT pg_advisory_xact_lock(:key)"),
                     {"key": ADMIN_CLAIM_LOCK})
    admins, _ = admin_claim.admin_emails()
    claimed_already = await admin_claimed(db)
    code_ok = claim_code.matches(payload.claim_code, await claim_record(db))
    allowed, why = admin_claim.may_claim(
        user.email, admin_claimed=claimed_already, admins=admins,
        allow=await effective_allow(db), code_ok=code_ok)
    if not allowed:
        return {"claimed": False, "admin_exists": claimed_already or bool(admins), "why": why}
    data = dict(user.data or {})
    data["is_admin"] = True
    user.data = data
    attributes.flag_modified(user, "data")
    db.add(user)
    await write_claim_record(db, {})          # the code works once
    await db.commit()
    return {"claimed": True, "admin_exists": True, "why": why}


@router.post("/internal/signin-admission", include_in_schema=False,
          response_model=SigninAdmissionResponse)
async def signin_admission(payload: SigninAdmissionRequest, request: Request,
                           db: AsyncSession = Depends(get_db)):
    """MAY THIS ADDRESS SIGN IN? Asked by every terminal sign-in door BEFORE anything is created
    or sent (Vexa-ai/vexa#1783). Decided here because this service owns every input: the user
    rows, the claimed admin, VEXA_ADMIN_EMAILS, the `signin` settings row, and the
    VEXA_SIGNIN_ALLOW seed. The rule itself is `admission.decide`; the terminal holds no part
    of it.

    Answers `SigninAdmissionResponse` (signin.v1). The caller must read `admitted` as POSITIVE
    evidence — only a literal true admits — so an older admin-api with no such route (404), an
    unreachable one, or a malformed body all refuse. That is the fail-closed direction.

    Internal tier: the answer says whether an address has an account
    here, which is exactly the enumeration the sign-in form is built not to reveal, so this door
    is never open without the secret."""
    check_internal(request)
    admitted, why = await admission.admit(payload.email, db, claim_code_value=payload.claim_code,
                                     via_invite=bool(payload.via_invite))
    return {"admitted": admitted, "why": why}


@router.post("/admin/signin-admission", include_in_schema=False, response_model=NewAccountAnswer,
             dependencies=[Depends(verify_admin_token)])
async def new_account_admission(payload: NewAccountRequest, db: AsyncSession = Depends(get_db)):
    """MAY THIS ADDRESS GET AN ACCOUNT BY SIGNING IN? For a door that holds the admin key and not
    the internal secret: the dashboard asks before it makes an account. The answer is the same
    whether the address has an account or not, names no entry of the list and changes nothing."""
    allow = await effective_allow(db)
    admitted, _ = admission.decide(
        payload.email, user_exists=False, is_admin=False, admin_claimed=True, allow=allow,
        admins=admin_claim.admin_emails()[0], admin_accounts=admin_account.designated()[0])
    return {"admitted": admitted, "list_set": bool(allow)}


@router.post("/internal/admin-claim/check", include_in_schema=False,
          response_model=ClaimCodeCheckResponse)
async def admin_claim_check(payload: ClaimCodeCheckRequest, request: Request,
                            db: AsyncSession = Depends(get_db)):
    """Is this the live admin claim code? The terminal's claim screen asks before it lets a code
    ride a sign-in, so a typo is answered at once rather than as a sign-in that never arrives.
    True only while the claim is open (nobody claimed, VEXA_ADMIN_EMAILS empty)."""
    check_internal(request)
    admins, _ = admin_claim.admin_emails()
    valid = (not admins and not await admin_claimed(db)
             and claim_code.matches(payload.claim_code, await claim_record(db)))
    return {"valid": bool(valid)}


@router.post("/internal/release-admin", include_in_schema=False)
async def release_admin(payload: dict, request: Request, db: AsyncSession = Depends(get_db)):
    """RELEASE the admin role from a user so the instance can be claimed again — with a fresh
    claim code, which this answers (`claim_code`) and logs whenever no admin remains.

    The counterpart of bootstrap-admin, and it exists for one honest reason: an instance whose
    admin is a leftover TEST IDENTITY cannot rehearse first-run, and the alternative was hand
    surgery on a jsonb column by whoever remembered the query. A named route is auditable; a
    one-off UPDATE in somebody's shell is not. Internal-tier only, and it deliberately does NOT
    delete the user or anything they own — role, and only role."""
    from sqlalchemy.orm import attributes
    check_internal(request)
    user = await load_user(str(payload.get("user_id", "")), db, for_update=True)
    data = dict(user.data or {})
    had = data.pop("is_admin", None) is True
    user.data = data
    attributes.flag_modified(user, "data")
    db.add(user)
    await db.commit()
    body = {"user_id": user.id, "email": user.email, "released": had,
            **(await _instance_state(db))}
    # An instance handed back to first run needs a claim code to be claimed again. The caller
    # holds the internal secret, so it is given the code as well as the log.
    if not body["admin_exists"]:
        code, _ = await issue_admin_claim_code(
            db, host=socket.gethostname(), now=datetime.now(timezone.utc), force=True)
        if code:
            claim_log.warning(claim_code.announcement(code))
            body["claim_code"] = code
    return body


@router.put("/internal/users/{user_id}/provider-subject", include_in_schema=False)
async def put_provider_subject(user_id: str, payload: ProviderSubjectBindRequest, request: Request,
                               db: AsyncSession = Depends(get_db)):
    """BIND this account to the OAuth identity signing in to it (signin.v1
    ``ProviderSubjectBindRequest``; rule in ``signin/provider_subjects.py``). The terminal asks on
    every Google or Microsoft sign-in, after the account is found or created and before a token
    is minted: the first sign-in through a provider records its stable subject, a later one
    with the same subject passes, and one with another subject is refused with 409 and changes
    nothing. Internal tier: it writes one named person's account."""
    check_internal(request)
    return await _bind_provider_subject(user_id, payload.subject, db)


@router.put("/admin/users/{user_id}/provider-subject", include_in_schema=False,
            dependencies=[Depends(verify_admin_token)])
async def put_provider_subject_as_admin(user_id: str, payload: ProviderSubjectBindRequest,
                                        db: AsyncSession = Depends(get_db)):
    """The same binding for the dashboard, which holds the admin key and not the internal secret."""
    return await _bind_provider_subject(user_id, payload.subject, db)


async def _bind_provider_subject(user_id: str, subject: str, db: AsyncSession) -> dict:
    user = await load_user(user_id, db, for_update=True)
    data = user.data if isinstance(user.data, dict) else {}
    try:
        new_data, bound = provider_subjects_mod.bind(data, subject)
    except provider_subjects_mod.Mismatch as m:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            detail=f"this account is bound to another {m.args[0]} identity")
    if bound == "first":
        user.data = new_data
        attributes.flag_modified(user, "data")
        db.add(user)
        await db.commit()
    return {"bound": bound}
