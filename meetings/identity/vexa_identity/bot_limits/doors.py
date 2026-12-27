"""The operator's raise of one account's bot cap, and what other services ask before a bot or an agent turn
starts.
"""
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import attributes

from vexa_identity.bot_limits import limits as bot_admission_mod, raise_ as bot_limits
from vexa_identity.bot_limits.capture_signal import resolve_capture_signal
from vexa_identity.callers.admin_key import verify_admin_token
from vexa_identity.callers.internal_secret import check_internal
from vexa_identity.db import get_db
from vexa_identity.deployment_settings import settings as platform_settings_mod
from vexa_identity.deployment_settings.effective import effective_models, resolve_effective
from vexa_identity.deployment_settings.settings import TRANSCRIPTION_FIELDS, read_platform_setting
from vexa_identity.people.account_view import UserResponse
from vexa_identity.people.load import load_user
from vexa_identity.person import participant_audio as participant_audio_mod, transcription_prefs as transcription_language_mod
from vexa_identity.person.default_bot_name import default_bot_name
from vexa_identity.schema.models import User
from vexa_identity.signin import admin_account

logger = logging.getLogger("admin_api")
router = APIRouter()


@router.put("/admin/users/{user_id}/bot-limits/raise", response_model=UserResponse,
         dependencies=[Depends(verify_admin_token)])
async def raise_bot_cap(user_id: int, asked: bot_limits.RaiseRequest, db: AsyncSession = Depends(get_db)):
    """RAISE this account's concurrent-bot cap until a given time (bot_limits/raise_.py). Admin credential
    only. Refused for a blocked account (own cap 0) or the admin account (409), and for a max at or below
    the account's own cap (422). Replaces any raise the account holds. It ends by itself at ``until``."""
    from sqlalchemy.orm import attributes

    user = (await db.execute(select(User).where(User.id == user_id).with_for_update())).scalar_one_or_none()
    if not user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="User not found")
    own = int(user.max_concurrent_bots or 0)
    data = user.data if isinstance(user.data, dict) else {}
    if own <= 0 or admin_account.is_admin_account(user.email, data):
        raise HTTPException(status.HTTP_409_CONFLICT,
                            detail="a blocked account (cap 0) or the admin account is never raised")
    if asked.max_concurrent_bots <= own:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail=f"a raise must be above the account's own cap ({own})")
    user.data = bot_limits.with_raise(data, asked)
    attributes.flag_modified(user, "data")
    await db.commit()
    await db.refresh(user)
    logger.info("bot cap raised: user=%s from=%s to=%s until=%s set_by=%r reason=%r",
                user_id, own, asked.max_concurrent_bots, asked.until, asked.set_by, asked.reason)
    return UserResponse.model_validate(user)


@router.delete("/admin/users/{user_id}/bot-limits/raise", response_model=UserResponse,
            dependencies=[Depends(verify_admin_token)])
async def clear_bot_cap_raise(user_id: int, asked: Optional[bot_limits.ClearRequest] = None,
                              db: AsyncSession = Depends(get_db)):
    """END this account's raise now; its own cap holds again. Admin credential only. The body may say who
    and why (`set_by`, `reason`); both are logged and kept with the ended raise on the account."""
    from sqlalchemy.orm import attributes

    user = (await db.execute(select(User).where(User.id == user_id).with_for_update())).scalar_one_or_none()
    if not user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="User not found")
    asked = asked or bot_limits.ClearRequest()
    user.data = bot_limits.without_raise(user.data, asked)
    attributes.flag_modified(user, "data")
    await db.commit()
    await db.refresh(user)
    logger.info("bot cap raise cleared: user=%s set_by=%r reason=%r", user_id, asked.set_by, asked.reason)
    return UserResponse.model_validate(user)


