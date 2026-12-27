"""The `join_evidence` block stored on a failed meeting's data.

The bot classifies at the source, since only it holds the platform's signal and the stage
timings. A payload's shape is never trusted: what cannot be read is dropped.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Mapping, Optional

from vexa_meeting_api.bots.lifecycle.join_evidence.classify import (
    attribute_join_failure, classify_join_failure, clean_detail, positive_int, who_refused,
)
from vexa_meeting_api.bots.lifecycle.join_evidence.platform_response import clean_platform_response
from vexa_meeting_api.bots.lifecycle.join_evidence.reasons import JoinFailureAttribution, JoinFailureReason

# The only shapes of a node name and a screenshot key that are stored.
#: A Kubernetes node name (DNS-1123 subdomain).
NODE_NAME = re.compile(r"^(?=.{1,253}$)[a-z0-9]([-a-z0-9]*[a-z0-9])?(\.[a-z0-9]([-a-z0-9]*[a-z0-9])?)*$")
#: What `POST /internal/join-evidence/screenshot` answers: join-evidence/<meeting id>/<session uid>.png
SCREENSHOT_KEY = re.compile(r"^join-evidence/[0-9]+/[A-Za-z0-9_-]{1,128}\.png$")


def evidence_from_event(
    event: Mapping[str, Any],
    *,
    stage: Optional[str] = None,
    reached_lobby: Optional[bool] = None,
    reason_text: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """The evidence for one `failed` lifecycle.v1 event.

    The producer's own block when it sent a usable one; otherwise derived from the event, so
    a sweep's end and an older bot's end carry evidence too.
    """
    try:
        supplied = normalize_evidence(event.get("join_evidence"), default_stage=stage)
        if supplied is not None:
            return supplied
        detail = reason_text if reason_text is not None else event.get("reason")
        reason = classify_join_failure(
            completion_reason=event.get("completion_reason"),
            stage=stage,
            reached_lobby=reached_lobby,
            detail=detail,
        )
        return build_join_evidence(reason=reason, stage=stage, source="derived", detail=detail)
    except Exception:  # noqa: BLE001 — evidence capture is fail-open by contract
        return None


def normalize_evidence(raw: Any, *, default_stage: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """A producer's block in the stored shape, or None when nothing in it can be used.

    An unknown reason becomes `unknown` with its word kept in `detail`: a newer bot may name one. An
    unknown attribution is left out and worked out from the reason. A value of the wrong type is left out.
    """
    try:
        if not isinstance(raw, Mapping):
            return None
        raw_reason = raw.get("reason")
        detail = raw.get("detail")
        try:
            reason = JoinFailureReason(raw_reason)
        except ValueError:
            reason = JoinFailureReason.UNKNOWN
            if isinstance(raw_reason, str) and raw_reason.strip():
                detail = f"{raw_reason.strip()}: {detail}" if isinstance(detail, str) else raw_reason.strip()
        reason = who_refused(reason, detail)
        try:
            attribution: Optional[JoinFailureAttribution] = JoinFailureAttribution(raw.get("attribution"))
        except ValueError:
            attribution = None
        timings = raw.get("timings") if isinstance(raw.get("timings"), Mapping) else {}
        stage = raw.get("stage") if isinstance(raw.get("stage"), str) and raw.get("stage") else default_stage
        source = raw.get("source") if isinstance(raw.get("source"), str) and raw.get("source") else "bot"
        return build_join_evidence(
            reason=reason,
            attribution=attribution,
            stage=stage,
            source=source,
            detail=detail,
            time_to_lobby_ms=timings.get("time_to_lobby_ms"),
            time_in_lobby_ms=timings.get("time_in_lobby_ms"),
            total_ms=timings.get("total_ms"),
            lobby_budget_ms=raw.get("lobby_budget_ms"),
            node=raw.get("node"),
            screenshot_key=raw.get("screenshot_key"),
            platform_response=raw.get("platform_response"),
        )
    except Exception:  # noqa: BLE001 — a malformed payload degrades the evidence, nothing else
        return None


def build_join_evidence(
    *,
    reason: JoinFailureReason,
    attribution: Optional[JoinFailureAttribution] = None,
    stage: Optional[str] = None,
    source: str = "derived",
    detail: Optional[str] = None,
    time_to_lobby_ms: Optional[int] = None,
    time_in_lobby_ms: Optional[int] = None,
    total_ms: Optional[int] = None,
    lobby_budget_ms: Optional[int] = None,
    node: Optional[str] = None,
    screenshot_key: Optional[str] = None,
    platform_response: Any = None,
) -> Dict[str, Any]:
    """Assemble the block. Only what is known is written: an unmeasured timing is absent, never zero.

    `source` names who decided: `bot`, `reconcile`, `runtime_destroy` or `derived`.
    """
    if attribution is None:
        attribution = attribute_join_failure(reason, detail=detail)
    evidence: Dict[str, Any] = {
        "reason": reason.value,
        "attribution": attribution.value,
        "source": source,
    }
    if stage:
        evidence["stage"] = stage
    detail_text = clean_detail(detail)
    if detail_text:
        evidence["detail"] = detail_text
    timings: Dict[str, int] = {}
    for key, value in (
        ("time_to_lobby_ms", time_to_lobby_ms),
        ("time_in_lobby_ms", time_in_lobby_ms),
        ("total_ms", total_ms),
    ):
        ms = positive_int(value)
        if ms is not None:
            timings[key] = ms
    if timings:
        evidence["timings"] = timings
    budget = positive_int(lobby_budget_ms)
    if budget is not None:
        evidence["lobby_budget_ms"] = budget
    if isinstance(node, str) and NODE_NAME.match(node):
        evidence["node"] = node
    if isinstance(screenshot_key, str) and SCREENSHOT_KEY.match(screenshot_key):
        evidence["screenshot_key"] = screenshot_key
    answered = clean_platform_response(platform_response)
    if answered:
        evidence["platform_response"] = answered
    return evidence
