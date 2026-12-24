"""The person's routes over their own webhook."""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import attributes

from vexa_identity.bot_limits import raise_ as bot_limits
from vexa_identity.callers.person_key import get_current_user, get_current_user_for_update
from vexa_identity.db import get_db
from vexa_identity.people.account_view import UserResponse
from vexa_identity.person.webhook import WebhookUpdate, webhook_view
from vexa_identity.schema.models import User
from vexa_shared.outbound_url import SSRFError, validate_url

router = APIRouter()


@router.put("/user/webhook")
async def set_user_webhook(webhook_update: WebhookUpdate,
                           user: User = Depends(get_current_user_for_update),
                           db: AsyncSession = Depends(get_db)):
    from sqlalchemy.orm import attributes
    from vexa_shared.outbound_url import SSRFError, validate_url
    url = webhook_update.webhook_url.strip()
    if url:
        # Refused here as well as at delivery: a destination this deployment will never POST to
        # is a configuration error the person should see when they save it.
        try:
            validate_url(url, what="webhook_url", resolve=False)
        except SSRFError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    data = dict(user.data or {})
    data["webhook_url"] = webhook_update.webhook_url
    if webhook_update.webhook_secret:
        data["webhook_secret"] = webhook_update.webhook_secret
    if webhook_update.webhook_events is not None:
        data["webhook_events"] = webhook_update.webhook_events
    user.data = data
    attributes.flag_modified(user, "data")
    db.add(user)
    await db.commit()
    await db.refresh(user)
    # 0.12 answered this with the user record (`UserResponse`), and callers parse it; 0.13 adds
    # the webhook view at the top level. The record's `data` goes through the same serializer as
    # every /admin/users read, so no stored credential (webhook secret, model key, transcription
    # token, calendar feed URL) is in it.
    record = UserResponse.model_validate(user).model_dump(mode="json")
    # An operator's bot cap raise (who set it, why) is the operator's record, not the person's: it is
    # read on /admin/users only (bot_limits/raise_.py).
    if isinstance(record.get("data"), dict):
        record["data"].pop(bot_limits.KEY, None)
    return {**record, **webhook_view(user.data if isinstance(user.data, dict) else {})}


@router.get("/user/webhook")
async def get_user_webhook(user: User = Depends(get_current_user)):
    """Read back the caller's webhook config. The secret NEVER leaves in the clear —
    it is masked to its last 4 chars (`********abcd`), enough to recognize which secret
    is set without disclosing it."""
    return webhook_view(user.data if isinstance(user.data, dict) else {})
