"""How much one voice note, and one socket, may put into Redis."""
from __future__ import annotations

import os

DEFAULT_MAX_DURATION_SEC = 1800
DEFAULT_IDLE_TIMEOUT_SEC = 120
#: How long the audio stream and its sample count outlive their last write while a note runs. A
#: running note writes at least every ping (15 s); a note nobody writes to is ended by its bot's idle
#: timeout well before this.
STREAM_TTL_MIN_SEC = 600
#: How long the stream outlives its end marker: the bot reads the end within seconds, and the
#: lifecycle drops the stream when the note completes; this bounds a note whose bot never got there.
END_TTL_SEC = 300
#: Audio is taken at no more than this multiple of realtime, past a burst of PACE_BURST_SEC.
PACE_FACTOR = 1.5
PACE_BURST_SEC = 5.0
#: A keepalive entry is written at most this often (the browser pings every 15 s).
ALIVE_MIN_INTERVAL_SEC = 5.0
#: Text frames (stop, ping): a bucket of TEXT_FRAME_BURST, refilled TEXT_FRAMES_PER_SEC a second.
TEXT_FRAME_BURST = 20
TEXT_FRAMES_PER_SEC = 2.0


def _env_int(name: str, default: int) -> int:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(f"{name} must be a whole number of seconds, got {raw!r}")
    if value < 1:
        raise ValueError(f"{name} must be at least 1, got {value}")
    return value


def max_duration_sec() -> int:
    """The longest voice note, in seconds of audio (``VOICE_NOTE_MAX_DURATION_SEC``)."""
    return _env_int("VOICE_NOTE_MAX_DURATION_SEC", DEFAULT_MAX_DURATION_SEC)


def idle_timeout_sec() -> int:
    """How long a bot waits with no audio and no Stop before it ends the note
    (``VOICE_NOTE_IDLE_TIMEOUT_SEC``)."""
    return _env_int("VOICE_NOTE_IDLE_TIMEOUT_SEC", DEFAULT_IDLE_TIMEOUT_SEC)


def stream_ttl_sec() -> int:
    """How long a running note's stream outlives its last write: minutes, and always past the idle
    timeout (by then the bot has ended the note)."""
    return max(STREAM_TTL_MIN_SEC, 2 * idle_timeout_sec())
