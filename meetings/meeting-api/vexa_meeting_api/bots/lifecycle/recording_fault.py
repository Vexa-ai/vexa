"""Recording was on and nothing was recorded, as the bot reports it on its last event.

Kept on the meeting row at `data.recording_fault`. `data.reason` alone does not hold it: it says the kind but
not the cause, and a transcription fault of the same run takes its place.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Optional

MAX_DETAIL = 300
_KIND = re.compile(r"[a-z][a-z_]{0,63}")


def sanitize_recording_fault(raw: Any) -> Optional[Dict[str, str]]:
    """`{kind, detail}` of a bot's report, or None when it names no kind. A kind this service does not know
    is kept: the bot may be newer. Nothing else of the report is."""
    if not isinstance(raw, dict) or not isinstance(raw.get("kind"), str) or not _KIND.fullmatch(raw["kind"]):
        return None
    detail = raw.get("detail")
    return {"kind": raw["kind"], **({"detail": detail[:MAX_DETAIL]} if isinstance(detail, str) and detail else {})}
