"""The vocabulary of a failed join: what happened, and whose it is.

Two axes carried beside lifecycle.v1's CompletionReason, never in its place. The reliability
measure counts only `system_fault`: a user who stopped their own bot and a host who never
clicked admit are not the software failing.
"""
from __future__ import annotations

from enum import Enum
from typing import Dict


class JoinFailureReason(str, Enum):
    """What happened. Where lifecycle.v1 already names the fact, its word is used here too.

    The bot holds the same list (`meetings/bot/src/join/evidence.ts`)."""

    #: A host denied the bot, or a rule of the meeting did.
    AWAITING_ADMISSION_REJECTED = "awaiting_admission_rejected"
    #: The platform refused the bot itself, before a host saw a request: Meet every pod tried, Zoom an automated client.
    PLATFORM_JOIN_REFUSED = "platform_join_refused"
    #: The bot sat in the waiting room until its budget ran out.
    AWAITING_ADMISSION_TIMEOUT = "awaiting_admission_timeout"
    #: The saved browser profile was signed out.
    AUTH_SESSION_MISSING = "auth_session_missing"
    #: The platform says no meeting exists behind the link.
    MEETING_NOT_FOUND = "meeting_not_found"
    #: The page loaded, but no sign of a waiting room or a meeting ever showed.
    NEVER_REACHED_LOBBY = "never_reached_lobby"
    #: The bot never got to the meeting page.
    NAVIGATION_FAILURE = "navigation_failure"
    #: The page came up in another language than English, so the bot could not read it.
    UI_LOCALE_MISMATCH = "ui_locale_mismatch"
    #: The user ended the run before the bot was let in. Not api.v1's `stopped_before_admission`, which
    #: is another field with a near but different meaning.
    STOPPED_WHILE_JOINING = "stopped_while_joining"
    #: The signals support none of the above; `detail` holds what the producer saw.
    UNKNOWN = "unknown"


class JoinFailureAttribution(str, Enum):
    """Whose it is."""

    #: Ours: the only one the reliability measure counts.
    SYSTEM_FAULT = "system_fault"
    USER_ACTION = "user_action"
    HOST_ACTION = "host_action"
    #: The platform refused or changed in a way we can positively identify.
    EXOGENOUS_PLATFORM = "exogenous_platform"
    #: Nothing supports an owner. Never folded into another value.
    UNKNOWN = "unknown"


# A completion reason that already names the cause is read directly.
REASON_BY_COMPLETION_REASON: Dict[str, JoinFailureReason] = {
    "auth_session_missing": JoinFailureReason.AUTH_SESSION_MISSING,
    "meeting_not_found": JoinFailureReason.MEETING_NOT_FOUND,
    "awaiting_admission_rejected": JoinFailureReason.AWAITING_ADMISSION_REJECTED,
    "platform_join_refused": JoinFailureReason.PLATFORM_JOIN_REFUSED,
    "awaiting_admission_timeout": JoinFailureReason.AWAITING_ADMISSION_TIMEOUT,
    "stopped": JoinFailureReason.STOPPED_WHILE_JOINING,
}

# The owner of each reason until the producer's own message gives evidence of another.
ATTRIBUTION_BY_REASON: Dict[JoinFailureReason, JoinFailureAttribution] = {
    JoinFailureReason.AWAITING_ADMISSION_REJECTED: JoinFailureAttribution.HOST_ACTION,
    JoinFailureReason.PLATFORM_JOIN_REFUSED: JoinFailureAttribution.SYSTEM_FAULT,
    JoinFailureReason.AWAITING_ADMISSION_TIMEOUT: JoinFailureAttribution.HOST_ACTION,
    JoinFailureReason.AUTH_SESSION_MISSING: JoinFailureAttribution.SYSTEM_FAULT,
    JoinFailureReason.NEVER_REACHED_LOBBY: JoinFailureAttribution.SYSTEM_FAULT,
    JoinFailureReason.NAVIGATION_FAILURE: JoinFailureAttribution.SYSTEM_FAULT,
    JoinFailureReason.UI_LOCALE_MISMATCH: JoinFailureAttribution.SYSTEM_FAULT,
    JoinFailureReason.MEETING_NOT_FOUND: JoinFailureAttribution.USER_ACTION,
    JoinFailureReason.STOPPED_WHILE_JOINING: JoinFailureAttribution.USER_ACTION,
    JoinFailureReason.UNKNOWN: JoinFailureAttribution.UNKNOWN,
}
