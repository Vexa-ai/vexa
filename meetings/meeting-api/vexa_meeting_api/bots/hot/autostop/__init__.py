"""The automatic stop: content that joins badly is no longer chosen. No key and no write: it is worked
out from the launches already in the database, so every replica and every restart reaches the same verdict."""
from vexa_meeting_api.bots.hot.autostop.outcome import outcome
from vexa_meeting_api.bots.hot.autostop.stopped import Verdict, stopped
from vexa_meeting_api.bots.hot.autostop.thresholds import (
    ANY_FAILURES,
    AUDIO_LIVE_MS,
    AUDIO_WITHIN_ENV,
    AUDIO_WITHIN_MS,
    AUDIO_WITHIN_S_BOUNDS,
    LOOK_AT,
    MIN_LAUNCHES,
    MIN_Z,
    PER_ACCOUNT,
    SAY_AT,
    TEST_ROOM_FAILURES,
    TRY_AGAIN_AFTER,
    WORSE_BY,
    audio_live_ms,
)
from vexa_meeting_api.bots.hot.autostop.verdict import accounts, failing, verdict

__all__ = [
    "ANY_FAILURES", "AUDIO_LIVE_MS", "AUDIO_WITHIN_ENV", "AUDIO_WITHIN_MS", "AUDIO_WITHIN_S_BOUNDS", "LOOK_AT",
    "MIN_LAUNCHES", "MIN_Z", "PER_ACCOUNT", "SAY_AT", "TEST_ROOM_FAILURES", "TRY_AGAIN_AFTER", "Verdict",
    "WORSE_BY", "accounts", "audio_live_ms", "failing", "outcome", "stopped", "verdict",
]
