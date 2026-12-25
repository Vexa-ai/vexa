"""Each session's one-minute boundaries: from its admission, or the last boundary decided, up to now,
the authority is asked once per minute and each answer is recorded."""
from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional

from vexa_meeting_api.bots.authority.contract import TRANSCRIPTION_PROVIDERS
from vexa_meeting_api.bots.authority.debt import concurrency_when_served, debt_by_boundary, due_minutes
from vexa_meeting_api.bots.authority.decision import ServiceAuthorityDecision
from vexa_meeting_api.bots.authority.errors import (
    ServiceAuthorityNoVerdict,
    ServiceAuthorityUnavailable,
    ServiceAuthorityUnreachable,
)
from vexa_meeting_api.bots.authority.ports import AuthoritySessions, ServiceAuthority
from vexa_meeting_api.bots.authority.request import ServiceAuthorityRequest
from vexa_meeting_api.bots.authority.wire_time import parse_time

logger = logging.getLogger(__name__)

#: This many meetings in a row without an answer mean the authority is down, not that something is
#: wrong with one of them: the rest of the sweep asks no more.
UNREACHABLE_IN_A_ROW = 3


@dataclass
class MinutesDecided:
    """What one sweep did, counted while it goes over the sessions."""

    decisions: int = 0
    faults: int = 0
    debt_settled: int = 0
    debt_open: bool = False
    unreachable: int = 0        # meetings in a row the authority could not be reached for


async def decide_due_minutes(
    repo: AuthoritySessions, authority: ServiceAuthority, observed_at: datetime
) -> MinutesDecided:
    """Every running session, then every ended one that still has debt: its minutes are asked about,
    never added to."""
    done = MinutesDecided()
    running = await repo.list_service_authority_sessions()
    running_ids = {row.get("id") for row in running}
    indebted = [
        row for row in await repo.list_service_authority_debt_sessions() if row.get("id") not in running_ids
    ]
    for row in _asking_order(running, observed_at):
        await _decide_session(repo, authority, row, observed_at, done, live=True)
    for row in _asking_order(indebted, observed_at):
        await _decide_session(repo, authority, row, observed_at, done, live=False)
    return done


async def _decide_session(
    repo: AuthoritySessions,
    authority: ServiceAuthority,
    row: dict[str, Any],
    observed_at: datetime,
    done: MinutesDecided,
    *,
    live: bool,
) -> None:
    """One session's due minutes. A session admitted under another mode is a fault and is left alone:
    the mode is frozen at admission, so turning an authority on, or moving from observe to enforce,
    never reaches back into a session already running."""
    admission = _admission(row)
    if admission is None:
        return
    if admission.get("mode") != authority.mode:
        done.faults += 1
        return
    if not live and _stop_pending(admission):
        # The stop outranks the debt: a later allow would overwrite the intent that the teardown reads.
        # The debt stays open and is asked about once the teardown is confirmed.
        done.debt_open = True
        return
    admitted_at = _admitted_at(row)
    last_boundary = _last_boundary(admission, admitted_at)
    if admitted_at is None or last_boundary is None:
        done.faults += 1
        return
    debt = debt_by_boundary(admission)
    try:
        due = due_minutes(debt, last_boundary, observed_at, live=live)
    except ValueError:
        done.faults += 1
        done.debt_open = True
        return
    if await _decide_minutes(repo, authority, row, admission, admitted_at, due, debt, observed_at, done, live=live):
        done.debt_open = True


async def _decide_minutes(
    repo: AuthoritySessions,
    authority: ServiceAuthority,
    row: dict[str, Any],
    admission: dict[str, Any],
    admitted_at: datetime,
    due: list[datetime],
    debt: dict[str, dict[str, Any]],
    observed_at: datetime,
    done: MinutesDecided,
    *,
    live: bool,
) -> set[str]:
    """Asks for each due minute in order and records the answer, or books the minute as debt; stops at
    the first enforced deny. Returns the boundaries still in debt."""
    open_debt = set(debt)
    unanswered = False
    for boundary in due:
        key = boundary.isoformat()
        request = await _continuation(repo, row, admission, admitted_at, boundary, debt.get(key))
        if request is None:
            done.faults += 1
            break
        decision = None
        if not unanswered and done.unreachable < UNREACHABLE_IN_A_ROW:
            decision = await _ask(authority, request, observed_at, done, live=live)
            unanswered = decision is None
        if decision is None:
            if not live:
                break                    # its minutes are already booked
            if await repo.record_service_authority_debt(meeting_id=row["id"], request=request):
                logger.error(
                    "service_authority_fail_open meeting_id=%s boundary=%s reason=unavailable", row["id"], key
                )
            open_debt.add(key)
            continue
        if await repo.record_service_authority_decision(meeting_id=row["id"], request=request, decision=decision):
            done.decisions += 1
            if key in open_debt:
                open_debt.discard(key)
                done.debt_settled += 1
        if decision.enforced and not decision.allow and live:
            break                        # the stop is recorded; later debt is asked about once it is done
    return open_debt


