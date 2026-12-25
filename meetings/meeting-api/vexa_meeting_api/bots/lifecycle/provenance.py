"""Privacy-safe facts about the service a meeting received, enough to rate it.

Who provided transcription is frozen at spawn and never worked out afterwards from a URL, a
token or a current setting.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from vexa_meeting_api.bots.lifecycle.transcript_gaps import service_gaps
from vexa_meeting_api.machinery.infra.env_flags import env_flag


LIFECYCLE_CONTRACT_VERSION = "2026-07-28"
PROVIDERS = frozenset({"vexa", "customer", "none"})


def partial_outcome_enabled() -> bool:
    """``VEXA_TRANSCRIPTION_OUTCOME_PARTIAL``: may ``transcription_outcome`` say ``partial``?"""
    return env_flag("VEXA_TRANSCRIPTION_OUTCOME_PARTIAL", default=False)


def transcription_outcome_of(provider: Any, data: Dict[str, Any]) -> str:
    """How the transcription of one run ended, from the facts on ``meeting.data``.

    A run with no segments is ``failed`` when a fault was reported (``stt_fault``, or a finalize that
    did not complete) and ``no_output`` when none was. A run that HAS segments and a fault, or holes
    the bot reported (``transcript_gaps``, but for stretches answered with no text, which the service
    did transcribe), is ``partial`` where the deployment turned that value on
    (``partial_outcome_enabled``): a transcript was delivered, and the fault stays in ``data`` as
    detail. Elsewhere any fault reads ``failed``, whatever was delivered.
    """
    if provider == "none":
        return "disabled"
    faulted = bool(data.get("stt_fault") or data.get("transcript_finalize_failed"))
    if faulted and not partial_outcome_enabled():
        return "failed"
    gaps = service_gaps(data.get("transcript_gaps"))
    if _segments_captured(data) > 0:
        if faulted or (gaps and partial_outcome_enabled()):
            return "partial"
        return "served"
    return "failed" if faulted else "no_output"


def build_service_provenance(meeting: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The facts, or None for a meeting that carries no frozen provider.

    Keys: `bot_admitted_at`, `bot_departed_at`, `bot_outcome` (never_admitted | failed | served),
    `transcription_provider`, `transcription_outcome` (`transcription_outcome_of`),
    `lifecycle_contract_version`. Times are the bot's own: an admitted session without them
    returns None, since the receiver's time includes retry delay.
    """
    data = meeting.get("data") if isinstance(meeting.get("data"), dict) else {}
    provider = data.get("transcription_provider")
    if provider not in PROVIDERS:
        return None

    transitions = data.get("status_transition")
    if not isinstance(transitions, list):
        transitions = []
    transitions = _latest_session(
        [item for item in transitions if isinstance(item, dict)],
    )

    admitted_transition = _transition(transitions, "active")
    admitted_at = _producer_time(admitted_transition)
    terminal_status = meeting.get("status")
    terminal_transition = (
        _transition(transitions, terminal_status)
        if terminal_status in ("completed", "failed")
        else None
    )
    departed_at = _producer_time(terminal_transition)
    if admitted_transition is None:
        bot_outcome = "never_admitted"
        departed_at = None
    elif admitted_at is None or departed_at is None:
        return None
    elif terminal_status == "failed":
        bot_outcome = "failed"
    else:
        bot_outcome = "served"

    transcription_outcome = transcription_outcome_of(provider, data)

    return {
        "bot_admitted_at": admitted_at,
        "bot_departed_at": departed_at,
        "bot_outcome": bot_outcome,
        "transcription_provider": provider,
        "transcription_outcome": transcription_outcome,
        "lifecycle_contract_version": LIFECYCLE_CONTRACT_VERSION,
    }


def settle_finalize_retry_data(
    status: Any, data: Dict[str, Any], segments: int, settled_at: str,
) -> Optional[Dict[str, Any]]:
    """The ``meeting.data`` after a later flush made a failed finalize's transcript durable, or
    ``None`` when there is nothing to settle: the row carries no ``transcript_finalize_failed``, or
    the deployment does not report partial outcomes.

    The flag goes, ``segments_captured`` is the durable count, and ``service_provenance`` is
    re-derived from the same facts; the outcome it replaced is kept beside it so nothing is lost.
    """
    if not data.get("transcript_finalize_failed") or not partial_outcome_enabled():
        return None
    out = dict(data)
    out.pop("transcript_finalize_failed", None)
    out["transcript_finalize_retried_at"] = settled_at
    out["segments_captured"] = max(int(segments), 0)
    previous = out.get("service_provenance")
    if isinstance(previous, dict):
        rebuilt = build_service_provenance({"status": status, "data": out})
        if rebuilt is not None:
            if rebuilt.get("transcription_outcome") != previous.get("transcription_outcome"):
                rebuilt["transcription_outcome_was"] = previous.get("transcription_outcome")
            out["service_provenance"] = rebuilt
    return out


def _latest_session(transitions: list[dict]) -> list[dict]:
    """Only the last bot run of a meeting row that was continued."""
    for index in range(len(transitions) - 1, -1, -1):
        if transitions[index].get("to") == "joining":
            return transitions[index:]
    return transitions


def _transition(transitions: list[dict], status: str) -> Optional[dict]:
    """The transition into `status`, or None."""
    for transition in reversed(transitions):
        if transition.get("to") == status:
            return transition
    return None


def _producer_time(transition: Optional[dict]) -> Optional[str]:
    """The time the bot itself stamped on the transition, or None."""
    if not transition or transition.get("timestamp_source") != "producer":
        return None
    timestamp = transition.get("timestamp")
    return timestamp if isinstance(timestamp, str) else None


def _segments_captured(data: Dict[str, Any]) -> int:
    try:
        return max(int(data.get("segments_captured") or 0), 0)
    except (TypeError, ValueError):
        return 0
