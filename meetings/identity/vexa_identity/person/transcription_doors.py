"""The person's routes over their transcription preference."""
import logging
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from vexa_identity.callers.person_key import get_current_user, get_current_user_for_update
from vexa_identity.db import get_db
from vexa_identity.deployment_settings.settings import apply_config_update, validate_config_fields
from vexa_identity.people.masking import mask_secret
from vexa_identity.person import (transcription_probe as probe_mod, transcription_prefs as
                                  transcription_language_mod)
from vexa_identity.person.model_prefs import put_user_prefs
from vexa_identity.schema.models import User
from vexa_shared.outbound_url import SSRFError, validate_url

logger = logging.getLogger("admin_api")
router = APIRouter()

#: Checks of a saved endpoint under way in this process, by the person they are for. A person has one for each
#: part of an endpoint, since a client may save its url, token and model by requests of their own.
CHECKS_FOR_A_PERSON = 3
CHECKS_AT_ONCE = 48
_being_checked: list[int] = []
#: How often an endpoint is checked for one write, when it changes while it is checked: enough for as many
#: writes at once as a person has checks.
_CHECKS_FOR_A_WRITE = 3


class TranscriptionPrefsUpdate(BaseModel):
    url: Optional[str] = None
    token: Optional[str] = None
    # the model id the endpoint serves, sent with every request; empty = the client's default
    model: Optional[str] = None
    # The person's default transcription language (transcription-language.v1 UserPreferenceUpdate):
    # a code, or "" to clear; a list of codes, or [] to clear. Typed loosely on purpose — the
    # contract's rulebook (`transcription_language.apply`) refuses with a message naming the fix.
    language: Optional[Any] = None
    allowed_languages: Optional[Any] = None


@router.put("/user/transcription")
async def set_user_transcription(update: TranscriptionPrefsUpdate,
                                 user: User = Depends(get_current_user),
                                 db: AsyncSession = Depends(get_db)):
    """Set the caller's transcription backend override. ``token`` is a SECRET — masked on read.

    A person's own endpoint is a destination this deployment's bots send meeting audio to, so it
    is held to the outbound URL guard: an internal or private address is refused here (422) and
    by the bot at every request. The deployment's own STT (env or platform setting) is not."""
    from vexa_shared.outbound_url import SSRFError, validate_url

    class _TranscriptionRejected(Exception):
        """The endpoint is refused: nothing is stored, the caller gets the typed 422 below."""
        def __init__(self, kind: str, http_status, reason: str):
            super().__init__(reason)
            self.kind, self.http_status, self.reason = kind, http_status, reason

    def _rejected(exc: _TranscriptionRejected) -> JSONResponse:
        logger.info("transcription endpoint rejected user=%s kind=%s status=%s",
                    user.id, exc.kind, exc.http_status)
        # `detail` is a STRING (every client renders it as one; the terminal shows it as-is);
        # the typed fields sit beside it. Neither the URL nor the token is in any of them.
        return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content={
            "detail": exc.reason, "error": "transcription_endpoint_rejected",
            "kind": exc.kind, "status": exc.http_status})

    url = (update.url or "").strip()
    if url:
        try:
            validate_url(url, what="url", resolve=False)
        except SSRFError as exc:
            if "internal or private" in str(exc):
                return _rejected(_TranscriptionRejected("internal_address", None, str(exc)))
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    fields = update.model_dump(exclude_unset=True)
    language_fields = {k: fields.pop(k) for k in ("language", "allowed_languages") if k in fields}
    if language_fields:
        # Checked against the WHOLE stored default before anything is written, so a change to
        # one half that breaks the rule with the other half is refused, not half-applied.
        stored = (user.data if isinstance(user.data, dict) else {}).get("transcription_prefs") or {}
        try:
            transcription_language_mod.apply(stored, language_fields)
        except transcription_language_mod.Refused as refused:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(refused))
    endpoint_changes = bool({"url", "token", "model"} & fields.keys())
    cleaned = validate_config_fields(dict(fields)) if endpoint_changes else {}

    def _merged_endpoint(row: User) -> tuple:
        """The (url, token, model) the person would END UP with: this write merged over what is saved."""
        prefs = (row.data if isinstance(row.data, dict) else {}).get("transcription_prefs") or {}
        merged = apply_config_update(prefs, cleaned)
        return (merged.get("url") or "", merged.get("token") or "", merged.get("model") or "")

    async def _judge(endpoint: tuple):
        """Probe the merged endpoint. Returns the `probe` note to answer with, or raises the typed
        422 (nothing stored). A config fault (bad/missing token, unfunded, wrong path) and an
        internal address refuse; `unreachable` is liveness, not config, so it saves (same rule
        as the env gate) and is reported in the response. The check waits for a server that is not
        ours, so this request holds no database connection and no lock meanwhile."""
        from vexa_identity.person import transcription_probe as probe_mod  # noqa: PLC0415
        url, token, model = endpoint
        if not url:
            return None
        if _being_checked.count(user.id) >= CHECKS_FOR_A_PERSON:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, headers={"Retry-After": "15"},
                                detail="your transcription endpoint is being checked already; try again shortly")
        if len(_being_checked) >= CHECKS_AT_ONCE:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, headers={"Retry-After": "15"},
                                detail="too many transcription endpoints are being checked; try again shortly")
        _being_checked.append(user.id)
        try:
            await db.commit()
            verdict = await probe_mod.probe_endpoint(url, token, model=model)
        except SSRFError as exc:
            raise _TranscriptionRejected("internal_address", None, str(exc))
        finally:
            _being_checked.remove(user.id)
        if not verdict["ok"] and probe_mod.is_config_fault(verdict["kind"]):
            raise _TranscriptionRejected(verdict["kind"], verdict.get("status"), verdict["reason"])
        if not verdict["ok"]:
            return {"ok": False, "kind": verdict["kind"]}
        return {"ok": True}

    probe_note = None
    if endpoint_changes:
        # Judged before the row lock is taken. When a concurrent write changed another part (url,
        # token or model) between the check and the lock, what would be stored is not what was judged:
        # the lock is let go and it is judged again. Nothing ever lands unprobed.
        for _ in range(_CHECKS_FOR_A_WRITE):
            judged = _merged_endpoint(user)
            try:
                probe_note = await _judge(judged)
            except _TranscriptionRejected as exc:
                return _rejected(exc)
            user = await get_current_user_for_update(user, db)
            if _merged_endpoint(user) == judged:
                break
        else:
            raise HTTPException(status.HTTP_409_CONFLICT,
                                detail="your transcription endpoint keeps changing; nothing was saved, try again")
    else:
        user = await get_current_user_for_update(user, db)
    await put_user_prefs(fields, "transcription_prefs", user, db, language_fields=language_fields)
    view = await get_user_transcription(user)
    if probe_note:
        view["probe"] = probe_note
    return view


@router.get("/user/transcription")
async def get_user_transcription(user: User = Depends(get_current_user)):
    data = user.data if isinstance(user.data, dict) else {}
    prefs = data.get("transcription_prefs") or {}
    return {
        "url": prefs.get("url"),
        "token_set": bool(prefs.get("token")),
        "token": mask_secret(prefs.get("token")),
        "model": prefs.get("model"),
        **transcription_language_mod.read(prefs),
    }
