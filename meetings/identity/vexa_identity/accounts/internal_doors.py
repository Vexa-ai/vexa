"""What other services ask about a user: the id behind an address, the address, the identity, whether they
are an administrator, whether a key is still live. `X-Internal-Secret` on every one.
"""
from datetime import datetime
from typing import Any, Dict

from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import attributes

from vexa_identity.accounts import users
from vexa_identity.accounts.users import UserCreate
from vexa_identity.callers.internal_secret import check_internal
from vexa_identity.db import get_db
from vexa_identity.membership import principals as principals_mod
from vexa_identity.people import pending_deletion
from vexa_identity.people.load import load_user
from vexa_identity.person.profile import company_verification
from vexa_identity.schema.models import APIToken, User
from vexa_identity.signin import admin_account, admin_claim
from vexa_identity.validation.answer import identity_of

router = APIRouter()


class EmailVerifiedRequest(BaseModel):
    """The terminal's word that the account's address was proven at sign-in."""
    via: str = Field(..., max_length=48, description="magic_link, or oidc:<provider>")


# --- GET /internal/users/by-email/{email} → JUST the id, for the internal tier ---
# The post-meeting run mounts the desks of the people who were in the meeting, and it starts
# from the invite's ATTENDEE addresses. agent-api therefore has to turn an address into a
# subject, and until this route existed it had only two ways to do it, both wrong:
#
#   * `GET /admin/users/email/{email}`, which is gated by `verify_admin_token` — a credential
#     that can also CREATE and PATCH users. Handing agent-api an admin token so it can ask one
#     read-only question is a permanent over-grant for a temporary need.
#   * guessing the subject from a speaker's display name, which mounts the WRONG HUMAN'S desk.
#     Not a risk worth carrying at any price.
#
# So: the narrowest possible door. Same internal-secret tier the gateway's authz oracle already
# uses, and the response is ONLY the id. Never name, never email, never scopes, never `data` —
# the caller already knows the address it asked about, and everything else would be a new
# disclosure this question does not need. A route that answers exactly one question cannot be
# repurposed into a directory.
#
# 404 for an unknown address is deliberate and safe here: the caller is already inside the
# internal tier, so this leaks nothing to anyone who was not trusted with far more. The mount
# path treats it as "no subject yet — skip this desk", and the drop step creates it afterwards.
@router.get("/internal/users/by-email/{email}", include_in_schema=False)
async def internal_user_id_by_email(email: str, request: Request,
                                    db: AsyncSession = Depends(get_db)):
    check_internal(request)
    # Case-folded — the mount path reads this one, so an exact match here silently
    # drops a mixed-case signup out of every meeting room they are actually in.
    user = (await db.execute(
        select(User).where(func.lower(User.email) == email.lower())
    )).scalars().first()
    if not user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="User not found")
    return {"id": user.id}


# The reverse of the door above: a subject's verified address, for meeting-api to name the
# people a meeting is shared with on its OWNER's access list (Vexa-ai/vexa#1801). Readers who
# redeemed a share before meeting-api kept a roster carry only an id; this is how that roster is
# backfilled. Internal tier only, like every route on this prefix — an owner's view never
# reaches identity directly, and a subject with no address answers 404.
@router.get("/internal/users/{user_id}/email", include_in_schema=False)
async def internal_user_email(user_id: int, request: Request,
                              db: AsyncSession = Depends(get_db)):
    # This reads one named person's address by path id.
    check_internal(request)
    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if not user or not user.email:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="User not found")
    return {"id": user.id, "email": user.email}


# The flows tier's way to put a person on the platform (an invite's organiser, a meeting's
# attendees, an allow-listed sender) WITHOUT the admin key: the admin key also mints any user's
# tokens and patches any account, and flows holds no credential that can do either. Same
# creation as POST /admin/users — one point a person enters, one onboarding fact — and an
# answer of exactly the id and the address, so the door cannot be read as a directory.
@router.post("/internal/users", include_in_schema=False)
async def internal_ensure_user(request: Request, response: Response,
                               payload: Dict[str, Any] = Body(...),
                               db: AsyncSession = Depends(get_db)):
    check_internal(request)
    email = str((payload or {}).get("email") or "").strip()
    if "@" not in email:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="email required")
    name = (payload or {}).get("name")
    user, made = await users.create(db, UserCreate(email=email, name=str(name) if name else None))
    response.status_code = status.HTTP_201_CREATED if made else status.HTTP_200_OK
    return {"id": user.id, "email": user.email}