# --- internal tier: per-user spawn context — the auto-join sweep's stand-in for the headers
#     the gateway injects on POST /bots (X-User-Limits + webhook config from /internal/validate).
#     Same shape /internal/validate returns for those fields, keyed by user id. ---
@router.get("/internal/users/{user_id}/bot-context", include_in_schema=False)
async def get_bot_context(user_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    check_internal(request)
    user = await load_user(user_id, db)
    data = user.data if isinstance(user.data, dict) else {}
    resp: dict = {
        # The admin account launches no bot, whatever its row says (signin/admin_account.py).
        # A pay-as-you-go account with the bot limit switch off: None, no cap (limits.bot_cap).
        "max_concurrent": bot_admission_mod.bot_cap(
            user.max_concurrent_bots, is_account=admin_account.is_admin_account(user.email, data),
            data=data),
        "bot_name": data.get("calendar_bot_name") or default_bot_name(),
        # The owner's auto-join block list, enforced by meeting-api's sweep. Always stated, so
        # the sweep never has to tell "no list" from "an older identity".
        "auto_join_block": list(data.get("auto_join_block") or []),
    }
    # Fixture collection: whether this spawn tapes its raw captured-signal stream.
    # ALWAYS present in the response — a missing key downstream is indistinguishable from an
    # unreachable identity, and the bot spawn must default ON in BOTH cases, so it is stated here
    # rather than inferred there.
    # guest_prelobby_failure: person > organisation (platform `meet_join`) > default.
    person = data.get("person_settings") if isinstance(data.get("person_settings"), dict) else {}
    resp["guest_prelobby_failure"] = platform_settings_mod.guest_prelobby_failure(
        person.get("guest_prelobby_failure"), await read_platform_setting("meet_join", db))
    resp["capture_signal"] = resolve_capture_signal(
        data, await read_platform_setting("diagnostics", db)
    )
    # The account's bot limits (bot-limits.v1): always stated, so meetings can tell an identity
    # that has none from one too old to send them. Admission comes from the environment only.
    resp[bot_admission_mod.KEY] = bot_admission_mod.resolve(user)
    if data.get("webhook_url"):
        resp["webhook_url"] = data["webhook_url"]
        if data.get("webhook_secret"):
            resp["webhook_secret"] = data["webhook_secret"]
        if data.get("webhook_events"):
            resp["webhook_events"] = data["webhook_events"]
    # Where each participant's live sound goes, only when the person saved an address. Stating it switches
    # nothing on: a bot sends sound only when its request asks for it.
    sound = participant_audio_mod.for_bot_context(data)
    if sound:
        resp[participant_audio_mod.KEY] = sound
    # The effective transcription backend (user pref > platform setting) — the bot spawn overrides
    # its env-derived TRANSCRIPTION_SERVICE_URL/TOKEN with this when present. The token crosses
    # ONLY this internal hop.
    user_transcription = data.get("transcription_prefs") or {}
    platform_transcription = await read_platform_setting("transcription", db)
    if user_transcription.get("url"):
        # Selecting a customer endpoint changes the credential owner too. Never fill a
        # missing customer token/model from the platform record: that would disclose a Vexa
        # provider credential to an arbitrary customer-controlled host.
        transcription = {
            key: user_transcription[key]
            for key in TRANSCRIPTION_FIELDS
            if user_transcription.get(key) not in (None, "")
        }
    else:
        # A person's model names what THEIR endpoint serves. With no endpoint of their own it is
        # not sent to the deployment's, which would answer it as an unknown model.
        transcription = resolve_effective(
            {k: v for k, v in user_transcription.items() if k != "model"},
            platform_transcription,
            TRANSCRIPTION_FIELDS,
        )
    # The person's default transcription language (transcription-language.v1 user tier), only
    # when they set one; meetings decides its precedence against the request and the deployment.
    language = transcription_language_mod.for_bot_context(user_transcription)
    if language:
        resp["transcription_language"] = language
    if transcription:
        # Ownership follows the URL that will actually serve this spawn. This non-secret
        # discriminator crosses only the internal bot-context edge; the URL/token remain
        # internal and never enter the public completion provenance.
        transcription["provider"] = (
            "customer" if user_transcription.get("url") else "vexa"
        )
        resp["transcription"] = transcription
    return resp


# --- internal tier: the dispatch-time model config — agent-api resolves the subject's
#     effective model setup (user pref > platform setting) in ONE call. Secrets (api_key)
#     cross ONLY this internal hop, straight into the worker's brokered env.
@router.get("/internal/users/{user_id}/model-config", include_in_schema=False)
async def get_model_config(user_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    check_internal(request)
    user = await load_user(user_id, db)
    data = user.data if isinstance(user.data, dict) else {}
    return {"models": effective_models(
        data.get("model_prefs") or {},
        await read_platform_setting("models", db),
    )}
