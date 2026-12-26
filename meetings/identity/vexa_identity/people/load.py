"""Find the account an id names. One whose deletion is pending is not found: nothing acts for it any more."""
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from vexa_identity.people import pending_deletion
from vexa_identity.schema.models import User


async def load_user(
    user_id: str,
    db: AsyncSession,
    *,
    for_update: bool = False,
) -> User:
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Unknown user")
    statement = select(User).where(User.id == uid)
    if for_update:
        statement = statement.with_for_update()
    user = (await db.execute(statement)).scalar_one_or_none()
    if user is None or pending_deletion.is_pending(user.data):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Unknown user")
    return user
