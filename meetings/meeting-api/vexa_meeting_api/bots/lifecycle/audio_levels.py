"""How loud a call was, as the bot reports it on its last event.

Kept on the meeting row at `data.audio_levels`, and left off every answer and webhook. Numbers only: the middle
and the 10th percentile of the loudness (RMS) of the frames at or above the silence level, and the seconds of text
cut as placed over silence, for the call and for each lane. A lane is named by its capture channel (`ch-<n>`,
`ch-?`) or `mixed` and by nothing else. A report with a key this module does not know is refused whole, so the field
cannot carry other data into the row; one without the section leaves the row as it is.
"""
from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional

MAX_LANES = 64
# A level is an RMS of samples in [-1, 1]; seconds are bounded by a week.
MAX_LEVEL = 1.0
MAX_SECONDS = 7 * 24 * 3600.0

CALL_KEYS = {"active_rms_p50": MAX_LEVEL, "active_rms_p10": MAX_LEVEL, "over_silence_s": MAX_SECONDS}
LANE_KEYS = {"active_s": MAX_SECONDS, "active_rms_p50": MAX_LEVEL, "active_rms_p10": MAX_LEVEL,
             "over_silence_s": MAX_SECONDS}
LANE_NAME = re.compile(r"^(ch-\d{1,4}|ch-\?|mixed)$")


def _number(value: Any, top: float) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or value < 0 or value > top:
        return None
    return round(float(value), 4)


def _numbers(raw: Dict[str, Any], keys: Dict[str, float]) -> Optional[Dict[str, float]]:
    out: Dict[str, float] = {}
    for key, top in keys.items():
        if key not in raw:
            continue
        value = _number(raw[key], top)
        if value is None:
            return None
        out[key] = value
    return out


def sanitize_audio_levels(raw: Any) -> Optional[Dict[str, Any]]:
    """The report as it is kept, or None when there is none or it is refused.

    Refused: anything but an object, a key not named here, a number that is not finite, negative or past its
    bound, a lane named otherwise than above, or more than `MAX_LANES` lanes.
    """
    if not isinstance(raw, dict) or set(raw) - set(CALL_KEYS) - {"lanes"}:
        return None
    call = _numbers(raw, CALL_KEYS)
    if call is None:
        return None
    lanes_raw = raw.get("lanes", [])
    if not isinstance(lanes_raw, list) or len(lanes_raw) > MAX_LANES:
        return None
    lanes: List[Dict[str, Any]] = []
    for lane in lanes_raw:
        if not isinstance(lane, dict) or set(lane) - set(LANE_KEYS) - {"lane"}:
            return None
        name = lane.get("lane")
        if not isinstance(name, str) or not LANE_NAME.match(name):
            return None
        numbers = _numbers(lane, LANE_KEYS)
        if numbers is None:
            return None
        lanes.append({"lane": name, **numbers})
    return {**call, "lanes": lanes}
