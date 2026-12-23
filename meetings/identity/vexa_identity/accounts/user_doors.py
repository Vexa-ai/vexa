"""The operator's routes over users: create, find, read, change, delete. `X-Admin-API-Key` on every one.

`create_user` is the one point a person enters: the other doors that put a person on the platform call it.
"""
import logging
import time
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import delete, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from vexa_identity import events as events_mod
from vexa_identity.accounts import erasure as account_erase_mod
from vexa_identity.accounts.emails import normalise_email
from vexa_identity.accounts.users import UserAdminPatch, UserCreate
from vexa_identity.callers.admin_key import verify_admin_token
from vexa_identity.db import get_db
from vexa_identity.membership import orgs as orgs_mod
from vexa_identity.people.account_view import UserResponse
from vexa_identity.person.photo import storage as photo_storage_mod
from vexa_identity.schema.models import APIToken, Meeting, MeetingSession, PersonPhoto, Transcription, User
from vexa_identity.signin import admin_account

logger = logging.getLogger("admin_api")
router = APIRouter()


# --- admin tier: user + token CRUD ---
@router.post("/admin/users", response_model=UserResponse,
          dependencies=[Depends(verify_admin_token)])
async def create_user(user_in: UserCreate, response: Response,
                      db: AsyncSession = Depends(get_db)):
    # CASE-FOLDED, like the sign-in lookup two hundred lines down. An exact match
    # here means `Anna.Smith@acme.com` does not find the account `anna.smith@acme.com`, so
    # this route CREATES A SECOND ONE — a ghost with an empty desk that then receives the
    # meeting report while the real account gets nothing. Email is case-insensitive in its
    # domain and, in every provider we meet, in its local part too; one half of this service
    # already knew that.
    #
    # ORDER BY id — OLDEST WINS, on both halves of this question. An instance that already
    # holds case-variant duplicates (which is precisely the estate this fold exists for) has
    # more than one row matching, and `.first()` without an ORDER BY returns whichever row the
    # PLAN happened to reach first. That is not a stable answer: it can differ between this
    # route and `GET /admin/users/email/{email}`, and it can differ between two calls to the
    # same route after a vacuum. "Which of these accounts is the person" then has two answers,
    # and the desk, the meetings and the mail follow different ones. The oldest row is the one
    # that has the history.
    existing = (await db.execute(
        select(User).where(func.lower(User.email) == user_in.email.lower())
        .order_by(User.id)
    )).scalars().first()
    if existing:
        response.status_code = status.HTTP_200_OK
        return UserResponse.model_validate(existing)
    # ── the one point a person enters ────────────────────────────────────────────────────
    # FIVE independent paths onboard somebody — the control MCP's sign-in verbs, its OAuth door,
    # its shared account_for helper, the terminal's own auth, and the flows mail door when an
    # invite arrives from a stranger. They look like five places to publish `onboarding.completed`
    # and they are not: all five create the account HERE. The single point they already share is
    # where the fact belongs, which is why nothing else had to be refactored to make it true.
    #
    # The STAMP is written in the same transaction as the account, so the record that this person
    # was onboarded survives a publish that never lands — a later sweep can replay from it. That
    # ordering is the whole exactly-once guarantee: it holds against a replay, a restore, and a
    # second producer somebody adds later without reading this comment.
    #
    # STORED FOLDED — see `normalise_email`. New rows only; nothing rewrites an address already
    # in the table. The read fold above cannot serialise two concurrent creates in different
    # cases (both miss, both insert); folded on write, the second one hits the `users.email`
    # UNIQUE index that has always been there, and the handler below re-resolves it to the row
    # the first one made. The race closes on a constraint instead of on timing.
    u = User(email=normalise_email(user_in.email), name=user_in.name,
             max_concurrent_bots=user_in.max_concurrent_bots)
    u.data = {**(u.data or {}), "onboarding_completed_at": time.time()}
    # THE ADMIN ACCOUNT IS BORN HERE OR NOWHERE (signin/admin_account.py). A NEW row for an address
    # VEXA_ADMIN_ACCOUNT names is created as the deployment's dedicated admin account, in this
    # transaction. The existing-row branch above never reaches this line, so an everyday account
    # is never promoted into one — naming its address changes nothing about it.
    u.data = admin_account.stamp_for_new_row(u.email, u.data)
    if admin_account.is_stamped(u.data):
        u.max_concurrent_bots = admin_account.MAX_CONCURRENT_BOTS
    db.add(u)
    try:
        await db.commit()
    except IntegrityError:
        # The other half of the race committed first. This is a 200 on THEIR row, exactly as if
        # our lookup had seen it — never a 500, and never a second account.
        await db.rollback()
        winner = (await db.execute(
            select(User).where(func.lower(User.email) == user_in.email.lower())
            .order_by(User.id)
        )).scalars().first()
        if winner is None:
            raise
        response.status_code = status.HTTP_200_OK
        return UserResponse.model_validate(winner)
    await db.refresh(u)
    # FIRE-AND-FORGET. Identity tells flows; it does not ask it. A deployment with no flows
    # domain still onboards people, and so does one where flows is down — the publisher swallows
    # everything and the person is already committed above.
    # Guarded HERE as well as inside the publisher, and neither one alone is load-bearing: the
    # publisher swallows transport failures, this swallows a publisher that changes shape. The
    # thing being protected is a person's sign-in, and it must not depend on anyone remembering.
    #
    # `org` IS EMPTY, AND IT IS PRESENT. Identity holds no organisation for a person — there is
    # no org column, no org field on the create body, and no org anywhere in this service — so
    # the honest value is the empty one. It is emitted rather than omitted because a consumer
    # that finds the key missing cannot tell "identity has no org for them" from "identity did
    # not look", and would go and infer one from the email domain: a second place the answer
    # lives, which is what stating every ref exists to prevent. The earlier shape here read
    # `u.data.get("org")` on the dict assigned two lines above, so it was never anything but
    # None while LOOKING like a lookup — the worst version of this, because it reads as though
    # somebody checked.
    try:
        await events_mod.publish(
            events_mod.EVENT_ONBOARDING_COMPLETED,
            events_mod.onboarding_source_id(u.id),
            events_mod.onboarding_refs(u.id, events_mod.NO_ORG, events_mod.DEFAULT_SEAT))
    except Exception:  # noqa: BLE001 — a publish edge is not a dependency
        pass
    response.status_code = status.HTTP_201_CREATED
    return UserResponse.model_validate(u)