# A person's identity as the edge would stamp it for their own key, minus the scopes: the
# gateway's service door signs it, with the fixed scopes the door grants, onto the meetings calls
# the flows tier makes for that person — so flows never holds a token of theirs. A workspace
# principal is not a person and has none.
@router.get("/internal/users/{user_id}/identity", include_in_schema=False)
async def internal_user_identity(user_id: str, request: Request,
                                 db: AsyncSession = Depends(get_db)):
    check_internal(request)
    user = await load_user(user_id, db)
    from vexa_identity.membership import principals as principals_mod  # noqa: PLC0415
    if principals_mod.is_principal_account(user):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Unknown user")
    is_admin = admin_claim.is_admin(user.email, user.data, admin_claim.admin_emails()[0])
    return identity_of(user, scopes=[], is_admin=is_admin)


@router.get("/internal/users/{user_id}/is-admin", include_in_schema=False)
async def user_is_admin(user_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    """Is THIS subject the instance admin? The role oracle agent-api asks before it mounts the
    organisation tier read-write. It exists because the admin is CLAIMED at first sign-in — long
    after any deployment env was written — so an env allow-list could never have been the
    definition of who may rewrite how every agent in the company behaves."""
    check_internal(request)
    user = await load_user(user_id, db)
    # `admin_account` is the question agent-api actually asks before it lets anybody write
    # `_global`: is this the deployment's dedicated admin account (signin/admin_account.py)? It is
    # NOT `is_admin` — the instance admin is a person, and a person's chats read `_global` only.
    return {"user_id": user.id, "email": user.email,
            "is_admin": admin_claim.is_admin(user.email, user.data, admin_claim.admin_emails()[0]),
            "admin_account": admin_account.is_admin_account(user.email, user.data)}


# --- internal tier: is one of a person's API keys still live? Read-only: it stamps no last-used
#     time. meeting-api asks it before it starts a bot request that waited in its admission
#     queue, naming the key by the id /internal/validate answered as `key_id` (never the key).
@router.get("/internal/users/{user_id}/api-keys/{key_id}", include_in_schema=False)
async def internal_api_key_state(user_id: int, key_id: int, request: Request,
                                 db: AsyncSession = Depends(get_db)):
    check_internal(request)
    row = (await db.execute(
        select(APIToken.id, APIToken.expires_at, User.data).join(User, APIToken.user_id == User.id)
        .where(APIToken.id == key_id, APIToken.user_id == user_id)
    )).first()
    active = (row is not None and (row.expires_at is None or row.expires_at >= datetime.utcnow())
              and not pending_deletion.is_pending(row.data))
    return {"active": active}


@router.put("/internal/users/{user_id}/email-verified", include_in_schema=False)
async def put_email_verified(user_id: str, payload: EmailVerifiedRequest, request: Request,
                             db: AsyncSession = Depends(get_db)):
    """RECORD that this account's address was proven at sign-in: the terminal asks after an
    emailed sign-in link was redeemed (`magic_link`) or an identity provider vouched for the
    address (`oidc:<provider>`). A direct login without proof of the inbox never calls it. It is
    what lets a company domain be verified through an admin email on it (`public_profile`).
    Internal tier: it writes one named person's account."""
    check_internal(request)
    from sqlalchemy.orm import attributes

    user = await load_user(user_id, db, for_update=True)
    data = user.data if isinstance(user.data, dict) else {}
    try:
        new_data = company_verification.record_email_verified(data, str(user.email or ""), via=payload.via)
    except company_verification.Refused as r:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=r.detail)
    user.data = new_data
    try:
        attributes.flag_modified(user, "data")
    except Exception:  # noqa: BLE001 — a plain object in the offline tests
        pass
    db.add(user)
    await db.commit()
    return {"verified": new_data[company_verification.EMAIL_VERIFIED_KEY]["email"]}
