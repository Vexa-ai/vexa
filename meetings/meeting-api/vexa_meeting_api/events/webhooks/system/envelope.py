"""What a named target receives of a meeting: an allow-list, with every value type-checked."""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Optional

# meeting.data carries share grants, session paths, viewer emails, invites and bot logs.
# A named target gets none of it: only the fields below, and nothing widens the list.
MINIMAL_ENVELOPE_FIELDS = ("event_id", "event_type", "api_version", "created_at")
MINIMAL_MEETING_FIELDS = (
    "id", "user_id", "platform", "native_meeting_id", "status",
    "start_time", "end_time", "billing_treatment",
)
MINIMAL_PROVENANCE_FIELDS = (
    "bot_admitted_at", "bot_departed_at", "transcription_provider",
    "transcription_outcome", "lifecycle_contract_version",
)
# Each of these passes its own guard; a value of the wrong type or outside its vocabulary becomes null.
MINIMAL_MEETING_GUARDED_FIELDS = (
    "created_at",              # ISO-8601 timestamp
    "completion_reason",       # one of COMPLETION_REASONS
    "failure_stage",           # one of FAILURE_STAGES
    "segments_captured",       # non-negative integer
    "transcription_language",  # one language code
)
MINIMAL_PROVENANCE_GUARDED_FIELDS = ("bot_outcome",)  # one of BOT_OUTCOMES

# lifecycle.v1 CompletionReason values, plus `start_failed` (a workload dead on arrival).
COMPLETION_REASONS = frozenset({
    "stopped", "left_alone", "startup_alone", "evicted", "awaiting_admission_timeout",
    "awaiting_admission_rejected", "platform_join_refused", "join_failure",
    "auth_session_missing", "meeting_not_found", "validation_error", "max_bot_time_exceeded",
    "start_failed",
})
FAILURE_STAGES = frozenset({"requested", "joining", "awaiting_admission", "active"})
BOT_OUTCOMES = frozenset({"never_admitted", "failed", "served"})
_LANGUAGE_CODE = re.compile(r"[a-z]{2,3}")


def minimal_terminal_envelope(envelope: dict) -> dict:
    """The envelope a named target gets: same shape, same `event_id`, `data.meeting` cut to the allow-list.

    Projecting an already projected envelope changes nothing, so a retry may project its stored entry again.
    """
    meeting = _meeting_of(envelope)
    projected = {key: _scalar(meeting.get(key)) for key in MINIMAL_MEETING_FIELDS}
    projected["billing_treatment"] = _billing_treatment(meeting, projected["billing_treatment"])
    projected.update(_guarded_meeting_fields(meeting))
    projected["service_provenance"] = _provenance(meeting.get("service_provenance"))
    out = {key: _scalar(envelope.get(key)) for key in MINIMAL_ENVELOPE_FIELDS}
    out["data"] = {"meeting": projected}
    return out


def _meeting_of(envelope: dict) -> dict:
    """`data.meeting`, or an empty dict."""
    return _dict(_dict(envelope.get("data")).get("meeting"))


def _dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _billing_treatment(meeting: dict, at_meeting_level: Any) -> Any:
    """The meeting-level value, else the one inside `data.service_authority`."""
    if at_meeting_level is not None:
        return at_meeting_level
    return _scalar(_dict(_dict(meeting.get("data")).get("service_authority")).get("billing_treatment"))


def _who_refused(meeting: dict, data: dict) -> Any:
    """The completion reason, but the platform's own refusal by its name. The API and the customers' webhooks keep the
    documented `awaiting_admission_rejected` for both and tell them apart in `join_evidence`, which a named target never gets."""
    reason = meeting.get("completion_reason")
    if reason == "awaiting_admission_rejected" and _dict(data.get("join_evidence")).get("reason") == "platform_join_refused":
        return "platform_join_refused"
    return reason


def _guarded_meeting_fields(meeting: dict) -> dict:
    """The five guarded fields, read from the meeting or from its `data`, each through its guard."""
    # The last two live in meeting.data on a full body and beside it on a projected one.
    data = _dict(meeting.get("data"))
    return {
        "created_at": _timestamp(meeting.get("created_at")),
        "completion_reason": _one_of(_who_refused(meeting, data), COMPLETION_REASONS),
        "failure_stage": _one_of(meeting.get("failure_stage"), FAILURE_STAGES),
        "segments_captured": _count(data.get("segments_captured", meeting.get("segments_captured"))),
        "transcription_language": _language_code(
            data.get("transcription_language", meeting.get("transcription_language"))),
    }


def _provenance(provenance: Any) -> Optional[dict]:
    """The allow-listed `service_provenance`, or null when the meeting has none."""
    if not isinstance(provenance, dict):
        return None
    projected = {key: _scalar(provenance.get(key)) for key in MINIMAL_PROVENANCE_FIELDS}
    projected["bot_outcome"] = _one_of(provenance.get("bot_outcome"), BOT_OUTCOMES)
    return projected


def _scalar(value: Any) -> Any:
    """Keep only a plain scalar; anything structured is dropped, never passed through."""
    if value is None or isinstance(value, str):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    return None


def _one_of(value: Any, allowed: frozenset) -> Optional[str]:
    """A string from a closed vocabulary, or null."""
    return value if isinstance(value, str) and value in allowed else None


def _timestamp(value: Any) -> Optional[str]:
    """An ISO-8601 timestamp string, or null (free text never passes)."""
    if not isinstance(value, str) or len(value) > 40:
        return None
    try:
        datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
    except ValueError:
        return None
    return value


def _count(value: Any) -> Optional[int]:
    """A non-negative integer, or null."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _language_code(value: Any) -> Optional[str]:
    """ONE language code out of the stored language block (or a bare code); the allowed list
    and the source are dropped. Null when unset (automatic) or not a code."""
    if isinstance(value, dict):
        value = value.get("language")
    if isinstance(value, str) and _LANGUAGE_CODE.fullmatch(value):
        return value
    return None
