"""A meeting's status, moved only by evidence from the bot and the runtime (lifecycle.v1).

The folder's one door: other folders import these names and nothing deeper.
"""
from vexa_meeting_api.bots.lifecycle.join_evidence import (
    JoinFailureAttribution,
    JoinFailureReason,
    attribute_join_failure,
    build_join_evidence,
    classify_join_failure,
)
from vexa_meeting_api.bots.lifecycle.record import MeetingRecord, MeetingStore
from vexa_meeting_api.bots.lifecycle.sink import LifecycleSink, StatusChange
from vexa_meeting_api.bots.lifecycle.status import (
    BotStatus,
    CompletionReason,
    FailureStage,
    IllegalTransition,
    LEGAL_TRANSITIONS,
    TransitionSource,
    can_transition,
)
from vexa_meeting_api.bots.lifecycle.occurrence import (
    Disposition,
    disposition,
    may_dispatch_again,
)
from vexa_meeting_api.bots.lifecycle.provenance import LIFECYCLE_CONTRACT_VERSION
from vexa_meeting_api.bots.lifecycle.retry import (
    JoinRetryController,
    RetryClass,
    RetryOutcome,
    RetryPolicy,
    classify_retry,
    is_transient,
)
from vexa_meeting_api.bots.lifecycle.stop.user_stop import (
    LeaveCommandPublisher,
    classify_user_stop,
    leave_command_channel,
    leave_command_payload,
    request_stop,
    stop_event_for,
)
from vexa_meeting_api.bots.lifecycle.status_webhook import build_status_change_envelope, build_typed_envelope, typed_event_type

__all__ = [
    "BotStatus",
    "CompletionReason",
    "FailureStage",
    "IllegalTransition",
    "LEGAL_TRANSITIONS",
    "LIFECYCLE_CONTRACT_VERSION",
    "LifecycleSink",
    "MeetingRecord",
    "MeetingStore",
    "StatusChange",
    "TransitionSource",
    "JoinFailureAttribution",
    "JoinFailureReason",
    "attribute_join_failure",
    "build_join_evidence",
    "classify_join_failure",
    "LeaveCommandPublisher",
    "JoinRetryController",
    "RetryClass",
    "RetryOutcome",
    "RetryPolicy",
    "build_status_change_envelope",
    "build_typed_envelope",
    "typed_event_type",
    "classify_retry",
    "classify_user_stop",
    "is_transient",
    "leave_command_channel",
    "leave_command_payload",
    "request_stop",
    "stop_event_for",
    "can_transition",
    "Disposition",
    "disposition",
    "may_dispatch_again",
]
