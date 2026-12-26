"""Where the bot sends each participant's live sound (participant-audio.v1), when the caller asked for it.

The address and the secret are the account's, read from identity at every start and put in the bot's launch
document only: the row, the queue and a respawn keep no more than that it was asked for. The deployment switches
all of it on with ``VEXA_PARTICIPANT_AUDIO``.
"""
from __future__ import annotations

from typing import Optional

from vexa_meeting_api.bots.spawn.errors import ParticipantAudioRefused, ParticipantAudioUnknown
from vexa_meeting_api.bots.spawn.invocation import on_signed_in_profile
from vexa_meeting_api.bots.spawn.steps.sign_in import SignIn
from vexa_meeting_api.bots.spawn.steps.spawn_request import SpawnRequest
from vexa_meeting_api.machinery.infra.env_flags import env_switch
from vexa_meeting_api.machinery.infra.logs import log_event


def participant_audio(ask: SpawnRequest, bot_context: dict, signed_in: SignIn) -> Optional[dict]:
    """``{"url", "secret"}`` for the launch document, or None when it was not asked for.

    The caller who asks now is refused when it cannot be done. A start with nobody waiting for the answer
    (from the queue or a respawn) goes on without the sound, with a warning in the log: the meeting and its
    transcript matter more.
    """
    if ask.participant_audio is not True:
        return None
    try:
        return _receiver(ask, bot_context, signed_in)
    except (ParticipantAudioRefused, ParticipantAudioUnknown) as refused:
        if ask.new_meeting:
            raise
        row = ask.admit_queued or ask.respawn_of or {}
        log_event("bot_spawn_participant_audio_dropped", audience="user", level="warning", span="bots.create",
                  user_id=ask.user_id, meeting_id=str(row.get("id")), fields={"reason": str(refused)})
        return None


def _receiver(ask: SpawnRequest, bot_context: dict, signed_in: SignIn) -> dict:
    if not env_switch("VEXA_PARTICIPANT_AUDIO"):
        raise ParticipantAudioRefused("participant_audio is switched off on this server; leave it out")
    if on_signed_in_profile(ask.platform, signed_in=signed_in.authenticated):
        raise ParticipantAudioRefused("participant_audio is not available for a bot that joins signed in on this "
                                      "server; leave it out, or ask for a guest bot with bot_account \"none\" "
                                      "where the server allows one")
    if not ask.chat_stop_words:
        raise ParticipantAudioRefused("participant_audio needs chat_stop_words: without them nobody in the meeting "
                                      "can refuse through the bot. Add the words that end it, such as "
                                      "\"chat_stop_words\": [\"stop recording\"]")
    if not ask.chat_notice:
        raise ParticipantAudioRefused("participant_audio needs chat_notice: no sound goes out before the meeting was "
                                      "told in its chat. Add the line the bot posts, and name a stop word in it")
    if not bot_context:      # identity always states something, so an empty answer is no answer
        raise ParticipantAudioUnknown()
    saved = bot_context.get("participant_audio")
    if not (isinstance(saved, dict) and saved.get("url") and saved.get("secret")):
        raise ParticipantAudioRefused("participant_audio needs the address the sound is sent to: "
                                      "save it first with PUT /user/participant-audio")
    return {"url": saved["url"], "secret": saved["secret"]}
