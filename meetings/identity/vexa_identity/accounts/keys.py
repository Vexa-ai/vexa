"""Mint a key: the one place an `api_tokens` row of kind `key` is made."""
from datetime import datetime
from typing import List, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from vexa_identity.people.key_hash import token_hash
from vexa_identity.schema.models import APIToken
from vexa_identity.token_scope import generate_prefixed_token


def mint_key(db: AsyncSession, *, user_id: int, scopes: List[str], name: Optional[str],
             expires_at: Optional[datetime], created_at: Optional[datetime] = None) -> APIToken:
    """THE ONE PLACE A KEY IS MINTED — `POST /admin/users/{id}/tokens` and `POST /connect`
    (signin/connect.py) both call it. One `api_tokens` row, its value prefixed by its first scope, added
    to the caller's transaction (the caller commits). Always a KEY: nothing here reaches
    `kind`; a session is minted only by `POST /internal/sessions` (accounts/sessions.py). The value is
    answered from this object, never re-read: the row may not keep it (MIGRATION-0013)."""
    value = generate_prefixed_token(scopes[0])
    tok = APIToken(token=value, token_hash=token_hash(value), user_id=user_id, scopes=list(scopes),
                   name=name, created_at=created_at or datetime.utcnow(), expires_at=expires_at,
                   kind="key")
    db.add(tok)
    return tok
