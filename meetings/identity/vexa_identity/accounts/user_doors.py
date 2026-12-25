"""The operator's routes over users: create, find, read, change, delete. `X-Admin-API-Key` on every one.
The rules of finding and creating are in `users`.
"""
from datetime import datetime, timezone
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from vexa_identity.accounts import deletion, terms, users
from vexa_identity.accounts.users import UserAdminPatch, UserCreate
from vexa_identity.callers.admin_key import verify_admin_token
from vexa_identity.db import get_db
from vexa_identity.people.account_view import UserResponse
from vexa_identity.schema.models import User

router = APIRouter()


@router.post("/admin/users", response_model=UserResponse,
             dependencies=[Depends(verify_admin_token)])
async def create_user(user_in: UserCreate, response: Response,
                      db: AsyncSession = Depends(get_db)):
    # 201 with the new account, or 200 with the one that already holds the address.
    user, made = await users.create(db, user_in)
    response.status_code = status.HTTP_201_CREATED if made else status.HTTP_200_OK
    return UserResponse.model_validate(user)


# The dashboard's sign-in asks here for the account before it mints a session token.
@router.get("/admin/users/email/{email}", response_model=UserResponse,
            dependencies=[Depends(verify_admin_token)])
async def get_user_by_email(email: str, db: AsyncSession = Depends(get_db)):
    user = await users.find_by_email(db, email)
    if not user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="User not found")
    return UserResponse.model_validate(user)


# TEST USERS (#1783, app.dev tooling): the accounts on the reserved `example.test` domain, for the
# terminal's "Test users…" — which exists only where VEXA_DEV_TEST_USERS=1. Declared before
# `/admin/users/{user_id}` so the path is not read as an id.
@router.get("/admin/users/test-users", response_model=List[UserResponse],
         dependencies=[Depends(verify_admin_token)])
async def list_test_users(db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(
        select(User).where(func.lower(User.email).like("%@example.test")).order_by(User.id).limit(200)
    )).scalars().all()
    return [UserResponse.model_validate(u) for u in rows]


@router.get("/admin/users/{user_id}", response_model=UserResponse,
         dependencies=[Depends(verify_admin_token)])
async def get_user_by_id(user_id: int, db: AsyncSession = Depends(get_db)):
    user = await db.get(User, user_id)
    if not user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="User not found")
    return UserResponse.model_validate(user)


@router.patch("/admin/users/{user_id}", response_model=UserResponse,
           dependencies=[Depends(verify_admin_token)])
async def patch_user_by_id(user_id: int, patch: UserAdminPatch,
                           db: AsyncSession = Depends(get_db)):
    user = (
        await db.execute(
            select(User).where(User.id == user_id).with_for_update()
        )
    ).scalar_one_or_none()
    if not user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="User not found")
    if patch.max_concurrent_bots is not None:
        user.max_concurrent_bots = patch.max_concurrent_bots
    if patch.data:
        user.data = {
            **(user.data or {}),
            **patch.data.model_dump(exclude_unset=True),
        }
    await db.commit()
    await db.refresh(user)
    return UserResponse.model_validate(user)


@router.post("/admin/users/{user_id}/terms", response_model=UserResponse,
             dependencies=[Depends(verify_admin_token)])
async def accept_terms(user_id: int, accepted: terms.TermsAccepted, db: AsyncSession = Depends(get_db)):
    """Keep that this account accepted a version of the operator's terms, at this instant. Sent again it changes
    nothing: the first instant stays."""
    user = (await db.execute(select(User).where(User.id == user_id).with_for_update())).scalar_one_or_none()
    if not user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="User not found")
    try:
        user.data = terms.with_accepted(user.data, accepted.version, datetime.now(timezone.utc))
    except terms.TooManyVersions:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="This account holds too many versions of the terms")
    await db.commit()
    await db.refresh(user)
    return UserResponse.model_validate(user)


@router.delete("/admin/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT,
            dependencies=[Depends(verify_admin_token)])
async def delete_user_by_id(user_id: int, db: AsyncSession = Depends(get_db)):
    """Delete one person and everything stored for them, recordings included. It cannot be undone.

    204 once all of it is gone. Any other answer than 404 or 503 leaves the account closed and its deletion
    pending: it is tried again until it succeeds (`deletion`). It does not touch what other services own:
    the workspace volume, redis, the flows lanes."""
    await deletion.delete_now(db, user_id)


@router.delete("/admin/users/{user_id}/deletion", response_model=UserResponse,
            dependencies=[Depends(verify_admin_token)])
async def withdraw_deletion(user_id: int, db: AsyncSession = Depends(get_db)):
    """Withdraw a deletion that is still pending: the account is open again. Meetings it has already erased
    do not come back. 404 when none is pending."""
    return UserResponse.model_validate(await deletion.withdraw(db, user_id))
