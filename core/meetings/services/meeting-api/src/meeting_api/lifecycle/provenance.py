"""Privacy-safe service facts derived at the meeting lifecycle boundary."""
from __future__ import annotations

from typing import Any, Dict, Optional


LIFECYCLE_CONTRACT_VERSION = "2026-07-28"
_PROVIDERS = frozenset({"vexa", "customer", "none"})


def _latest_session(transitions: list[dict]) -> list[dict]:
    """Return only the last bot run carried by a continued meeting row."""
    for index in range(len(transitions) - 1, -1, -1):
        if transitions[index].get("to") == "joining":
            return transitions[index:]
    return transitions


def _transition(transitions: list[dict], status: str) -> Optional[dict]:
    for transition in reversed(transitions):
        if transition.get("to") == status:
            return transition
    return None


def _producer_time(transition: Optional[dict]) -> Optional[str]:
    if not transition or transition.get("timestamp_source") != "producer":
        return None
    timestamp = transition.get("timestamp")
    return timestamp if isinstance(timestamp, str) else None


def _segments_captured(data: Dict[str, Any]) -> int:
    try:
        return max(int(data.get("segments_captured") or 0), 0)
    except (TypeError, ValueError):
        return 0


def transcription_outcome_of(provider: Any, data: Dict[str, Any]) -> str:
    """How the transcription of one run ended, from the facts on ``meeting.data``.

    The transcript that exists decides first: a fault the bot reported (``stt_fault``: any STT
    chunk refused, even once), a finalize that did not complete, or holes the bot reported
    (``transcript_gaps``) never turn a run that HAS segments into ``failed``. That run is
    ``partial``: a transcript was delivered, with the fault and gaps kept in ``data`` as detail.
    ``failed`` is only a run with no segments AND a fault; ``no_output`` is no segments and no
    fault (nobody spoke, or nothing was heard). ``partial`` is additive to the 2026-07-28 values:
    readers rate it as ``served`` (founder's decision, 16 Dec 2026).
    """
    if provider == "none":
        return "disabled"
    faulted = bool(data.get("stt_fault") or data.get("transcript_finalize_failed"))
    gaps = data.get("transcript_gaps")
    if _segments_captured(data) > 0:
        if faulted or (isinstance(gaps, list) and len(gaps) > 0):
            return "partial"
        return "served"
    return "failed" if faulted else "no_output"


def build_service_provenance(meeting: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Return facts sufficient to rate delivered service, or ``None`` for legacy custody.

    Provider ownership is frozen at spawn. It is deliberately never reconstructed from a URL,
    token, current user setting, or the old ``transcribe_enabled`` intent flag. A meeting without
    that frozen discriminator predates this contract and remains unresolved downstream.
    """
    data = meeting.get("data") if isinstance(meeting.get("data"), dict) else {}
    provider = data.get("transcription_provider")
    if provider not in _PROVIDERS:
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
        # A mixed-version bot can omit producer time. Receiver time is operationally useful but
        # retry latency makes it unfit for rating, so an admitted legacy session stays unresolved.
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
    ``None`` when the row carries no ``transcript_finalize_failed`` flag (nothing to settle).

    The flag goes, ``segments_captured`` is the durable count, and ``service_provenance`` is
    re-derived from the same facts; the outcome it replaced is kept beside it so nothing is lost.
    """
    if not data.get("transcript_finalize_failed"):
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
