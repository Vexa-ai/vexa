"""Checking an API key or a session: the account behind it, its scopes, and whether it is an admin.

A lookup hashes what was presented and finds the row by that. Nothing a person does waits on this check's
writes: the last-used stamp is written at most once a minute, skips a row another transaction holds, does not
wait for the commit to reach disk, and never fails the answer. The reads are bounded too, so a stuck database
fails in seconds and the gateway answers its 503 at once.

Refusals, all 401: `Invalid token` (no such key; the account is a workspace principal; its deletion is pending; a key made by
`POST /connect` whose person is an admin) and `Token expired`.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from vexa_identity import logs as obs
from vexa_identity.membership import principals
from vexa_identity.people import pending_deletion
from vexa_identity.people.credential_class import credential_class_of
from vexa_identity.people.key_hash import token_hash
from vexa_identity.schema.models import APIToken, User
from vexa_identity.signin import admin_account, admin_claim, connect
from vexa_identity.validation.answer import INVALID_TOKEN, identity_of

#: What a key row with no scopes answers.
UNSCOPED = ["legacy"]

LAST_USED_RESOLUTION = timedelta(seconds=60)
READ_BOUNDS = ("SET LOCAL statement_timeout = '3s'", "SET LOCAL lock_timeout = '1s'")
STAMP_BOUNDS = ("SET LOCAL lock_timeout = '100ms'", "SET LOCAL synchronous_commit = off")
STAMP = text("UPDATE api_tokens SET last_used_at = :now WHERE id = "
             "(SELECT id FROM api_tokens WHERE id = :id FOR UPDATE SKIP LOCKED)")


async def judge(token: str, db: AsyncSession) -> Dict[str, Any]:
    """The `ValidatedIdentity` fields of a key's account, with `credential_class` and `key_id`."""
    row = await find_key(db, select(APIToken, User).join(User, APIToken.user_id == User.id), token)
    if not row:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail=INVALID_TOKEN)
    api_token, user = row
    # Nothing mints a key for a workspace principal; a row that carries one is refused, not answered as a person.
    if principals.is_principal_account(user) or pending_deletion.is_pending(user.data):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail=INVALID_TOKEN)
    if api_token.expires_at is not None and api_token.expires_at < datetime.utcnow():
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Token expired")
    is_admin = admin_claim.is_admin(user.email, user.data, admin_claim.admin_emails()[0])
    if is_connect_key(api_token) and (is_admin or admin_account.is_stamped(user.data)):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail=INVALID_TOKEN)

    # The answer is read before the stamp: a stamp that fails rolls back, which expires every loaded row.
    resp = identity_of(user, scopes=list(api_token.scopes) if api_token.scopes else list(UNSCOPED), is_admin=is_admin)
    resp["credential_class"] = credential_class_of(api_token)
    # Its row id, never the key: a service that acts later on this request asks
    # /internal/users/{id}/api-keys/{key_id} whether the key is still live.
    if api_token.id is not None:
        resp["key_id"] = api_token.id

    await stamp_last_used(db, api_token)
    return resp


def is_connect_key(api_token: APIToken) -> bool:
    """A key made by `POST /connect`, which never carries an admin's reach, whenever its person became one."""
    return api_token.name == connect.KEY_NAME


def _postgres(db) -> bool:
    try:
        return db.get_bind().dialect.name == "postgresql"
    except Exception:  # noqa: BLE001 — a session with no bind (a test fake) is not Postgres
        return False


async def bound_reads(db) -> None:
    if _postgres(db):
        for stmt in READ_BOUNDS:
            await db.execute(text(stmt))


async def stamp_last_used(db, api_token) -> None:
    """Stamp the key's last use — at most once per LAST_USED_RESOLUTION, skipping a row another
    transaction has locked, not waiting for the commit to reach disk, and never failing the answer."""
    now = datetime.utcnow()
    if api_token.last_used_at is not None and now - api_token.last_used_at < LAST_USED_RESOLUTION:
        return
    try:
        if _postgres(db):
            for stmt in STAMP_BOUNDS:
                await db.execute(text(stmt))
            await db.execute(STAMP, {"now": now, "id": api_token.id})
        else:
            api_token.last_used_at = now
        await db.commit()
    except Exception as e:  # noqa: BLE001 — the stamp is advisory; the answer is not
        await db.rollback()
        obs.log_event("last_used_not_stamped", audience="system", level="warning",
                      fields={"reason": type(e).__name__})


HASH_ON_USE = text("UPDATE api_tokens SET token_hash = :hash WHERE id = "
                   "(SELECT id FROM api_tokens WHERE id = :id AND token_hash IS NULL "
                   "FOR UPDATE SKIP LOCKED)")


async def find_key(db: AsyncSession, statement, value: str):
    """The first row of `statement` (a select whose first entity is `APIToken`) for a presented key.

    By hash. A key found by no hash may be on a row the previous release wrote after the schema
    convergence hashed the others, as it does while both releases run: it is looked up by its value
    and hashed, so a row takes this path once. The second read does not ask for a missing hash: a
    concurrent request may have stored it since the first, and the key would then be refused. An
    unknown key costs these two indexed reads."""
    hashed = token_hash(value)
    row = (await db.execute(statement.where(APIToken.token_hash == hashed))).first()
    if row is None:
        row = (await db.execute(statement.where(APIToken.token == value))).first()
        if row is not None and row[0].token_hash is None:
            await _hash_on_use(db, row[0].id, hashed)
    return row


async def _hash_on_use(db: AsyncSession, key_id: int, hashed: str) -> None:
    """Store a row's missing hash, skipping a locked row and never failing the answer. In a savepoint:
    rolling back the whole transaction would expire the rows the caller is about to read."""
    if not _postgres(db):
        return
    try:
        async with db.begin_nested():
            for stmt in STAMP_BOUNDS:
                await db.execute(text(stmt))
            await db.execute(HASH_ON_USE, {"hash": hashed, "id": key_id})
        await db.commit()
    except Exception as e:  # noqa: BLE001 — the next use, or the next convergence, hashes it
        obs.log_event("key_not_hashed", audience="system", level="warning",
                      fields={"reason": type(e).__name__})
