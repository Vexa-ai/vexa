"""The bot's report of what it really ran (bot-hot.v1 ``Report``), reduced to what the contract names
before it lands in ``meetings.data.bot_hot_ran``."""
from __future__ import annotations

import math
from typing import Any, Optional

from vexa_meeting_api.bots.hot.bounds import is_int, normalize_by_language, normalize_settings
from vexa_meeting_api.bots.hot.run_shape import IMAGE, KINDS
from vexa_meeting_api.machinery.infra.storable import text

# what a starting bot heard when it asked what to run: the run recorded, another one, or no answer
CONFIRMS = ("same", "changed", "unanswered")
# the answers after which a launch says nothing about the run recorded for it
NOT_THE_RECORDED_RUN = ("changed", "unanswered")
# from the join to the first audio captured; or, while none has flowed, how long the bot has been in without any
AUDIO = ("audio_ms", "no_audio_ms")
# where a bundle's code came from
SOURCES = ("bundle", IMAGE)


def sanitize_report(raw: Any) -> Optional[dict]:
    """The report with only the contract's fields, each held to its bounds. Anything else is no report:
    None, and never a reason to change the status transition it rides on."""
    if not isinstance(raw, dict) or not isinstance(raw.get("settings"), dict):
        return None
    problems = raw.get("problems")
    settings, dropped = normalize_settings(raw["settings"], "settings")
    out: dict = {"settings": settings,
                 "problems": [text(p, 300) for p in ([*problems] if isinstance(problems, list) else []) + dropped][:20]}
    by_language = normalize_by_language(raw.get("settings_by_language"), "settings_by_language")[0]
    if by_language:
        out["settings_by_language"] = by_language
    for kind in KINDS:
        report = _bundle_report(raw.get(kind))
        if report:
            out[kind] = report
    if raw.get("confirm") in CONFIRMS:
        out["confirm"] = raw["confirm"]
    for k in AUDIO:                                  # when audio first flowed after the join, in ms (hot/report.ts)
        if is_int(raw.get(k)) and 0 <= raw[k] < 2**53:
            out[k] = raw[k]
    if raw.get("audio_signal") is True:              # this bot reports the first audio as it comes (autostop/outcome.py)
        out["audio_signal"] = True
    return out


def _bundle_report(raw: Any) -> Optional[dict]:
    """One bundle's part: source, version, sha256, key id, fallback, load time, and what it asked for."""
    if not isinstance(raw, dict) or raw.get("source") not in SOURCES:
        return None
    out = {k: _scalar(raw[k]) for k in ("source", "version", "sha256", "key_id", "fallback", "fallback_detail", "load_ms")
           if _scalar(raw.get(k)) is not None}
    asked = raw.get("requested")
    if isinstance(asked, dict):
        out["requested"] = {k: text(asked[k], 200) for k in ("version", "sha256") if k in asked}
    return out


def _scalar(value: Any) -> Any:
    """A string, bool or number a row can hold exactly; None for anything else."""
    if isinstance(value, str):
        return text(value, 500)
    if isinstance(value, bool) or (isinstance(value, int) and abs(value) < 2**53) or (isinstance(value, float) and math.isfinite(value)):
        return value
    return None
