"""The person's routes over where their bots send each participant's live sound. Their own API key only."""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import attributes

from vexa_identity.callers.person_key import get_current_user, get_current_user_for_update
from vexa_identity.db import get_db
from vexa_identity.person import participant_audio
from vexa_identity.schema.models import User

router = APIRouter()


@router.put("/user/participant-audio")
async def set_participant_audio(update: participant_audio.ParticipantAudioUpdate,
                                user: User = Depends(get_current_user_for_update),
                                db: AsyncSession = Depends(get_db)):
    """Save the address. Every save makes a new secret, and this answer is the only one that shows it."""
    try:
        setting = participant_audio.new_setting(participant_audio.checked_address(update.url))
    except participant_audio.AddressRefused as refused:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(refused))
    await _store(setting, user, db)
    return {"url": setting["url"], "secret_set": True, "secret": setting["secret"]}


@router.get("/user/participant-audio")
async def get_participant_audio(user: User = Depends(get_current_user)):
    return participant_audio.view(user.data if isinstance(user.data, dict) else {})


@router.delete("/user/participant-audio")
async def delete_participant_audio(user: User = Depends(get_current_user_for_update),
                                   db: AsyncSession = Depends(get_db)):
    """Forget the address and the secret. A bot already in a meeting keeps sending until it leaves."""
    await _store(None, user, db)
    return participant_audio.view({})


async def _store(setting, user: User, db: AsyncSession) -> None:
    data = dict(user.data or {})
    data.pop(participant_audio.KEY, None)
    if setting:
        data[participant_audio.KEY] = setting
    user.data = data
    attributes.flag_modified(user, "data")
    db.add(user)
    await db.commit()
