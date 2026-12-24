"""Whether the bots of this deployment have a voice (``VEXA_BOT_VOICE``). Off when absent; read on every request.

Off: no bot is started with its voice armed, whatever the request, the queue or the row of an earlier bot says, and the
speak routes tell no bot anything. A bot whose voice is armed may join with its microphone open.
"""
from __future__ import annotations

from vexa_meeting_api.machinery.infra.env_flags import env_flag

VOICE_ENV = "VEXA_BOT_VOICE"


def bots_have_a_voice() -> bool:
    return env_flag(VOICE_ENV, default=False)
