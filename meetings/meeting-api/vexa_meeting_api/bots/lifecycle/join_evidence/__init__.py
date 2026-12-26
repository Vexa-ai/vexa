"""Why a bot did not get in: what happened and whose it is, stored beside the meeting's end."""

from vexa_meeting_api.bots.lifecycle.join_evidence.classify import (
    DETAIL_MAX_CHARS,
    LOBBY_EXPIRY_FRACTION,
    attribute_join_failure,
    classify_join_failure,
)
from vexa_meeting_api.bots.lifecycle.join_evidence.evidence import (
    build_join_evidence,
    evidence_from_event,
    normalize_evidence,
)
from vexa_meeting_api.bots.lifecycle.join_evidence.platform_response import (
    KNOWN_PLATFORM_CODES,
    KNOWN_REFUSAL_TEXT,
    PLATFORM_CODES_MAX,
    clean_platform_response,
    platform_codes,
)
from vexa_meeting_api.bots.lifecycle.join_evidence.reasons import (
    JoinFailureAttribution, JoinFailureReason,
)

__all__ = [
    "DETAIL_MAX_CHARS",
    "KNOWN_PLATFORM_CODES",
    "KNOWN_REFUSAL_TEXT",
    "LOBBY_EXPIRY_FRACTION",
    "PLATFORM_CODES_MAX",
    "JoinFailureAttribution",
    "JoinFailureReason",
    "attribute_join_failure",
    "build_join_evidence",
    "classify_join_failure",
    "clean_platform_response",
    "evidence_from_event",
    "normalize_evidence",
    "platform_codes",
]