async def _ask(
    authority: ServiceAuthority,
    request: ServiceAuthorityRequest,
    observed_at: datetime,
    done: MinutesDecided,
    *,
    live: bool,
) -> Optional[ServiceAuthorityDecision]:
    """The decision on one minute. Without a trustworthy one a running session in enforce mode is
    denied, unless the authority is only unreachable or refused the call itself (no decision on the
    customer) and the deployment keeps its bots through that.
    Otherwise None: the minute is booked as debt and the session is not asked about again in this
    sweep. An ended session, and any session in observe mode, gets None."""
    try:
        decision = await authority.decide(request)
    except ServiceAuthorityUnavailable as exc:
        done.faults += 1                 # one per meeting and sweep, not one per minute
        reached = not isinstance(exc, (ServiceAuthorityUnreachable, ServiceAuthorityNoVerdict))
        if live and authority.mode == "enforce" and (reached or not authority.continue_when_unavailable):
            return ServiceAuthorityDecision.unavailable(request, observed_at)
        done.unreachable = 0 if reached else done.unreachable + 1
        return None
    done.unreachable = 0
    return decision


def _asking_order(rows: list[dict[str, Any]], observed_at: datetime) -> list[dict[str, Any]]:
    """The rows in an order that differs from sweep to sweep, so meetings that never get an answer
    cannot keep the same others from being asked."""
    salt = observed_at.isoformat()
    return sorted(rows, key=lambda row: hashlib.sha256(f"{salt}:{row.get('id')}".encode()).digest())


def _admission(row: dict[str, Any]) -> Optional[dict[str, Any]]:
    """``data.service_authority`` of a meeting row, or None when it records no admission."""
    data = row.get("data")
    admission = data.get("service_authority") if isinstance(data, dict) else None
    return admission if isinstance(admission, dict) else None


def _stop_pending(admission: dict[str, Any]) -> bool:
    """The row's last decision is an enforced stop not yet torn down."""
    return (
        admission.get("enforced") is True
        and admission.get("allow") is False
        and admission.get("stop_scope") == "billable_service"
        and admission.get("teardown_confirmed") is not True
    )


def _admitted_at(row: dict[str, Any]) -> Optional[datetime]:
    """When this run's bot itself reported it was in the meeting, by its latest such report; None when
    there is none or it cannot be read. A continued meeting keeps the trail of its earlier runs: only the
    part from this run's last ``joining`` counts, so an earlier run's admission is never this run's."""
    data = row.get("data") if isinstance(row.get("data"), dict) else {}
    transitions = data.get("status_transition")
    if not isinstance(transitions, list):
        return None
    joined = [i for i, item in enumerate(transitions) if isinstance(item, dict) and item.get("to") == "joining"]
    for item in reversed(transitions[joined[-1]:] if joined else transitions):
        if (
            isinstance(item, dict)
            and item.get("to") == "active"
            and item.get("timestamp_source") == "producer"
        ):
            try:
                return parse_time(item.get("timestamp"), "bot admission")
            except ValueError:
                return None
    return None


def _last_boundary(admission: dict[str, Any], admitted_at: Optional[datetime]) -> Optional[datetime]:
    """The last boundary decided, or the admission when there is none yet; None when it cannot be read."""
    last = admission.get("last_boundary_at")
    if not last:
        return admitted_at
    try:
        return parse_time(last, "last service boundary")
    except ValueError:
        return None


async def _continuation(
    repo: AuthoritySessions,
    row: dict[str, Any],
    admission: dict[str, Any],
    admitted_at: datetime,
    boundary: datetime,
    debt_entry: Optional[dict[str, Any]],
) -> Optional[ServiceAuthorityRequest]:
    """The request for one boundary, with the person's bots running now, or running then for a booked
    minute. Its id is ``<service identity>:continue:<boundary>``, so the same boundary is never decided
    twice. None when the admission names no usable identity or provider."""
    service_identity = admission.get("service_identity")
    provider = admission.get("transcription_provider")
    if not isinstance(service_identity, str) or provider not in TRANSCRIPTION_PROVIDERS:
        return None
    active = concurrency_when_served(debt_entry)
    if active is None:
        active = await repo.count_active_bots(user_id=row["user_id"])
    return ServiceAuthorityRequest.continuation(
        user_id=row["user_id"],
        request_id=f"{service_identity}:continue:{boundary.isoformat()}",
        service_identity=service_identity,
        transcription_provider=provider,
        active_concurrency=active,
        admitted_at=admitted_at,
        boundary_at=boundary,
    )
