"""From the signals a producer holds to a typed reason and its owner.

Total: every input is optional and an unusable one yields `UNKNOWN`, never an exception.
"""
from __future__ import annotations

from typing import Any, Optional

from vexa_meeting_api.bots.lifecycle.join_evidence.reasons import (
    ATTRIBUTION_BY_REASON, JoinFailureAttribution, JoinFailureReason, REASON_BY_COMPLETION_REASON,
)

#: The longest message kept. A longer one is cut with an ellipsis, never dropped.
DETAIL_MAX_CHARS = 500
#: A waiting-room stay this share of its budget or more is read as the budget running out: the bot's own
#: poll and its last callback end a little before the deadline.
LOBBY_EXPIRY_FRACTION = 0.9

# Words in the producer's message, matched lower-case. Each tuple moves a reason or an owner.

#: The platform blocks automated joins, takes no anonymous guests, or shows an error page: no host decided that.
PLATFORM_POLICY_MARKERS = (
    "zoom_requires_rtms",
    "zoom_app_only",
    "blocks automated browser joins",
    "recaptcha",
    "captcha",
    "bot detection",
    "bot-detection",
    "google_meet_error_page",
    "unusual traffic",
    "teams_anonymous_join_refused",
)
#: Of those, Zoom refusing the bot itself: its anti-bot wall, or a meeting only its own app may enter.
ZOOM_REFUSED_MARKERS = ("zoom_requires_rtms", "zoom_app_only")
#: The meeting asks for something the caller's launch did not give (a Zoom passcode), or does not take what it gave
#: (a Jitsi room password): no host decided that.
USER_ACTION_MARKERS = ("passcode_required", "password_wrong")
#: The bot could not read the platform's state at all: the host never got the chance to decline.
ADMISSION_FLOW_FAULT_MARKERS = (
    "no meeting indicators found",
    "could not determine",
    "selector",
    "waiting for selector",
    "no admission signal",
)
#: The browser never got to the meeting page. `control_plane_unreachable`: the bot could not reach this
#: service at its start, so it never tried.
NAVIGATION_MARKERS = (
    "net::err",
    "err_name_not_resolved",
    "err_connection",
    "target closed",
    "target page, context or browser has been closed",
    "page closed",
    "navigating to",
    "navigation failed",
    "teams_auth_redirect",
    "teams_off_meeting_origin",
    "cannot infer platform",
    "unsupported platform",
    "control_plane_unreachable",
)
#: The platform's own failed join (Teams' "Connection failed", Zoom's "Joining Meeting Timeout or Browser restriction"):
#: nobody refused, and what failed is not known. Nor is it when Zoom's page stayed covered by a window the bot does not know.
PLATFORM_JOIN_FAILED_MARKERS = ("teams_join_failed", "zoom_join_failed", "zoom_page_covered")
#: What the bot reports for a join that ended on a page not in English.
UI_LOCALE_MISMATCH_MARKER = "ui_locale_mismatch"


