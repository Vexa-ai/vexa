"""In ``observe`` mode the authority stops nothing: a minute it cannot decide is booked as debt and asked
about again, the bot keeps running, a meeting is asked about once per sweep, and an authority that
cannot be reached still trips the three-in-a-row brake."""
from __future__ import annotations

from datetime import timedelta

import pytest

from vexa_meeting_api.bots.authority import (
    ServiceAuthorityUnavailable,
    ServiceAuthorityUnreachable,
    run_service_authority_sweep,
)
from vexa_meeting_api.bots.authority.tests.test_authority import (
    ADMITTED_AT,
    RecordingAuthority,
    _active,
    _spawn,
)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("fault", "continue_when_unavailable"),
    [
        (ServiceAuthorityUnavailable("fixture bad answer"), True),
        (ServiceAuthorityUnreachable("fixture outage"), False),
    ],
)
async def test_observe_mode_undecided_minutes_stop_nothing_and_stay_debt(fault, continue_when_unavailable) -> None:
    authority = RecordingAuthority(
        mode="observe", continuation=fault, continue_when_unavailable=continue_when_unavailable,
    )
    repo, runtime, row = await _active(authority)
    row["data"]["service_authority"]["mode"] = "observe"
    authority.requests.clear()

    observed = await run_service_authority_sweep(
        repo, runtime, authority, now=ADMITTED_AT + timedelta(minutes=3, seconds=1),
    )

    persisted = row["data"]["service_authority"]
    assert len([r for r in authority.requests if r.action == "continue"]) == 1
    assert observed.faults == 1
    assert observed.decisions == 0
    assert persisted.get("last_boundary_at") is None
    assert [d["boundary"] for d in persisted["debt_boundaries"]] == [
        (ADMITTED_AT + timedelta(minutes=m)).isoformat() for m in (1, 2, 3)
    ]
    assert observed.teardowns_confirmed == 0
    assert row["status"] == "active"
    assert not row["data"].get("stop_requested")
    assert runtime.deleted == []


@pytest.mark.asyncio
async def test_observe_mode_unreachable_authority_trips_the_brake() -> None:
    authority = RecordingAuthority(
        mode="observe", continuation=ServiceAuthorityUnreachable("fixture outage"),
    )
    repo, runtime, first = await _active(authority)
    rows = [first]
    for n in range(3):
        _repo, _runtime, meeting = await _spawn(
            authority, repo=repo, runtime=runtime, native_meeting_id=f"authority-fixture-{n}",
        )
        row = repo._meetings[meeting["id"]]
        row["status"] = "active"
        row["data"]["status_transition"] = list(first["data"]["status_transition"])
        rows.append(row)
    for row in rows:
        row["data"]["service_authority"]["mode"] = "observe"
    authority.requests.clear()

    await run_service_authority_sweep(
        repo, runtime, authority, now=ADMITTED_AT + timedelta(minutes=1, seconds=1),
    )

    asked = [r for r in authority.requests if r.action == "continue"]
    assert len(asked) == 3
    assert all(row["status"] == "active" for row in rows)
    assert runtime.deleted == []
