"""What one launch says about the run it was given: the bot got into the meeting, it did not, or the
launch says nothing (not the variant's doing, or not over)."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from vexa_meeting_api.bots.hot.autostop import thresholds
from vexa_meeting_api.bots.hot.report import NOT_THE_RECORDED_RUN
from vexa_meeting_api.bots.hot.run_shape import IMAGE, KINDS


def outcome(row: dict) -> Optional[bool]:
    """True: the bot was in the meeting. False: it never was, or its capture bundle heard nothing.
    None: not the variant's doing, or not over."""
    ran, chosen = row.get("ran"), row.get("chosen") or {}
    bundles = [kind for kind in KINDS if (chosen.get(kind) or {}).get("version", IMAGE) != IMAGE]
    over = row.get("status") in ("failed", "completed") and not row.get("stop_requested")
    if not ran:
        # a bot that never reported: a bundle can hang as it loads, and so can a node. In a test room it is the bundle
        return False if over and bundles and chosen.get("reason") == "test_room" and not row.get("active") else None
    if any((ran.get(kind) or {}).get("source") == IMAGE for kind in bundles):
        return None                     # it fell back to the image: nothing about the variant
    if ran.get("confirm") in NOT_THE_RECORDED_RUN:
        return None                     # as it started, the bot was told to run something else, or heard nothing
    if ran.get("joined"):
        if over and "capture" in bundles:
            return _heard(ran)
        if "capture" in bundles and _silent_too_long(row):
            return False
        return True
    return False if over else None


def _heard(ran: dict) -> bool:
    """A launch that joined with a capture bundle and is over: whether audio flowed within the window of
    the join. A bot that reported neither number, or left sooner without audio, is not judged by it."""
    audio, silent = ran.get("audio_ms"), ran.get("no_audio_ms")
    if isinstance(audio, int):
        return audio <= thresholds.window_ms()
    return not (isinstance(silent, int) and silent >= thresholds.window_ms())


def _silent_too_long(row: dict, now: Optional[datetime] = None) -> bool:
    """A launch that still runs: whether it has been in the meeting longer than the window and reported
    no audio. Only with the live judgement on, and only for a bot that reports the first audio as it
    comes (``audio_signal``)."""
    ran = row.get("ran") or {}
    joined_at = row.get("joined_at")
    if thresholds.AUDIO_LIVE_MS is None or ran.get("audio_signal") is not True or not isinstance(joined_at, datetime):
        return False
    if isinstance(ran.get("audio_ms"), int):
        return ran["audio_ms"] > thresholds.AUDIO_LIVE_MS
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)      # as joined_at
    return (now - joined_at).total_seconds() * 1000 >= thresholds.AUDIO_LIVE_MS
