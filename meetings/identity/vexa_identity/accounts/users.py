"""Find and create a user: the rules every door over users shares, and what an operator may send about one.

A person enters the product at exactly one point, `create`, whichever door asked: the operator's route,
another service's, or a sign-in elsewhere.

Every lookup by address folds case and takes the oldest row. They must keep the same rule: two lookups that
disagree about which duplicate is the person put the desk on one account and the meetings on another.
"""
import time
from typing import Any, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from vexa_identity import events
from vexa_identity.accounts.emails import normalise_email
from vexa_identity.schema.models import User
from vexa_identity.signin import admin_account


#: The longest name an account keeps: the length of ``users.name``.
NAME_MAX = User.__table__.c.name.type.length


class UserCreate(BaseModel):
    email: str
    name: Optional[str] = None
    max_concurrent_bots: int = 3

    @field_validator("name")
    @classmethod
    def fit_name(cls, name: Optional[str]) -> Optional[str]:
        """A longer name is cut to what the column holds: a sign-in must not fail on the name it was given. A cut
        that ends between two words drops the space it leaves at the end."""
        return name[:NAME_MAX].rstrip() if name and len(name) > NAME_MAX else name


class PlatformBillingDataPatch(BaseModel):
    updated_by_webhook: Optional[int] = Field(default=None, ge=0)
    stripe_customer_id: Optional[str] = None
    stripe_subscription_id: Optional[str] = None
    stripe_tx_subscription_id: Optional[str] = None
    stripe_payment_method_id: Optional[str] = None
    subscription_status: Optional[str] = None
    subscription_tier: Optional[str] = None
    subscription_cancel_at_period_end: Optional[bool] = None
    subscription_cancellation_date: Optional[int] = None
    subscription_current_period_start: Optional[int] = None
    subscription_current_period_end: Optional[int] = None
    tx_subscription_status: Optional[str] = None
    tx_subscription_tier: Optional[str] = None
    tx_subscription_cancel_at_period_end: Optional[bool] = None
    tx_subscription_cancellation_date: Optional[int] = None
    tx_subscription_current_period_start: Optional[int] = None
    tx_subscription_current_period_end: Optional[int] = None
    transcription_enabled: Optional[bool] = None
    billing_contract_version: Optional[int] = Field(default=None, ge=1)
    billing_catalog_version: Optional[str] = None
    pending_commitment_tier: Optional[str] = None
    pending_commitment_effective_at: Optional[str] = None

    model_config = {"extra": "forbid"}


class UserDataPatch(PlatformBillingDataPatch):
    """Everything an admin caller may write into an account's ``data``: the billing fields, the sign-up
    answer and the dashboard's record of its test webhooks."""

    # What the person answered at sign-up: one fixed word, never free text.
    signup_want: Optional[Literal["product", "private", "answers", "notes", "agent", "trying", "other"]] = None
    # The last test webhooks the person sent from the dashboard, newest first; it lists them itself.
    webhook_deliveries: Optional[List[Dict[str, Any]]] = Field(default=None, max_length=100)


class UserAdminPatch(BaseModel):
    max_concurrent_bots: Optional[int] = Field(default=None, ge=0)
    data: Optional[UserDataPatch] = None

    model_config = {"extra": "forbid"}

    @model_validator(mode="after")
    def require_change(self):
        has_data = self.data is not None and bool(self.data.model_fields_set)
        if self.max_concurrent_bots is None and not has_data:
            raise ValueError("at least one user field must be supplied")
        return self


async def find_by_email(db: AsyncSession, email: str) -> Optional[User]:
    """The account an address names: case-folded, trimmed as `create` stores it or as typed (a row
    stored before addresses were trimmed keeps its spaces), the oldest row when several match.

    Folded, because an exact match for `Anna.Smith@acme.com` misses the account `anna.smith@acme.com`, and
    a create would then make a second, empty account that receives the person's meeting report. Ordered,
    because without it a database that already holds case variants returns whichever row the plan reaches
    first, and the answer can change between two calls. The oldest row is the one that has the history."""
    trimmed, typed = normalise_email(email), (email or "").lower()
    match = func.lower(User.email) == trimmed
    if typed != trimmed:
        match = or_(match, func.lower(User.email) == typed)
    return (await db.execute(select(User).where(match).order_by(User.id))).scalars().first()


async def create(db: AsyncSession, user_in: UserCreate) -> Tuple[User, bool]:
    """The account for this address, and whether this call made it. An existing one is returned untouched.

    The onboarding fact is told here and nowhere else, because every path that onboards somebody ends here.
    Its stamp is written in the same transaction as the account, so the record survives an announcement that
    never lands. Nothing sends a lost one again; `events.publish` logs it as a warning."""
    existing = await find_by_email(db, user_in.email)
    if existing:
        return existing, False
    # Stored folded (`normalise_email`), new rows only. The lookup above cannot serialise two concurrent
    # creates in different cases: both miss, both insert. Folded on write, the second one hits the
    # `users.email` UNIQUE index, and the handler below answers with the row the first one made.
    u = User(email=normalise_email(user_in.email), name=user_in.name,
             max_concurrent_bots=user_in.max_concurrent_bots)
    u.data = {**(u.data or {}), "onboarding_completed_at": time.time()}
    # The admin account is born here or nowhere (signin/admin_account.py): only a NEW row for an address
    # VEXA_ADMIN_ACCOUNT names is stamped, so naming an everyday account's address changes nothing about it.
    u.data = admin_account.stamp_for_new_row(u.email, u.data)
    if admin_account.is_stamped(u.data):
        u.max_concurrent_bots = admin_account.MAX_CONCURRENT_BOTS
    db.add(u)
    try:
        await db.commit()
    except IntegrityError:
        # The other half of the race committed first: their row is the answer, as if the lookup had seen it.
        await db.rollback()
        winner = await find_by_email(db, user_in.email)
        if winner is None:
            raise
        return winner, False
    await db.refresh(u)
    # Identity tells flows and does not ask it: without flows, or with flows down, people still sign in. The
    # publisher swallows transport failures; this swallows a publisher that changes shape. The org is sent
    # empty rather than left out, so a consumer cannot take "identity holds none" for "did not look".
    try:
        await events.publish(
            events.EVENT_ONBOARDING_COMPLETED,
            events.onboarding_source_id(u.id),
            events.onboarding_refs(u.id, events.NO_ORG, events.DEFAULT_SEAT))
    except Exception:  # noqa: BLE001 — a publish edge is not a dependency
        pass
    return u, True


async def find_or_create(email: str, name: Optional[str], db: AsyncSession) -> int:
    """The id of the account for this address, creating it if nobody holds it yet."""
    user, _ = await create(db, UserCreate(email=email, name=name))
    return user.id
