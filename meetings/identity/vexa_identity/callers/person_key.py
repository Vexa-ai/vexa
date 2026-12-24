"""A person calling for themselves: their own key or session in `X-API-Key`, or a worker's
delegation token acting for them.

`get_current_user` accepts only a stored key. `get_current_person` also accepts a worker, and is used
only by the routes a worker in a chat reaches: settings, workspace regime, photo, profile.
"""
from fastapi import Depends, HTTPException, Request, Security, status
from fastapi.security import APIKeyHeader
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from vexa_identity.db import get_db
from vexa_identity.people import pending_deletion
from vexa_identity.schema.models import APIToken, User
from vexa_identity.token_scope import VALID_SCOPES
from vexa_identity.validation import api_keys, delegation_tokens

USER_KEY_HEADER = APIKeyHeader(name="X-API-Key", auto_error=False)
#: What a worker with nobody in the loop is told when it tries to change one of its person's settings.
UNWATCHED_SETTING_REFUSAL = ("a setting changes only while the person is in the chat — ask them, "
                             "and change it on their next turn")
#: The one body every service answers a turn other people read with (gateway-identity.v1).
SHARED_REFUSAL = {
    "status": "refused",
    "reason": "shared_conversation",
    "instruction": "Other people read this conversation, so its answer may use only what every one "
                   "of them can read. Say you cannot use it here, and offer to answer in the "
                   "person's private chat; do not retry it another way.",
}


async def get_current_user(api_key: str = Security(USER_KEY_HEADER),
                           db: AsyncSession = Depends(get_db)) -> User:
    if not api_key:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Missing API Key")
    found = await api_keys.find_key(db, select(APIToken), api_key)
    if not found:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Invalid API Key")
    row = found[0]
    token_scopes = set(row.scopes) if row.scopes else set()
    if not token_scopes & VALID_SCOPES:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Token scope not authorized for this endpoint")
    user = (await db.execute(select(User).where(User.id == row.user_id))).scalars().first()
    if not user or pending_deletion.is_pending(user.data):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Invalid API Key")
    return user


async def get_current_user_for_update(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> User:
    return (
        await db.execute(
            select(User)
            .where(User.id == user.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


async def get_current_person(request: Request,
                             api_key: str = Security(USER_KEY_HEADER),
                             db: AsyncSession = Depends(get_db)) -> User:
    """The person behind the settings door: their own API key, OR a worker's delegation token acting
    for them (Vexa-ai/vexa#1783).

    The chat's agent reaches `settings` and `workspace_regime` through the one MCP, which carries the
    worker's `vxd_…` token back through the gateway. A token-table lookup alone answered every such
    call `403 Invalid API Key`. The token is verified exactly as `/internal/validate` verifies it
    (signature, expiry, live record, account still exists). Reads are open to any worker for its
    person; a CHANGE needs the person in the loop (regime `human`).

    Only the settings and workspace-regime routes use this; the rest of `/user/*` keeps
    `get_current_user`."""
    if api_key and delegation_tokens.is_delegation_token(api_key):
        ident = await delegation_tokens.judge(api_key, db)
        dlg = ident.get("delegation") or {}
        if dlg.get("shared") is True or dlg.get("principal_kind") == "workspace":
            # A turn other people read (a room's or a shared chat's, or a WORKSPACE
            # principal) reaches none of a person's settings, regime or profile — the gateway
            # refuses it first (routes.v1 `shared: refuse`); this is the same answer here.
            raise HTTPException(status.HTTP_403_FORBIDDEN, detail=SHARED_REFUSAL)
        regime = (ident.get("delegation") or {}).get("regime")
        if request.method not in ("GET", "HEAD") and regime != "human":
            raise HTTPException(status.HTTP_403_FORBIDDEN, detail=UNWATCHED_SETTING_REFUSAL)
        user = (await db.execute(select(User).where(User.id == int(ident["user_id"])))).scalars().first()
        if not user:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Invalid delegation: no such user")
        return user
    return await get_current_user(api_key, db)


async def get_current_person_for_update(
    user: User = Depends(get_current_person),
    db: AsyncSession = Depends(get_db),
) -> User:
    return await get_current_user_for_update(user, db)
