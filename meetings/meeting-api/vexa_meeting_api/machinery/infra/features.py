"""features.py — the install's switched-on features (``VEXA_FEATURES``), as this service answers them.

Identity and the MCP service answer by the same parse rules; a domain may not import another, so each
keeps its own copy, and ``vexa_meeting_api/bots/bot_accounts/tests/test_feature_switch.py`` pins this one's cases. The names asked here: ``browser_bots`` (``bot_accounts/``),
``meeting_upload`` (``upload/``), ``recording_transcribe`` and ``recording_retranscribe`` (``transcribe/``);
``room_voices`` (``transcribe/voices.py``, and a voice note's start) answers ``named``, which ``all`` does not reach:

    empty or unset    every feature off (the release default)
    ``all``           every feature on (a dev stack)
    ``browser_bots``  just the named ones on (a comma list)
    ``all,-name``     a ``-name`` after ``all`` takes one back

Read from the process environment on every request.
"""
from __future__ import annotations

import os
from typing import Mapping, Optional

ENV = "VEXA_FEATURES"
REASON = "feature_disabled"


def switched_on(name: str, env: Optional[Mapping[str, str]] = None) -> bool:
    """``name``'s answer from ``VEXA_FEATURES``."""
    raw = str((env if env is not None else os.environ).get(ENV) or "")
    on = False
    for token in (t.strip().lower() for t in raw.split(",")):
        if not token:
            continue
        value = not token.startswith("-")
        token = token.lstrip("-+").strip()
        if token in ("all", name):
            on = value
    return on


def named(name: str, env: Optional[Mapping[str, str]] = None) -> bool:
    """Whether ``VEXA_FEATURES`` names ``name`` itself: ``all`` does not switch it on, and ``-name`` takes it back."""
    raw = str((env if env is not None else os.environ).get(ENV) or "")
    on = False
    for token in (t.strip().lower() for t in raw.split(",")):
        if token.lstrip("-+").strip() == name:
            on = not token.startswith("-")
    return on


def refusal(name: str, summary: str) -> dict:
    """The one body every switched-off route answers with."""
    return {
        "status": "refused",
        "reason": REASON,
        "feature": name,
        "instruction": f"{name} is switched off on this deployment. Do not retry it another way; say "
                       f"it is not available here.",
        "tell_your_person": f"This isn't switched on here yet ({summary}). An administrator can turn it on.",
    }
