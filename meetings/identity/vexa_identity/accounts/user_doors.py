"""The operator's routes over users: create, find, read, change, delete. `X-Admin-API-Key` on every one.
The rules of finding and creating are in `users`.
"""
import logging
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import delete, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from vexa_identity.accounts import erasure as account_erase_mod, users
from vexa_identity.accounts.users import UserAdminPatch, UserCreate
from vexa_identity.callers.admin_key import verify_admin_token
from vexa_identity.db import get_db
from vexa_identity.membership import orgs as orgs_mod
from vexa_identity.people.account_view import UserResponse
from vexa_identity.person.photo import storage as photo_storage_mod
from vexa_identity.schema.models import APIToken, Meeting, MeetingSession, PersonPhoto, Transcription, User

logger = logging.getLogger("admin_api")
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


@router.delete("/admin/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT,
            dependencies=[Depends(verify_admin_token)])
async def delete_user_by_id(user_id: int, db: AsyncSession = Depends(get_db)):
    """DELETE one person and everything keyed to them. Irreversible.

    WHY IT HAS TO EXIST. There was no per-user delete anywhere in the product, so the only way
    to remove somebody was `blank-instance.sh`, which deletes EVERY person on the stack — the
    instrument for "reset one test subject" was a wipe of the whole instance. The rule
    (`subject_reset`) is the caller that needs it: a state re-entered in seconds, the instance
    never blanked.

    IT DELETES EXPLICITLY, IN FK ORDER, because the cascade does not exist: `meetings.user_id`
    is a plain Integer with no ForeignKey to `users`, so removing the row alone would leave
    that person's meetings, sessions and transcripts behind, owned by an id that no longer
    names anybody — the ghost-identity failure the rig hit on 2026-09-02, one layer down. The
    order is the one `blank-instance.sh` documents: transcriptions → meeting_sessions →
    meetings → api_tokens → the user.

    It does NOT touch the workspace volume, redis, or the flows lanes: those stores belong to
    other services, and a route that reached into them would be this service writing three
    surfaces it does not own. `subject_reset` clears them through their own owners. Two
    exceptions, each asked through the owner's own door before anything is deleted here: the
    meetings with their recordings (`account_erase.erase_meetings`, meeting-api), and an
    individual account's personal CRM (`orgs.erase_personal_crm`, crm-api), whose org of one goes too.

    Both owners are waited for with NO transaction open: an erase may take minutes, and a database
    that ends idle transactions (60 s on Compose and Helm) would fail the delete after it.
    """
    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if not user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="User not found")
    meetings_of = select(Meeting.id).where(Meeting.user_id == user_id)
    known = {row[0] for row in (await db.execute(meetings_of)).all()}
    own_crm = await orgs_mod.has_personal(db, user)
    await db.rollback()   # ends the read's transaction; nothing was written
    # FIRST: the meeting rows are all that names the recording files.
    await account_erase_mod.erase_meetings(user_id)
    if own_crm:
        await orgs_mod.erase_personal_crm(user_id)

    user = (await db.execute(
        select(User).where(User.id == user_id).with_for_update()
        .execution_options(populate_existing=True)
    )).scalar_one_or_none()
    if not user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="User not found")
    meeting_ids = [row[0] for row in (await db.execute(meetings_of)).all()]
    if set(meeting_ids) - known or (not own_crm and await orgs_mod.has_personal(db, user)):
        # Added while the owners were erasing: deleting these rows would leave their files or CRM behind.
        raise HTTPException(status.HTTP_409_CONFLICT,
                            detail="something was added to this account while it was being erased; the "
                            "account was not deleted. Call again")
    if meeting_ids:
        await db.execute(delete(Transcription).where(
            Transcription.meeting_id.in_(meeting_ids)))
        await db.execute(delete(MeetingSession).where(
            MeetingSession.meeting_id.in_(meeting_ids)))
        await db.execute(delete(Meeting).where(Meeting.id.in_(meeting_ids)))
    await orgs_mod.delete_personal(db, user_id)
    await db.execute(delete(APIToken).where(APIToken.user_id == user_id))
    await db.execute(delete(PersonPhoto).where(PersonPhoto.user_id == user_id))
    await db.delete(user)
    await db.commit()
    # Their photos' bytes live in the object store (`person/photo/storage.py`): removed with them.
    photos = photo_storage_mod.from_env()
    if photos is not None:
        try:
            photos.delete_person(user_id)
        except Exception:  # noqa: BLE001 — the row is gone; say so loudly, the objects need a sweep
            logger.error("user %s deleted but their photo objects were not (person-photos/%s/)", user_id, user_id)
    return None
