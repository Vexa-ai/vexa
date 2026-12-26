"""The automatic stop's numbers, all in one place: how many failures stop a content, how much worse it
must join than the default, and how long a capture bundle may hear nothing."""
from __future__ import annotations

import os
from datetime import timedelta
from typing import Mapping, Optional

TEST_ROOM_FAILURES = 3          # in a row, in test rooms
ANY_FAILURES = 15               # in a row, each in another meeting
PER_ACCOUNT = 5                 # of them, at most, from one account: the row is full only with three accounts in it
SAY_AT = 8                      # in a row on one platform: an alert, no stop
MIN_LAUNCHES = 40               # on each side, before rates are compared
WORSE_BY = 0.10                 # joined share, variant under default
MIN_Z = 2.3                     # two-proportion z: about 1 chance in 100 by luck
TRY_AGAIN_AFTER = timedelta(days=7)   # an account passed over meets the variant again
LOOK_AT = 400                   # newest launches read per side
AUDIO_WITHIN_MS = 5 * 60_000    # a capture bundle that joined and heard no audio for this long failed
AUDIO_WITHIN_ENV = "VEXA_BOT_HOT_AUDIO_WITHIN_S"
AUDIO_WITHIN_S_BOUNDS = (60, 3600)    # tuning: a value outside is held to the nearer end


def audio_live_ms(env: Optional[Mapping[str, str]] = None) -> Optional[int]:
    """The audio window, in ms, when ``AUDIO_WITHIN_ENV`` turns on judging a launch while it runs; None
    when it is unset or not a whole number, which keeps the judgement at the end of a launch only."""
    raw = (os.environ if env is None else env).get(AUDIO_WITHIN_ENV, "").strip()
    try:
        seconds = int(raw)
    except ValueError:
        return None
    low, high = AUDIO_WITHIN_S_BOUNDS
    return min(max(seconds, low), high) * 1000


AUDIO_LIVE_MS = audio_live_ms()       # read once, at import: a change of the setting is a restart


def window_ms() -> int:
    """The audio window in force: the setting's when it is on, else AUDIO_WITHIN_MS."""
    return AUDIO_LIVE_MS if AUDIO_LIVE_MS is not None else AUDIO_WITHIN_MS
