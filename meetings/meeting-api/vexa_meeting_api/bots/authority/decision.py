"""The authority's answer: allow or deny, bound to the request that asked, fresh, and for a denied
continuation the scope of what must stop."""
from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Mapping, Optional

from vexa_meeting_api.bots.authority.billing_treatment import clean_billing_treatment
from vexa_meeting_api.bots.authority.caller_words import caller_fields, clean_action_url, clean_message
from vexa_meeting_api.bots.authority.contract import (
    AUTHORITY_VERSION,
    BILLING_TREATMENTS,
    BillingTreatment,
    StopScope,
)
from vexa_meeting_api.bots.authority.request import ServiceAuthorityRequest
from vexa_meeting_api.bots.authority.wire_time import parse_time, utc, wire_time

_log = logging.getLogger("meeting_api.service_authority.models")

# Every key this service reads off a decision. A key outside it is ignored, not refused.
OPTIONAL_KEYS = frozenset({"stop_scope", "message", "action_url", "billing_treatment"})
REQUIRED_KEYS = frozenset({
    "authority_version", "decision_id", "request_id", "service_identity", "allow", "reason", "decided_at",
})
DECISION_KEYS = REQUIRED_KEYS | OPTIONAL_KEYS

# reasons of the decisions this service writes itself
REASON_UNCONFIGURED = "unconfigured"
REASON_UNAVAILABLE = "service_authority_unavailable"


@dataclass(frozen=True)
class ServiceAuthorityDecision:
    authority_version: str
    decision_id: str
    request_id: str
    service_identity: str
    allow: bool
    reason: str
    decided_at: datetime
    stop_scope: Optional[StopScope] = None
    enforced: bool = True
    # The deciding service's own words, cleaned and carried, never interpreted here.
    message: Optional[str] = None
    action_url: Optional[str] = None
    billing_treatment: Optional[BillingTreatment] = None

    def __post_init__(self) -> None:
        """Raises ValueError for a decision the contract does not allow: an allowed one carries no stop
        scope, and only an allowed one carries a billing treatment."""
        if self.authority_version != AUTHORITY_VERSION:
            raise ValueError("unsupported service-authority response version")
        identity_fields = (
            self.decision_id,
            self.request_id,
            self.service_identity,
            self.reason,
        )
        if any(
            not isinstance(value, str) or not value.strip()
            for value in identity_fields
        ):
            raise ValueError("service-authority decision identity is incomplete")
        if not isinstance(self.allow, bool):
            raise ValueError("service-authority allow must be boolean")
        if self.stop_scope not in (None, "billable_service"):
            raise ValueError("unsupported service-authority stop scope")
        if self.allow and self.stop_scope is not None:
            raise ValueError("an allowed decision cannot carry a stop scope")
        if self.billing_treatment is not None and (
            not self.allow
            or not isinstance(self.billing_treatment, str)
            or self.billing_treatment not in BILLING_TREATMENTS
        ):
            raise ValueError(
                "service-authority billing_treatment must be a known treatment "
                "on an allowed decision"
            )
        for field_name in ("message", "action_url"):
            value = getattr(self, field_name)
            if value is not None and not isinstance(value, str):
                raise ValueError(
                    f"service-authority {field_name} must be a string when present"
                )
        utc(self.decided_at)

    @classmethod
    def from_wire(
        cls,
        value: Any,
        *,
        request: ServiceAuthorityRequest,
        now: datetime,
        max_age_seconds: float,
        enforced: bool = True,
        strict: bool = False,
    ) -> "ServiceAuthorityDecision":
        """One wire decision, checked. Unknown keys are ignored and every known key is validated: the two
        services deploy separately, and ignoring a field costs that field while refusing the response
        costs the customer the service. ``strict=True`` refuses unknown keys and is for the contract
        test only. Raises ValueError when it is incomplete, stale, or bound to another request."""
        fields = _known_fields(value, strict=strict)
        decision = cls(
            decided_at=_in_time(fields["decided_at"], request, now, max_age_seconds),
            authority_version=fields["authority_version"],
            decision_id=fields["decision_id"],
            request_id=fields["request_id"],
            service_identity=fields["service_identity"],
            allow=fields["allow"],
            reason=fields["reason"],
            stop_scope=fields.get("stop_scope"),
            enforced=enforced,
            message=clean_message(fields.get("message")),
            action_url=clean_action_url(fields.get("action_url")),
            billing_treatment=clean_billing_treatment(
                fields.get("billing_treatment"), allow=fields.get("allow")
            ),
        )
        _answers(decision, request)
        return decision

    @classmethod
    def unconfigured(cls, request: ServiceAuthorityRequest, now: datetime) -> "ServiceAuthorityDecision":
        """The allow a deployment with no authority gives itself; not enforced."""
        return cls._own(request, now, "unconfigured", allow=True, reason=REASON_UNCONFIGURED, enforced=False)

    @classmethod
    def unavailable(cls, request: ServiceAuthorityRequest, now: datetime) -> "ServiceAuthorityDecision":
        """The deny written when no trustworthy decision on a continuation can be had, so billable
        service stops."""
        return cls._own(
            request, now, "unavailable", allow=False, reason=REASON_UNAVAILABLE, stop_scope="billable_service"
        )

    @classmethod
    def _own(cls, request: ServiceAuthorityRequest, now: datetime, kind: str, **fields: Any) -> "ServiceAuthorityDecision":
        """A decision this service writes itself; the same request always gives the same id."""
        digest = hashlib.sha256(request.to_json_bytes()).hexdigest()
        return cls(
            authority_version=AUTHORITY_VERSION,
            decision_id=f"service-authority:{kind}:{digest}",
            request_id=request.request_id,
            service_identity=request.service_identity,
            decided_at=now,
            **fields,
        )

    def caller_fields(self) -> dict[str, Any]:
        """The message and action URL that are present."""
        return caller_fields(self.message, self.action_url)

    def to_record(self) -> dict[str, Any]:
        """The decision as it is merged into the meeting's metadata; absent caller fields left out, so
        that a message never sent is not mistaken for one that was blanked."""
        return {
            **self.caller_fields(),
            "authority_version": self.authority_version,
            "decision_id": self.decision_id,
            "request_id": self.request_id,
            "service_identity": self.service_identity,
            "allow": self.allow,
            "reason": self.reason,
            "decided_at": wire_time(self.decided_at),
            "stop_scope": self.stop_scope,
            "enforced": self.enforced,
        }