def classify_join_failure(
    *,
    completion_reason: Optional[str] = None,
    stage: Optional[str] = None,
    reached_lobby: Optional[bool] = None,
    time_in_lobby_ms: Optional[int] = None,
    lobby_budget_ms: Optional[int] = None,
    detail: Optional[str] = None,
) -> JoinFailureReason:
    """The typed reason, from the strongest evidence first.

    1. a completion reason that names the cause; 2. a navigation or locale marker in the
    message; 3. a waiting-room stay close to its budget; 4. the stage the bot was in.
    """
    try:
        named = REASON_BY_COMPLETION_REASON.get(completion_reason or "")
        if named is not None:
            return who_refused(named, detail)

        detail_text = clean_detail(detail)
        if _looks_like_navigation_failure(detail_text):
            return JoinFailureReason.NAVIGATION_FAILURE
        if detail_text and UI_LOCALE_MISMATCH_MARKER in detail_text.lower():
            return JoinFailureReason.UI_LOCALE_MISMATCH
        if detail_text and any(marker in detail_text.lower() for marker in PLATFORM_JOIN_FAILED_MARKERS):
            return JoinFailureReason.UNKNOWN

        in_lobby = bool(reached_lobby) or stage == "awaiting_admission"
        if in_lobby:
            lobby_ms = positive_int(time_in_lobby_ms)
            budget_ms = positive_int(lobby_budget_ms)
            if lobby_ms is not None and budget_ms:
                if lobby_ms >= budget_ms * LOBBY_EXPIRY_FRACTION:
                    return JoinFailureReason.AWAITING_ADMISSION_TIMEOUT
                # Out well inside the budget with no denial named: the platform ended the wait.
                return JoinFailureReason.AWAITING_ADMISSION_REJECTED
            # No timing, as from a sweep: a denial would have come as its own reason, so the wait ran out.
            return JoinFailureReason.AWAITING_ADMISSION_TIMEOUT

        if stage == "joining" or reached_lobby is False:
            return JoinFailureReason.NEVER_REACHED_LOBBY

        return JoinFailureReason.UNKNOWN
    except Exception:  # noqa: BLE001 — classification must never raise into the join path
        return JoinFailureReason.UNKNOWN


def who_refused(reason: JoinFailureReason, detail: Any) -> JoinFailureReason:
    """A rejection whose message says Zoom itself refused is the platform's. An older bot names it as the host's."""
    text = (clean_detail(detail) or "").lower()
    if reason is JoinFailureReason.AWAITING_ADMISSION_REJECTED and any(m in text for m in ZOOM_REFUSED_MARKERS):
        return JoinFailureReason.PLATFORM_JOIN_REFUSED
    return reason


def attribute_join_failure(
    reason: JoinFailureReason, *, detail: Optional[str] = None
) -> JoinFailureAttribution:
    """The owner of the failure: the reason's default, moved only on evidence in the message.

    A platform that blocks automated joins is `exogenous_platform`; an admission flow the bot
    could not read is `system_fault`, not the host's.
    """
    try:
        base = ATTRIBUTION_BY_REASON.get(reason, JoinFailureAttribution.UNKNOWN)
        text = (clean_detail(detail) or "").lower()
        if not text:
            return base
        if reason is JoinFailureReason.AWAITING_ADMISSION_REJECTED and any(
            marker in text for marker in PLATFORM_POLICY_MARKERS
        ):
            return JoinFailureAttribution.EXOGENOUS_PLATFORM
        if reason is JoinFailureReason.PLATFORM_JOIN_REFUSED and any(
            marker in text for marker in ZOOM_REFUSED_MARKERS
        ):
            return JoinFailureAttribution.EXOGENOUS_PLATFORM
        if reason is JoinFailureReason.AWAITING_ADMISSION_REJECTED and any(
            marker in text for marker in USER_ACTION_MARKERS
        ):
            return JoinFailureAttribution.USER_ACTION
        if reason is JoinFailureReason.AWAITING_ADMISSION_TIMEOUT and any(
            marker in text for marker in ADMISSION_FLOW_FAULT_MARKERS
        ):
            return JoinFailureAttribution.SYSTEM_FAULT
        return base
    except Exception:  # noqa: BLE001 — attribution must never raise into the join path
        return JoinFailureAttribution.UNKNOWN


def clean_detail(detail: Any) -> Optional[str]:
    """The producer's message, trimmed and cut to `DETAIL_MAX_CHARS`; None for a blank or a non-string."""
    if not isinstance(detail, str):
        return None
    text = detail.strip()
    if not text:
        return None
    if len(text) <= DETAIL_MAX_CHARS:
        return text
    return text[: DETAIL_MAX_CHARS - 1] + "…"


def positive_int(value: Any) -> Optional[int]:
    """A millisecond count of zero or more, or None. A boolean is not a duration."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        ms = int(value)
    except (TypeError, ValueError):
        return None
    return ms if ms >= 0 else None


def _looks_like_navigation_failure(detail: Optional[str]) -> bool:
    if not detail:
        return False
    lowered = detail.lower()
    return any(marker in lowered for marker in NAVIGATION_MARKERS)
