"""The routes over a person's model choices: their own, and the operator's for another user."""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from vexa_identity.callers.admin_key import verify_admin_token
from vexa_identity.callers.person_key import get_current_user, get_current_user_for_update
from vexa_identity.db import get_db
from vexa_identity.people.masking import mask_secret
from vexa_identity.person.model_prefs import ModelPrefsUpdate, put_user_prefs
from vexa_identity.schema.models import User

router = APIRouter()


@router.put("/admin/users/{user_id}/models", dependencies=[Depends(verify_admin_token)])
async def set_user_models_as_admin(user_id: int, update: ModelPrefsUpdate,
                                   db: AsyncSession = Depends(get_db)):
    """Set ANOTHER user's model config — the admin-tier twin of ``PUT /user/models``.

    The self-serve route takes the caller's own identity, which is exactly right for a person
    editing their own Settings and exactly wrong for the one caller that has to bind a config
    to somebody else: the rehearsal harness pins a scratch subject under the
    test domain to a runner and an endpoint, and it must be able to do that WITHOUT holding
    that subject's credential and WITHOUT touching the deployment-wide platform setting, which
    would change the model for every person on the instance.

    Same validation, same partial semantics, same masking as the self-serve route — one
    rulebook, two tiers. An empty string clears a field.
    """
    user = (await db.execute(
        select(User).where(User.id == user_id).with_for_update()
    )).scalar_one_or_none()
    if not user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="User not found")
    await put_user_prefs(update.model_dump(exclude_unset=True), "model_prefs", user, db)
    prefs = (user.data or {}).get("model_prefs") or {}
    return {"mode": prefs.get("mode"), "model": prefs.get("model"),
            "base_url": prefs.get("base_url"),
            "effort": prefs.get("effort"), "runner": prefs.get("runner"),
            "extra_body": prefs.get("extra_body"), "default_model": prefs.get("default_model"),
            "api_key_set": bool(prefs.get("api_key")),
            "api_key": mask_secret(prefs.get("api_key"))}


@router.put("/user/models")
async def set_user_models(update: ModelPrefsUpdate,
                          user: User = Depends(get_current_user_for_update),
                          db: AsyncSession = Depends(get_db)):
    """Set the caller's model config (partial; empty string clears a field). ``api_key``
    is a SECRET — stored, never echoed in the clear."""
    await put_user_prefs(update.model_dump(exclude_unset=True), "model_prefs", user, db)
    return await get_user_models(user)


@router.get("/user/models")
async def get_user_models(user: User = Depends(get_current_user)):
    data = user.data if isinstance(user.data, dict) else {}
    prefs = data.get("model_prefs") or {}
    return {
        "mode": prefs.get("mode"),
        "model": prefs.get("model"),
        "base_url": prefs.get("base_url"),
        "effort": prefs.get("effort"),
        "runner": prefs.get("runner"),
        "default_model": prefs.get("default_model"),
        "api_key_set": bool(prefs.get("api_key")),
        "api_key": mask_secret(prefs.get("api_key")),
    }