# --- GET /admin/users/email/{email} → resolve an existing user by email (api.v1). The dashboard
# login (send-magic-link → findUserByEmail) calls this to find an existing account before minting a
# session token, so a returning user resolves to their own identity (and meetings) rather than a new
# one. Mirrors create_user's lookup.
@router.get("/admin/users/email/{email}", response_model=UserResponse,
         dependencies=[Depends(verify_admin_token)])
async def get_user_by_email(email: str, db: AsyncSession = Depends(get_db)):
    # Case-folded — see `create_user`. This is the ASKING half of the same question,
    # and the two disagreeing is what mints the ghost: flows asks here, is told "no such
    # user", and creates one.
    # ORDER BY id — the same oldest-wins rule as `create_user`, and it has to be the SAME rule:
    # two case-folding lookups that disagree about which duplicate row is the person put the
    # desk on one account and the meetings on another.
    user = (await db.execute(
        select(User).where(func.lower(User.email) == email.lower())
        .order_by(User.id)
    )).scalars().first()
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
    # Their photos' bytes live in the object store (`photo_storage.py`): removed with them.
    photos = photo_storage_mod.from_env()
    if photos is not None:
        try:
            photos.delete_person(user_id)
        except Exception:  # noqa: BLE001 — the row is gone; say so loudly, the objects need a sweep
            logger.error("user %s deleted but their photo objects were not (person-photos/%s/)", user_id, user_id)
    return None


# --- POST /connect — a verified sign-in elsewhere gets its user and that user's own key, once
#     (signin/connect.py). No admin key and no internal secret: the raw ID token is the credential.
async def find_or_create(email: str, name: Optional[str], db: AsyncSession) -> int:
    made = await create_user(UserCreate(email=email, name=name), Response(), db)
    return made.id
