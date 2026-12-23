"""A meeting's transcription faults as they are shown: what is counted, and one fixed sentence per kind.

The bot stores them as ``data.stt_fault`` (``{"kinds": [{kind, count, status, first_at, detail}], "total"}``), in the
``stt_degraded: <kind>×<count>`` reason and in a line of its log. The stored text is the service's own and is not shown.
"""
from __future__ import annotations

import re
from typing import Any

UNKNOWN = "unknown"
#: The kinds the bot reports (``TranscriptionFaultKind`` of its client, and ``lane_deaf``).
SENTENCES = {
    "payment_required": "The transcription service's account has no credit left.",
    "unauthorized": "The transcription service refused access.",
    "rate_limited": "The transcription service had too many requests.",
    "unavailable": "The transcription service failed or could not be reached.",
    "timeout": "The transcription service did not answer in time.",
    "bad_request": "The transcription service did not accept the request.",
    "lane_deaf": "Some of what was said could not be transcribed.",
    UNKNOWN: "Transcription failed for a part of the meeting.",
}
_MOST = 16                                                  # kinds, and other fields, of one report
_AT = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?(?:Z|[+-]\d\d:\d\d)")
_FIELD = re.compile(r"[a-z][a-z_]{0,31}")
_REASON = re.compile(r"stt_degraded:.*", re.DOTALL)
_COUNTED = re.compile(r"([a-z_]{1,32})×(\d{1,9})")
_LINE = re.compile(r"STT DEGRADED\b.*", re.DOTALL)
_HEAD = re.compile(r"STT DEGRADED \(([a-z_]{1,32})(?: HTTP (\d{3}))?\): ")


def _kind(value: Any) -> str:
    return value if isinstance(value, str) and value in SENTENCES else UNKNOWN


def sentence(kind: Any, status: Any = None) -> str:
    said = SENTENCES[_kind(kind)]
    return f"{said} (HTTP {status})" if _is_status(status) else said


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float))                  # a yes or no too


def _is_status(value: Any) -> bool:
    return isinstance(value, int) and 100 <= value <= 599


def _shown(value: dict, said: str) -> dict:
    """The numbers of ``value``; ``said`` in place of anything else it holds."""
    return {k: v if v is None or _is_number(v) else said for k, v in list(value.items())[:_MOST]
            if isinstance(k, str) and _FIELD.fullmatch(k)}


def _one(value: Any) -> dict:
    if not isinstance(value, dict):
        return {"kind": UNKNOWN, "detail": SENTENCES[UNKNOWN]}
    status = value.get("status")
    out = _shown({k: v for k, v in value.items() if k not in ("kind", "status", "first_at")}, sentence(value.get("kind"), status))
    out["kind"] = _kind(value.get("kind"))
    if _is_status(status):
        out["status"] = status
    at = value.get("first_at")
    if isinstance(at, str) and _AT.fullmatch(at):
        out["first_at"] = at
    return out


def size(value: Any) -> int:
    """How many values ``report`` reads."""
    kinds = value.get("kinds") if isinstance(value, dict) else None
    return 1 + (min(len(kinds), _MOST) * 5 if isinstance(kinds, list) else 0)


def report(value: Any) -> Any:
    """``data.stt_fault`` as it is shown."""
    if not value or _is_number(value):
        return value
    if not isinstance(value, dict):
        return SENTENCES[UNKNOWN]
    out = _shown({k: v for k, v in value.items() if k != "kinds"}, SENTENCES[UNKNOWN])
    if isinstance(value.get("kinds"), list):
        out["kinds"] = [_one(k) for k in value["kinds"][:_MOST]]
    return value if out == value else out


def _reason(found: "re.Match") -> str:
    parts = found[0][len("stt_degraded:"):].strip().split(", ", _MOST)[:_MOST]
    counted = [_COUNTED.fullmatch(p) for p in parts]
    return "stt_degraded: " + ", ".join(f"{_kind(m[1])}×{m[2]}" if m else UNKNOWN for m in counted)


def _line(found: "re.Match") -> str:
    head = _HEAD.match(found[0])
    kind, status = (_kind(head[1]), head[2]) if head else (UNKNOWN, None)
    return f"STT DEGRADED ({kind}{f' HTTP {status}' if status else ''}): {SENTENCES[kind]}"


def without_details(text: str) -> str:
    """``text`` with what follows the kind in the bot's log line and in its reason replaced."""
    if "STT DEGRADED" in text:
        text = _LINE.sub(_line, text)
    return _REASON.sub(_reason, text) if "stt_degraded:" in text else text
