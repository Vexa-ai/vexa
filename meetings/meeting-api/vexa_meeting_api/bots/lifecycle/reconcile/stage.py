"""Which end a meeting gets for the stage its bot was lost in.

A bot that never reached ``active`` (``PRE_ACTIVE_STATUSES``) failed; one that did is completed.
Every sweep reads the stages from here, and whether the end it sent was stored.
"""
from __future__ import annotations

from typing import Any, Optional

from vexa_meeting_api.bots.lifecycle.status import dominant_completion_reason
from vexa_meeting_api.meeting.tables.statuses import PRE_ACTIVE_STATUSES

#: The bot was in the meeting: it ends as ``completed``. The stop route writes ``stopping`` only over a
#: status in which the bot had joined; a stop before that leaves the earlier status in place.
WAS_ACTIVE_STATUSES = frozenset({"stopping", "active"})

#: Ended only on the runtime's word that the workload is gone. A quiet row proves nothing here: a silent
#: room writes no segments, and a bot in a waiting room reports once and then waits out its whole budget.
LIVENESS_GATED = PRE_ACTIVE_STATUSES | {"active"}


def pre_active_completion_reason(status: Optional[str], stop_requested: bool = False) -> str:
    """``stopped`` for a user's stop, ``awaiting_admission_timeout`` in the waiting room, else ``join_failure``.

    ``needs_help`` is not a wait for admission and never earns the timeout. ``stopped`` is permanent in
    ``retry.py``, so a cancelled bot is not sent again; the other two may be retried."""
    return dominant_completion_reason(
        "awaiting_admission_timeout" if status == "awaiting_admission" else "join_failure",
        stop_requested=stop_requested,
    )


def failed_event(
    *,
    session_uid: str,
    status: str,
    stop_requested: bool,
    reason: str,
    source: str = "reconcile",
) -> dict:
    """The lifecycle.v1 ``failed`` event for a bot lost at ``status`` before it was in the meeting."""
    completion_reason = pre_active_completion_reason(status, stop_requested)
    event: dict = {
        "connection_id": session_uid,
        "status": "failed",
        "completion_reason": completion_reason,
        "reason": reason,
    }
    evidence = reconcile_join_evidence(
        status=status, completion_reason=completion_reason, detail=reason, source=source,
    )
    if evidence is not None:
        event["join_evidence"] = evidence
    return event


def reconcile_join_evidence(
    *,
    status: Optional[str],
    completion_reason: Optional[str],
    detail: Optional[str],
    source: str = "reconcile",
) -> Optional[dict]:
    """The join evidence a sweep can give: stage and reason, no timings, and ``source`` that says so.

    A sweep never saw the platform, so a timing it did not measure is absent, not zero. For ``needs_help``
    it gives none: the row does not say whether the bot asked from the waiting room or before it, and the
    record's own trail does (``sink.capture_join_evidence``). A fault here gives none as well: evidence
    never holds up the end it describes."""
    if status == "needs_help":
        return None
    try:
        from vexa_meeting_api.bots.lifecycle.join_evidence.evidence import build_join_evidence, classify_join_failure

        reason = classify_join_failure(
            completion_reason=completion_reason,
            stage=status,
            reached_lobby=status == "awaiting_admission",
            detail=detail,
        )
        return build_join_evidence(reason=reason, stage=status, source=source, detail=detail)
    except Exception:  # noqa: BLE001
        return None


def not_stored(status: Any) -> bool:
    """The lifecycle entry answered that the end could not be stored now (a 5xx): the row is as it was,
    and the next sweep ends it."""
    return isinstance(status, int) and status >= 500
