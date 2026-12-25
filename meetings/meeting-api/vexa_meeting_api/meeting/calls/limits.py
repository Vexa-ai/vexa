"""How long a call may run, how long its room waits empty, how many may join, and whether a
caller may turn transcription off."""
from __future__ import annotations

import os
from dataclasses import dataclass

from vexa_meeting_api.machinery.infra.env_flags import env_switch
from vexa_meeting_api.meeting.calls.errors import CallsMisconfigured

DEFAULT_MAX_DURATION_SEC = 4 * 3600
DEFAULT_EMPTY_GRACE_SEC = 30
#: A call started and then abandoned before anyone joined ends this soon.
DEFAULT_FIRST_JOIN_TIMEOUT_SEC = 30
DEFAULT_MAX_PARTICIPANTS = 50


@dataclass(frozen=True)
class CallLimits:
    max_duration_sec: int
    empty_grace_sec: int
    first_join_timeout_sec: int
    max_participants: int
    transcription_switchable: bool
    #: The sound of a shared screen is transcribed too, as its own speaker; the room's notice says so.
    screen_share_audio: bool = True
    #: A person may save a LiveKit server of their own and have its rooms transcribed.
    own_servers: bool = False

    @classmethod
    def from_env(cls) -> "CallLimits":
        """Read `CALL_MAX_DURATION_SEC`, `CALL_EMPTY_GRACE_SEC`, `CALL_FIRST_JOIN_TIMEOUT_SEC`,
        `CALL_MAX_PARTICIPANTS`, `CALL_TRANSCRIPTION_SWITCHABLE`, `CALL_TRANSCRIBE_SHARED_SCREEN`,
        `CALL_OWN_SERVERS`.
        Raises `CallsMisconfigured` naming a setting that is no usable number. The switches are
        `env_switch`: off, on and off when unset, and off for a word nobody knows."""
        return cls(
            max_duration_sec=_whole_number("CALL_MAX_DURATION_SEC", DEFAULT_MAX_DURATION_SEC),
            empty_grace_sec=_whole_number("CALL_EMPTY_GRACE_SEC", DEFAULT_EMPTY_GRACE_SEC, minimum=0),
            first_join_timeout_sec=_whole_number("CALL_FIRST_JOIN_TIMEOUT_SEC", DEFAULT_FIRST_JOIN_TIMEOUT_SEC),
            max_participants=_whole_number("CALL_MAX_PARTICIPANTS", DEFAULT_MAX_PARTICIPANTS),
            transcription_switchable=env_switch("CALL_TRANSCRIPTION_SWITCHABLE"),
            screen_share_audio=env_switch("CALL_TRANSCRIBE_SHARED_SCREEN", default=True),
            own_servers=env_switch("CALL_OWN_SERVERS"),
        )


def _whole_number(name: str, default: int, minimum: int = 1) -> int:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        value = None
    if value is None or value < minimum:
        raise CallsMisconfigured(name, minimum)
    return value
