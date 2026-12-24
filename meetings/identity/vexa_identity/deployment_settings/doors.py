"""`GET` and `PUT /internal/settings/{key}`: the platform settings table, served to other services.

The routes name no key. What a key holds and how a write is cleaned is a row of `settings.SETTINGS`.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from vexa_identity.callers.internal_secret import check_internal
from vexa_identity.db import get_db
from vexa_identity.deployment_settings.settings import apply_config_update, kind_of, read_platform_setting
from vexa_identity.schema.models import PlatformSetting


class PlatformSettingResponse(BaseModel):
    """GET and PUT /internal/settings/{key}. `env` and `env_problems` are present only on a GET of a
    key the deployment also sets from its environment (today `signin`, whose env half is
    VEXA_SIGNIN_ALLOW): `env` is that half in the setting's own field names, read-only here, and
    `env_problems` names every env entry that can never match."""
    key: str
    value: Dict[str, Any]
    env: Optional[Dict[str, str]] = None
    env_problems: Optional[List[str]] = None


router = APIRouter()


@router.get("/internal/settings/{key}", include_in_schema=False,
            response_model=PlatformSettingResponse, response_model_exclude_unset=True)
async def get_platform_setting(key: str, request: Request, db: AsyncSession = Depends(get_db)):
    check_internal(request)
    kind = kind_of(key)
    body: Dict[str, Any] = {"key": key, "value": await read_platform_setting(key, db)}
    if kind.env_half is not None:
        body["env"], body["env_problems"] = kind.env_half()
    return PlatformSettingResponse.model_validate(body)


@router.put("/internal/settings/{key}", include_in_schema=False,
            response_model=PlatformSettingResponse, response_model_exclude_unset=True)
async def put_platform_setting(key: str, payload: dict, request: Request,
                               db: AsyncSession = Depends(get_db)):
    """Partial update, same field rules + clear semantics as the user-tier writers."""
    check_internal(request)
    kind = kind_of(key)
    update = {f: payload.get(f) for f in kind.fields if f in payload}
    # A write that recognised nothing is refused: answered 200, it would look to the caller like one that was
    # stored. A known field beside unknown ones is still stored.
    if payload and not update:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=(f"none of {sorted(payload)} is a field of '{key}'. "
                    f"Known fields: {list(kind.fields)}"))
    cleaned = kind.clean(update)
    row = await db.get(PlatformSetting, key)
    merged = apply_config_update(dict(row.value) if row is not None else {}, cleaned)
    if row is None:
        row = PlatformSetting(key=key, value=merged)
    else:
        row.value = merged
    db.add(row)
    await db.commit()
    return PlatformSettingResponse.model_validate({"key": key, "value": merged})
