"""An individual account's own org, with that account as its one member (MIGRATION-0008).

Every account's home org is ``users.org_id``, the install's default org unless the account was made an
individual one: then it is that account's own org (``p-<id>``), with one ``org_members`` row. Deleting
the account removes that org; a company org is never removed by an account delete.
"""

from __future__ import annotations

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from vexa_identity.schema.models import PERSONAL_ORG_PREFIX, Org, OrgMember, User


def personal_org_id(user_id: int) -> str:
    return f"{PERSONAL_ORG_PREFIX}{int(user_id)}"


async def remove_personal(db: AsyncSession, user: User) -> None:
    """Remove the account's org of one, if it has one. The caller commits, with the account's delete."""
    oid = personal_org_id(user.id)
    await db.execute(delete(OrgMember).where(OrgMember.org_id == oid))
    await db.execute(delete(Org).where(Org.id == oid))
