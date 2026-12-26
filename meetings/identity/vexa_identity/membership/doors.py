"""A user's membership index: the list of workspaces kept on the account, for listing them fast."""
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import attributes

from vexa_identity.callers.internal_secret import check_internal
from vexa_identity.db import get_db
from vexa_identity.people.load import load_user

router = APIRouter()


# --- internal tier: workspace membership index — the DERIVED users.data.memberships[]
#     mirror of the authoritative policy/members.json in each shared workspace's git repo. agent-api
#     (no DB) POSTs mirror updates here over the same X-Internal-Secret internal edge as /internal/
#     validate. The git file is the source of truth: this index is a rebuildable listing cache.
@router.get("/internal/users/{user_id}/memberships", include_in_schema=False)
async def list_memberships(user_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    check_internal(request)
    user = await load_user(user_id, db)
    data = user.data if isinstance(user.data, dict) else {}
    return {"memberships": data.get("memberships", [])}


@router.post("/internal/users/{user_id}/memberships", include_in_schema=False)
async def upsert_membership(user_id: str, payload: dict, request: Request,
                            db: AsyncSession = Depends(get_db)):
    """Upsert {workspace_id, role, added_at} into the user's memberships[] (idempotent per ws)."""
    check_internal(request)
    from sqlalchemy.orm import attributes
    user = await load_user(user_id, db, for_update=True)
    ws_id = payload.get("workspace_id")
    if not ws_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="workspace_id required")
    entry = {"workspace_id": ws_id, "role": payload.get("role", "viewer"),
             "added_at": payload.get("added_at")}
    data = dict(user.data or {})
    memberships = [m for m in (data.get("memberships") or []) if m.get("workspace_id") != ws_id]
    memberships.append(entry)
    data["memberships"] = memberships
    user.data = data
    attributes.flag_modified(user, "data")
    db.add(user)
    await db.commit()
    return {"memberships": memberships}


@router.delete("/internal/users/{user_id}/memberships/{workspace_id}", include_in_schema=False)
async def remove_membership(user_id: str, workspace_id: str, request: Request,
                            db: AsyncSession = Depends(get_db)):
    check_internal(request)
    from sqlalchemy.orm import attributes
    user = await load_user(user_id, db, for_update=True)
    data = dict(user.data or {})
    memberships = [m for m in (data.get("memberships") or []) if m.get("workspace_id") != workspace_id]
    data["memberships"] = memberships
    user.data = data
    attributes.flag_modified(user, "data")
    db.add(user)
    await db.commit()
    return {"memberships": memberships}
