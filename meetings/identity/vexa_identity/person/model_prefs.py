"""A person's model choices, and the one writer of a person's preferences in `users.data`.
"""
from typing import Optional

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import attributes

from vexa_identity.deployment_settings.settings import apply_config_update, validate_config_fields
from vexa_identity.person import transcription_prefs as transcription_language_mod
from vexa_identity.schema.models import User


class ModelPrefsUpdate(BaseModel):
    """Partial update — only fields the caller SENDS change; an empty string clears a field."""
    mode: Optional[str] = None
    model: Optional[str] = None
    base_url: Optional[str] = None
    api_key: Optional[str] = None
    # extra_body was already in `MODELS_FIELDS` — so the platform setting carried it and the
    # effective-config resolution returned it — but it was NOT in this model, so no per-USER
    # write could ever set it. A field that resolves and cannot be written is a field only the
    # deployment has, silently. It is load-bearing for exactly the case per-user config exists
    # for: a self-hosted vLLM/Qwen endpoint returns no valid JSON at all without
    # {"chat_template_kwargs": {"enable_thinking": false}}.
    extra_body: Optional[str] = None
    effort: Optional[str] = None  # claude-code reasoning-effort pin (low|medium|high|xhigh); empty = unset
    runner: Optional[str] = None  # the harness that runs workspace turns; empty = the deployment's
    # the model-catalog id new and unpicked chats run on; empty = the organisation's
    # default, else the catalog's
    default_model: Optional[str] = None


async def put_user_prefs(update_fields: dict, data_key: str, user: User,
                         db: AsyncSession, *, language_fields: Optional[dict] = None) -> dict:
    from sqlalchemy.orm import attributes
    cleaned = validate_config_fields(update_fields)
    data = dict(user.data or {})
    data[data_key] = apply_config_update(data.get(data_key) or {}, cleaned)
    if language_fields:
        data[data_key] = transcription_language_mod.apply(data[data_key], language_fields)
    if not data[data_key]:
        data.pop(data_key, None)  # fully cleared → back to platform/env defaults
    user.data = data
    attributes.flag_modified(user, "data")
    db.add(user)
    await db.commit()
    return data.get(data_key) or {}
