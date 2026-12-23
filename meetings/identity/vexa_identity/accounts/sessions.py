"""sessions.py — the `session` credential class (MIGRATION-0010).

A signed-in browser and a self-serve API key used to be the same row: the terminal's sign-in minted
an ordinary `bot,tx,browser` key through `/admin/users/{id}/tokens`, exactly what `/api/tokens`
hands anyone who asks, so "browser" proved nothing about who was at the keyboard. A decision that
must be a person's own act (a policy change, a routine's activation) had nothing to stand on.

`POST /internal/sessions` is the one door that mints `api_tokens.kind = 'session'`, and only the
terminal holds both of its secrets:

  * the internal tier (`X-Internal-Secret`, `check_internal_no_dev_bypass` — it mints a credential
    for an account named by the caller, so there is no dev-mode escape), and
  * `X-Terminal-Session-Secret`, compared in constant time with `VEXA_TERMINAL_SESSION_SECRET`.
    Unset → 503 (the door is closed on this deployment); wrong or missing → 403.

The internal secret alone is shared by every service inside the deployment; the second secret is
what keeps a compromised meeting-api or flows from minting a person's session. `/admin/users/{id}/
tokens` has no parameter that reaches `kind`, so it never produces one.

`/internal/validate` then answers `credential_class` for every bearer: `session` for this row,
`key` for every other API key, `delegation` for a worker's `vxd_` token.

Every session ends after `SESSION_LIFETIME_SECONDS`, the lifetime of the cookie that carries it.
No door trades an existing credential up to a session: a browser whose cookie still holds a
pre-session `terminal-login` KEY signs in again, and that sign-in mints its session. The schema
convergence gives every session and every sign-in key that has no end the one its cookie had
(`schema/sync.py`, MIGRATION-0011).
"""
from __future__ import annotations

import hmac
import os
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from vexa_identity.schema.models import APIToken, User
from vexa_identity.schema.sync import LOGIN_LIFETIME_SECONDS
from vexa_identity.people.key_hash import token_hash
from vexa_identity.token_scope import generate_prefixed_token
from vexa_identity.db import get_db
from vexa_identity.callers.internal_secret import check_internal_no_dev_bypass

KIND_KEY = "key"
KIND_SESSION = "session"
#: What a session may do at the edge — the same reach the terminal's login key always had.
SESSION_SCOPES = ("bot", "tx", "browser")
#: The prefix a session token carries (`vxa_browser_…`): the existing `vxa_<scope>_` shape, so
#: nothing that pattern-matches token prefixes has to learn a new one.
SESSION_PREFIX_SCOPE = "browser"
SESSION_SECRET_ENV = "VEXA_TERMINAL_SESSION_SECRET"
SESSION_SECRET_HEADER = "X-Terminal-Session-Secret"
DEFAULT_NAME = "terminal-login"
#: How long a session lives: the same 30 days as the browser cookie that carries it. A session that
#: outlives its cookie serves nobody at a keyboard, and one with no end at all is a standing key.
SESSION_LIFETIME_SECONDS = LOGIN_LIFETIME_SECONDS


class SessionMintRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_id: int = Field(..., ge=1)
    name: Optional[str] = Field(default=None, max_length=255)
    expires_in: Optional[int] = Field(default=None, gt=0)


def login_name_reserved() -> bool:
    """With sessions on, the sign-in never mints a key, so no key may carry its name."""
    return bool(os.environ.get(SESSION_SECRET_ENV, ""))


def check_session_secret(request: Request) -> None:
    secret = os.environ.get(SESSION_SECRET_ENV, "")
    if not secret:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail=f"{SESSION_SECRET_ENV} not configured — sessions are not minted here")
    provided = request.headers.get(SESSION_SECRET_HEADER, "")
    if not hmac.compare_digest(provided.encode(), secret.encode()):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Invalid terminal session secret")


def credential_class_of(api_token: APIToken) -> str:
    """`session` for a row the session door minted; `key` for every other API key (legacy too)."""
    return KIND_SESSION if getattr(api_token, "kind", None) == KIND_SESSION else KIND_KEY


#: The names a client gives the credential its sign-in puts in a cookie. No person makes one of these.
SIGN_IN_NAMES = frozenset({DEFAULT_NAME, "webapp-login", "dashboard-login"})
#: The credential an administrator's browser holds while it works as the company account.
COMPANY_NAME_PREFIX = "company:"


def is_sign_in(api_token: APIToken) -> bool:
    """True for the credential of a signed-in browser: a session, or the ordinary key a client without
    the session door puts in its cookie. Everything else is a key someone asked for."""
    name = (api_token.name or "").strip().lower()
    return (credential_class_of(api_token) == KIND_SESSION
            or name in SIGN_IN_NAMES or name.startswith(COMPANY_NAME_PREFIX))


def build_router() -> APIRouter:
    router = APIRouter()

    @router.post("/internal/sessions", include_in_schema=False, status_code=status.HTTP_201_CREATED)
    async def mint_session(body: SessionMintRequest, request: Request,
                           db: AsyncSession = Depends(get_db)):
        check_internal_no_dev_bypass(request)
        check_session_secret(request)
        user = await db.get(User, body.user_id)
        if user is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="User not found")
        from vexa_identity.membership import principals as principals_mod  # noqa: PLC0415
        if principals_mod.is_principal_account(user):
            # A workspace principal never signs in: nobody is at its keyboard.
            raise HTTPException(status.HTTP_403_FORBIDDEN,
                                detail="a workspace principal holds no session")
        lifetime = min(body.expires_in, SESSION_LIFETIME_SECONDS) if body.expires_in else SESSION_LIFETIME_SECONDS
        expires_at = datetime.utcnow() + timedelta(seconds=lifetime)
        value = generate_prefixed_token(SESSION_PREFIX_SCOPE)
        tok = APIToken(token=value, token_hash=token_hash(value), user_id=user.id,
                       scopes=list(SESSION_SCOPES), name=body.name or DEFAULT_NAME,
                       created_at=datetime.utcnow(), expires_at=expires_at, kind=KIND_SESSION)
        db.add(tok)
        await db.commit()
        return {"token": value, "id": tok.id, "user_id": user.id, "scopes": list(SESSION_SCOPES),
                "credential_class": KIND_SESSION}

    return router