def _known_fields(value: Any, *, strict: bool) -> Mapping:
    """The decision's fields. Raises when it is not an object or a required key is missing."""
    if not isinstance(value, Mapping):
        raise ValueError("service-authority response must be an object")
    unknown = set(value) - DECISION_KEYS
    if unknown and strict:
        raise ValueError("service-authority response contains unknown fields")
    if unknown:
        _log.debug(
            "service-authority response carried unknown field(s) %s — ignored; "
            "this meeting-api is older than the deciding service",
            ",".join(sorted(unknown)),
        )
    if any(key not in value for key in REQUIRED_KEYS):
        raise ValueError("service-authority response is incomplete")
    return value


def _in_time(decided_at: Any, request: ServiceAuthorityRequest, now: datetime, max_age_seconds: float) -> datetime:
    """``decided_at`` parsed. An admission is decided now. A continuation is decided once per minute, and the
    authority repeats that decision when it is asked again, so it counts from the start of its minute on. Raises
    when the time is more than ``max_age_seconds`` before that, or after ``now``."""
    parsed = parse_time(decided_at, "decided_at")
    allowed = timedelta(seconds=max_age_seconds)
    since = min(utc(request.boundary_at), utc(now)) if request.boundary_at is not None else utc(now)
    if not since - allowed <= parsed <= utc(now) + allowed:
        raise ValueError("service-authority response is stale")
    return parsed


def _answers(decision: ServiceAuthorityDecision, request: ServiceAuthorityRequest) -> None:
    """Raises unless the decision is bound to this request, an admission carries no stop scope, and a
    denied continuation stops billable service."""
    if (
        decision.request_id != request.request_id
        or decision.service_identity != request.service_identity
    ):
        raise ValueError("service-authority response is bound to another request")
    if request.action in ("admit", "probe") and decision.stop_scope is not None:
        raise ValueError("an admission decision cannot carry a stop scope")
    if (
        request.action == "continue"
        and not decision.allow
        and decision.stop_scope != "billable_service"
    ):
        raise ValueError("a denied continuation must stop billable service")
