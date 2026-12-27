"""The webhook.v1 envelope: the one shape every delivery carries, and what of a meeting may ride in it."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional
from uuid import uuid4

from vexa_meeting_api.doors.outbound.stored_text import safe_row_data

WEBHOOK_API_VERSION = "2026-03-01"

# Keys of meeting.data that never leave in a payload.
INTERNAL_DATA_KEYS = frozenset({
    # delivery bookkeeping, and the subscriber's own settings
    "webhook_delivery", "webhook_deliveries", "webhook_secret", "webhook_secrets",
    "webhook_events", "webhook_url", "outbound_events",
    # runtime handles
    "bot_container_id", "container_name",
    # An internal rating input: a receiver gets the `service_provenance` made at the meeting's end.
    "transcription_provider",
    # For readers that ask the API.
    "transcript_gaps",
    # The service's own bookkeeping (`outputs.transcripts.gap_fill`).
    "gap_fill",
    # How loud the call was: read from the row (`bots.lifecycle.audio_levels`).
    "audio_levels",
    # When a stop was first asked for, and the bot's last write after it: read by the sweeps only.
    "stop_requested_at", "bot_wrote_at",
    # A runtime workload still to be deleted, and what a start heard of its workload (`bots.spawn`).
    "workload_left", "start_heard",
    # The bot sessions whose recording its owner deleted (`outputs.recordings`).
    "recording_deleted_sessions",
    # Which hot code and values the bot ran (`bots.hot`): the operator's, not the customer's.
    "bot_hot", "bot_hot_ran", "bot_hot_used", "bot_hot_before",
    # The wait its owner was told of a second time (`bots.lifecycle.still_waiting`).
    "waiting_told_again",
    # The booking stamp the auto-join sweep writes for the capacity reserve.
    "booking",
    # A queued request's replay, which carries the meeting passcode.
    "queued_request",
    # Names and speaking times of everybody in the meeting. They stay where the owner can erase
    # them; a copy at a webhook receiver is out of Vexa's reach.
    "retained_context",
    # Who asked to be left out, until what they said before is erased.
    "refused_speakers",
})

_OWNER_LOG_KEYS = frozenset({"bot_logs", "bot_logs_truncated"})


def build_envelope(event_type: str, data: Dict[str, Any], event_id: Optional[str] = None) -> Dict[str, Any]:
    """`{event_id, event_type, api_version, created_at, data}`.

    `event_id` is the receiver's idempotency key: pass one derived from what makes the event
    unique, so a redelivery dedupes. Without one a random id is minted.
    """
    return {
        "event_id": event_id or f"evt_{uuid4().hex}",
        "event_type": event_type,
        "api_version": WEBHOOK_API_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "data": data,
    }


def clean_meeting_data(data: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Strip internal keys from meeting.data before it ships in a payload."""
    if not data:
        return {}
    # What is sent and what never is: webhook.v1, README "What `meeting.data` holds" and `$defs/MeetingData`.
    # Imported here: the meeting's record imports webhooks.
    from vexa_meeting_api.meeting.record.projection import RESPONSE_OMIT_KEYS, is_sensitive_key

    # The name rule is for keys a service writes on the row. A caller cannot write one there: what a caller
    # sends lies under `metadata`, and comes back whole, whatever its keys are called.
    return {
        k: v for k, v in safe_row_data(data).items()
        if k not in INTERNAL_DATA_KEYS and not is_sensitive_key(k)
        and (k not in RESPONSE_OMIT_KEYS or k in _OWNER_LOG_KEYS)
    }
