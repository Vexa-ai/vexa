"""A person's account is deleted: their places in workspaces and rooms go with it, and the invitations they sent or
were named in. The caller commits, with the account's own row.

A workspace itself stays, with its other members. One the person owned passes to the next owner on its roster, or
has none until a member's service names one."""
from __future__ import annotations

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from vexa_identity.membership.workspace_registry import WORKSPACE
from vexa_identity.schema.models import Invite, Membership, Principal, User, Workspace


async def leave_everywhere(db: AsyncSession, user: User) -> None:
    me = str(user.id)
    owned = (await db.execute(select(Workspace).where(Workspace.owner == me).with_for_update())).scalars().all()
    await db.execute(delete(Membership).where(Membership.principal_id == me))
    await db.execute(update(Membership).where(Membership.added_by == me).values(added_by=None))
    for workspace in owned:
        workspace.owner = (await db.execute(
            select(Membership.principal_id)
            .where(Membership.resource == f"{WORKSPACE}{workspace.id}", Membership.role == "owner")
            .order_by(Membership.position, Membership.principal_id).limit(1))).scalar_one_or_none()
    await db.execute(delete(Invite).where(Invite.created_by == me))
    await _forget_address(db, user.email)
    # A workspace's worker that this account paid for has no payer now, so its tokens are refused until the
    # workspace names another. The reference would otherwise refuse the account's deletion.
    await db.execute(update(Principal).where(Principal.bills_to == user.id).values(bills_to=None))


async def _forget_address(db: AsyncSession, email: str) -> None:
    """Take the address out of the invitations that name it. One that named nobody else is deleted: with an empty
    list it could be read as open to everybody."""
    address = email.strip().lower()
    listed = func.lower(Invite.data["allowed_emails"].astext)
    named = (await db.execute(select(Invite).where(listed.contains(address, autoescape=True)).with_for_update())).scalars().all()
    for invite in named:
        addresses = invite.data["allowed_emails"]
        if not isinstance(addresses, list):
            continue
        others = [a for a in addresses if str(a).strip().lower() != address]
        if len(others) == len(addresses):
            continue   # a longer address that contains this one
        if others:
            invite.data = {**invite.data, "allowed_emails": others}
        else:
            await db.delete(invite)
