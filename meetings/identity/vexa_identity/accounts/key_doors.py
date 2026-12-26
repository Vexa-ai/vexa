"""The operator's routes over keys: mint one for a user, list a user's, revoke one."""
from datetime import datetime, timedelta
from typing import List, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from vexa_identity.accounts import sessions as sessions_mod
from vexa_identity.accounts.keys import mint_key
from vexa_identity.accounts.sessions import is_sign_in
from vexa_identity.callers.admin_key import verify_admin_token
from vexa_identity.db import get_db
from vexa_identity.schema.models import APIToken, User
from vexa_identity.token_scope import VALID_SCOPES

router = APIRouter()


class TokenResponse(BaseModel):
    id: int
    token: str
    user_id: int
    scopes: List[str]

    model_config = {"from_attributes": True}


class TokenCreate(BaseModel):
    """Mint request body — scopes/name/expires_in may also arrive as query params (compat).

    ``extra='forbid'`` so a caller who sends an unsupported field gets a loud 422 instead of
    a silent drop that mints the wrong token (#922).
    """
    scopes: Optional[List[str]] = None
    name: Optional[str] = None
    expires_in: Optional[int] = Field(default=None, gt=0)

    model_config = {"extra": "forbid"}


class TokenInfo(BaseModel):
    """A token as listed — metadata only, NEVER the secret value (mint is the only place it crosses)."""
    id: int
    user_id: int
    scopes: List[str]
    name: Optional[str] = None
    created_at: Optional[datetime] = None
    last_used_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    # The credential of a signed-in browser, not a key the person made (sessions.is_sign_in).
    sign_in: bool = False

    model_config = {"from_attributes": True}


@router.post("/admin/users/{user_id}/tokens", response_model=TokenResponse,
          status_code=status.HTTP_201_CREATED, dependencies=[Depends(verify_admin_token)])
async def create_token_for_user(
    user_id: int,
    body: TokenCreate = Body(default_factory=TokenCreate),
    scope: str = Query("bot"),
    scopes: Optional[str] = Query(None),
    name: Optional[str] = Query(None),
    expires_in: Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    user = await db.get(User, user_id)
    if not user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="User not found")
    # Body scopes win when present — a JSON mint must not silently fall through to ["bot"] (#922).
    if body.scopes is not None:
        scope_list = [s.strip() for s in body.scopes if s and s.strip()]
    elif scopes is not None:
        scope_list = [s.strip() for s in scopes.split(",") if s.strip()]
    else:
        scope_list = [scope]
    if not scope_list:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail="scopes must not be empty")
    invalid = [s for s in scope_list if s not in VALID_SCOPES]
    if invalid:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail=f"Invalid scope(s): {invalid}. Valid: {sorted(VALID_SCOPES)}")
    token_name = body.name if body.name is not None else name
    from vexa_identity.accounts import sessions as sessions_mod  # noqa: PLC0415
    if (token_name or "").strip().lower() == sessions_mod.DEFAULT_NAME and sessions_mod.login_name_reserved():
        # the sign-in's own name: with sessions on, the sign-in mints a session, never a key
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail=f"the key name {sessions_mod.DEFAULT_NAME!r} is reserved for sign-in")
    token_expires_in = body.expires_in if body.expires_in is not None else expires_in
    expires_at = None
    if token_expires_in is not None and token_expires_in > 0:
        try:
            expires_at = datetime.utcnow() + timedelta(seconds=token_expires_in)
        except OverflowError:
            # Past the last date a timestamp can hold; nothing is minted.
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail="expires_in is past the last date an expiry can hold; "
                                       "leave it out for a key with no end") from None
    tok = mint_key(db, user_id=user_id, scopes=scope_list, name=token_name, expires_at=expires_at)
    await db.commit()
    return TokenResponse.model_validate(tok)


# --- GET /admin/users/{user_id}/tokens → the user's tokens, metadata only (no secret values).
# Added for the terminal's token self-serve surface: it lists on the user's behalf (admin tier,
# scoped server-side to the logged-in user) and verifies ownership before forwarding a revoke.
@router.get("/admin/users/{user_id}/tokens", response_model=List[TokenInfo],
         dependencies=[Depends(verify_admin_token)])
async def list_tokens_for_user(user_id: int, db: AsyncSession = Depends(get_db)):
    user = await db.get(User, user_id)
    if not user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="User not found")
    # An expired token can no longer authenticate (`/internal/validate` refuses it), so it is not listed:
    # short-lived keys an automation mints would otherwise bury the person's own keys.
    now = datetime.utcnow()
    rows = (await db.execute(
        select(APIToken).where(APIToken.user_id == user_id)
        .where((APIToken.expires_at.is_(None)) | (APIToken.expires_at > now))
        .order_by(APIToken.id)
    )).scalars().all()
    from vexa_identity.accounts.sessions import is_sign_in  # noqa: PLC0415
    return [TokenInfo.model_validate(t).model_copy(update={"sign_in": is_sign_in(t)}) for t in rows]


@router.delete("/admin/tokens/{token_id}", status_code=status.HTTP_204_NO_CONTENT,
            dependencies=[Depends(verify_admin_token)])
async def delete_token(token_id: int, db: AsyncSession = Depends(get_db)):
    tok = await db.get(APIToken, token_id)
    if not tok:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Token not found")
    await db.delete(tok)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
