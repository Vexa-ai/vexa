"""With ``continuation_on_unavailable: continue`` (the default) an authority outage never cuts an admitted bot (#1923).

Only an authority that cannot be reached counts as an outage; an answer that cannot be trusted stops
the bot. Debt minutes are booked without moving the boundary, an outage costs a few calls per tick,
one meeting that never gets an answer holds up no other, recovery settles each debt minute exactly once, a
catch-up deny still stops the bot, and the debt of a meeting that stopped or
ended first is still replayed (never over a pending stop).
"""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from vexa_meeting_api.bots.spawn.ports import WorkloadUnknown
from vexa_meeting_api.bots.authority import (
    HttpServiceAuthority,
    ServiceAuthorityConfig,
    ServiceAuthorityUnreachable,
    build_service_authority_from_env,
    run_service_authority_sweep,
)

from vexa_meeting_api.bots.authority.tests.test_authority import (
    ADMITTED_AT,
    RecordingAuthority,
    _active,
    _decision,
    _spawn,
)


def _minute(n: int):
    return ADMITTED_AT + timedelta(minutes=n)


def _continue_requests(authority):
    return [r for r in authority.requests if r.action == "continue"]


@pytest.mark.asyncio
async def test_outage_costs_one_authority_call_per_meeting_and_tick() -> None:
    # Two live meetings, three due minutes each, authority down: the
    # sweep asks once about each and books every minute as debt.
    authority = RecordingAuthority(
        continuation=ServiceAuthorityUnreachable("fixture outage"),
        continue_when_unavailable=True,
    )
    repo, runtime, first = await _active(authority)
    _repo2, _runtime2, second_meeting = await _spawn(
        authority, repo=repo, runtime=runtime,
        native_meeting_id="authority-fixture-second",
    )
    second = repo._meetings[second_meeting["id"]]
    second["status"] = "active"
    second["data"]["status_transition"] = list(first["data"]["status_transition"])
    authority.requests.clear()

    observed = await run_service_authority_sweep(
        repo, runtime, authority, now=_minute(3) + timedelta(seconds=1),
    )

    assert len(_continue_requests(authority)) == 2
    assert observed.decisions == 0
    assert observed.debt_open is True
    for row in (first, second):
        debt = row["data"]["service_authority"]["debt_boundaries"]
        assert [d["boundary"] for d in debt] == [
            _minute(m).isoformat() for m in (1, 2, 3)
        ]
        assert row["data"]["service_authority"].get("last_boundary_at") is None
        assert row["status"] == "active"
    assert runtime.deleted == []

    # The next tick, still down, asks once more about each and books only the new minute.
    again = await run_service_authority_sweep(
        repo, runtime, authority, now=_minute(4) + timedelta(seconds=1),
    )
    assert len(_continue_requests(authority)) == 4
    assert again.decisions == 0
    assert len(first["data"]["service_authority"]["debt_boundaries"]) == 4


@pytest.mark.asyncio
async def test_recovery_settles_each_debt_minute_once() -> None:
    # After three debt minutes the authority answers again. The sweep
    # replays b1..b3 with the same request_ids and the stored concurrency,
    # each debt entry is settled exactly once, and the boundary catches up.
    authority = RecordingAuthority(
        continuation=ServiceAuthorityUnreachable("fixture outage"),
        continue_when_unavailable=True,
    )
    repo, runtime, row = await _active(authority)
    for minute in (1, 2, 3):
        await run_service_authority_sweep(
            repo, runtime, authority, now=_minute(minute) + timedelta(seconds=1),
        )
    debt_before = list(row["data"]["service_authority"]["debt_boundaries"])
    assert len(debt_before) == 3
    outage_request_ids = [d["request_id"] for d in debt_before]
    # Concurrency changes during the outage; replay must use the stored value.
    _r, _rt, other = await _spawn(
        authority, repo=repo, runtime=runtime,
        native_meeting_id="authority-fixture-other",
    )
    repo._meetings[other["id"]]["status"] = "active"
    repo._meetings[other["id"]]["data"]["service_authority"]["mode"] = "unconfigured"
    authority.requests.clear()

    authority.continuation = _decision(allow=True, action="continue")
    recovered = await run_service_authority_sweep(
        repo, runtime, authority, now=_minute(4) + timedelta(seconds=1),
    )
    replay = await run_service_authority_sweep(
        repo, runtime, authority, now=_minute(4) + timedelta(seconds=20),
    )
    # A fresh authority instance plus a repeated sweep (a restart) sends none.
    fresh = RecordingAuthority()
    restarted = await run_service_authority_sweep(
        repo, runtime, fresh, now=_minute(4) + timedelta(seconds=40),
    )

    replayed = _continue_requests(authority)
    assert [r.request_id for r in replayed][:3] == outage_request_ids
    assert [r.active_concurrency for r in replayed] == [
        d["active_concurrency"] for d in debt_before
    ] + [replayed[3].active_concurrency]
    assert replayed[3].active_concurrency == 2
    assert recovered.decisions == 4
    assert recovered.debt_settled_count == 3
    assert recovered.debt_open is False
    assert replay.decisions == 0
    assert replay.debt_settled_count == 0
    assert _continue_requests(fresh) == []
    assert restarted.decisions == 0
    assert restarted.debt_settled_count == 0
    assert restarted.debt_open is False
    persisted = row["data"]["service_authority"]
    assert persisted["debt_boundaries"] == []
    assert persisted["debt_open"] is False
    assert persisted["debt_settled_count"] == 3
    assert persisted["last_boundary_at"] == _minute(4).isoformat()
    assert row["status"] == "active"
    assert runtime.deleted == []


class ScriptedAuthority(RecordingAuthority):
    """Answers each continuation minute from a per-boundary script."""

    def __init__(self, script, **kwargs) -> None:
        super().__init__(**kwargs)
        self.script = script

    async def decide(self, request):
        if request.action == "continue" and request.boundary_at in self.script:
            self.continuation = self.script[request.boundary_at]
        return await super().decide(request)


@pytest.mark.asyncio
async def test_catch_up_deny_after_outage_stops_live_bot() -> None:
    # Three debt minutes. On recovery the authority allows b1 and denies
    # b2: b1 is settled, b2 is recorded as the stop, the bot is torn down and
    # b3 stays in debt with debt_open on the row. The bot did run through b3,
    # so b3 is still replayed and settled on the next tick, without a second
    # teardown.
    authority = ScriptedAuthority(
        {}, continuation=ServiceAuthorityUnreachable("fixture outage"),
        continue_when_unavailable=True,
    )
    repo, runtime, row = await _active(authority)
    for minute in (1, 2, 3):
        await run_service_authority_sweep(
            repo, runtime, authority, now=_minute(minute) + timedelta(seconds=1),
        )
    assert runtime.deleted == []
    assert len(row["data"]["service_authority"]["debt_boundaries"]) == 3
    authority.requests.clear()

    authority.script = {
        _minute(1): _decision(
            allow=True, action="continue", decision_id="decision-b1-allow",
        ),
        _minute(2): _decision(
            allow=False,
            action="continue",
            reason="opaque_limit",
            decision_id="decision-catch-up-stop",
            stop_scope="billable_service",
        ),
        _minute(3): _decision(
            allow=True, action="continue", decision_id="decision-b3-allow",
        ),
    }
    recovered = await run_service_authority_sweep(
        repo, runtime, authority, now=_minute(3) + timedelta(seconds=20),
    )

    persisted = row["data"]["service_authority"]
    assert [r.boundary_at for r in _continue_requests(authority)] == [
        _minute(1), _minute(2),
    ]
    assert recovered.decisions == 2
    assert recovered.debt_settled_count == 2
    assert recovered.debt_open is True
    assert recovered.teardowns_confirmed == 1
    assert persisted["last_boundary_at"] == _minute(2).isoformat()
    assert persisted["last_decision_id"] == "decision-catch-up-stop"
    assert [d["boundary"] for d in persisted["debt_boundaries"]] == [
        _minute(3).isoformat(),
    ]
    assert persisted["debt_open"] is True
    assert persisted["debt_settled_count"] == 2
    assert row["data"]["stop_requested"] is True
    assert row["status"] not in ("active", "needs_help")
    assert runtime.deleted == [row["bot_container_id"]]
    status_after_stop = row["status"]

    # Next tick: the stopped row is no longer live, yet its remaining debt
    # minute b3 is replayed with its own request_id and settled once. No new
    # minute is booked for a stopped meeting and there is no second teardown.
    authority.requests.clear()
    replayed = await run_service_authority_sweep(
        repo, runtime, authority, now=_minute(3) + timedelta(seconds=40),
    )
    assert [r.request_id for r in _continue_requests(authority)] == [
        f"{persisted['service_identity']}:continue:{_minute(3).isoformat()}",
    ]
    assert replayed.decisions == 1
    assert replayed.debt_settled_count == 1
    assert replayed.debt_open is False
    assert replayed.teardowns_confirmed == 0
    assert persisted["debt_boundaries"] == []
    assert persisted["debt_open"] is False
    assert persisted["debt_settled_count"] == 3
    assert persisted["last_boundary_at"] == _minute(3).isoformat()
    assert persisted["last_decision_id"] == "decision-b3-allow"
    assert row["status"] == status_after_stop
    assert runtime.deleted == [row["bot_container_id"]]

    # Settled exactly once: a later tick asks nothing about this row.
    authority.requests.clear()
    quiet = await run_service_authority_sweep(
        repo, runtime, authority, now=_minute(5) + timedelta(seconds=1),
    )
    assert _continue_requests(authority) == []
    assert quiet.decisions == 0
    assert persisted["debt_boundaries"] == []


@pytest.mark.asyncio
async def test_meeting_ended_during_outage_still_settles_debt() -> None:
    # A meeting that ends while the authority is down keeps debt_open: true on
    # its row. Once the authority answers again its debt minutes are replayed
    # and settled, although the row is no longer live; a deny on such a minute
    # settles it without a stop, since there is nothing left to tear down.
    authority = RecordingAuthority(
        continuation=ServiceAuthorityUnreachable("fixture outage"),
        continue_when_unavailable=True,
    )
    repo, runtime, row = await _active(authority)
    for minute in (1, 2):
        await run_service_authority_sweep(
            repo, runtime, authority, now=_minute(minute) + timedelta(seconds=1),
        )
    row["status"] = "completed"
    still_down = await run_service_authority_sweep(
        repo, runtime, authority, now=_minute(3) + timedelta(seconds=1),
    )
    persisted = row["data"]["service_authority"]
    assert still_down.debt_open is True
    assert persisted["debt_open"] is True
    # An ended meeting books no new minute: b3 is not debt.
    assert [d["boundary"] for d in persisted["debt_boundaries"]] == [
        _minute(1).isoformat(), _minute(2).isoformat(),
    ]
    authority.requests.clear()

    authority.continuation = _decision(
        allow=False,
        action="continue",
        reason="opaque_limit",
        stop_scope="billable_service",
    )
    recovered = await run_service_authority_sweep(
        repo, runtime, authority, now=_minute(4) + timedelta(seconds=1),
    )

    assert [r.boundary_at for r in _continue_requests(authority)] == [
        _minute(1), _minute(2),
    ]
    assert recovered.decisions == 2
    assert recovered.debt_settled_count == 2
    assert recovered.debt_open is False
    assert recovered.teardowns_confirmed == 0
    assert persisted["debt_boundaries"] == []
    assert persisted["debt_open"] is False
    assert persisted["debt_settled_count"] == 2
    assert persisted["teardown_skipped"] == "meeting_not_live"
    assert row["status"] == "completed"
    assert not row["data"].get("stop_requested")
    assert runtime.deleted == []


@pytest.mark.asyncio
async def test_pending_stop_outranks_debt_replay() -> None:
    # A catch-up deny whose teardown is not yet confirmed (runtime 404) keeps
    # its stop intent on the row. The later debt minute is not replayed until
    # the teardown confirms, so an allow can never overwrite the pending stop.
    authority = ScriptedAuthority(
        {}, continuation=ServiceAuthorityUnreachable("fixture outage"),
        continue_when_unavailable=True,
    )
    repo, runtime, row = await _active(authority)
    for minute in (1, 2):
        await run_service_authority_sweep(
            repo, runtime, authority, now=_minute(minute) + timedelta(seconds=1),
        )
    authority.script = {
        _minute(1): _decision(
            allow=False, action="continue", reason="opaque_limit",
            decision_id="decision-stop", stop_scope="billable_service",
        ),
        _minute(2): _decision(allow=True, action="continue"),
    }
    real_delete = runtime.delete_workload

    async def _untracked(workload_id):
        raise WorkloadUnknown(workload_id)

    runtime.delete_workload = _untracked
    stopped = await run_service_authority_sweep(
        repo, runtime, authority, now=_minute(3) + timedelta(seconds=1),
    )
    persisted = row["data"]["service_authority"]
    assert stopped.teardowns_confirmed == 0
    assert persisted["teardown_confirmed"] is False
    assert persisted["allow"] is False

    # Teardown still pending: b2 is not asked about, the stop intent stays.
    authority.requests.clear()
    waiting = await run_service_authority_sweep(
        repo, runtime, authority, now=_minute(5) + timedelta(seconds=1),
    )
    assert _continue_requests(authority) == []
    assert waiting.debt_open is True
    assert persisted["allow"] is False
    assert [d["boundary"] for d in persisted["debt_boundaries"]] == [
        _minute(2).isoformat(),
    ]

    # The runtime tracks the workload again: teardown confirms, then the
    # remaining debt minute is replayed and settled on the following tick.
    runtime.delete_workload = real_delete
    confirmed = await run_service_authority_sweep(
        repo, runtime, authority, now=_minute(7) + timedelta(seconds=1),
    )
    assert confirmed.teardowns_confirmed == 1
    assert runtime.deleted == [row["bot_container_id"]]
    replayed = await run_service_authority_sweep(
        repo, runtime, authority, now=_minute(7) + timedelta(seconds=20),
    )
    assert [r.boundary_at for r in _continue_requests(authority)] == [_minute(2)]
    assert replayed.debt_settled_count == 1
    assert replayed.debt_open is False
    assert persisted["debt_boundaries"] == []
    assert persisted["teardown_confirmed"] is True
    assert runtime.deleted == [row["bot_container_id"]]


@pytest.mark.asyncio
async def test_debt_already_booked_is_settled_after_the_setting_is_off_again() -> None:
    authority = RecordingAuthority(
        continuation=ServiceAuthorityUnreachable("fixture outage"),
        continue_when_unavailable=True,
    )
    repo, runtime, row = await _active(authority)
    await run_service_authority_sweep(repo, runtime, authority, now=_minute(1) + timedelta(seconds=1))
    row["status"] = "completed"

    authority.continue_when_unavailable = False
    down = await run_service_authority_sweep(repo, runtime, authority, now=_minute(2) + timedelta(seconds=1))
    assert (down.decisions, down.debt_open) == (0, True)

    authority.continuation = _decision(allow=True, action="continue")
    up = await run_service_authority_sweep(repo, runtime, authority, now=_minute(3) + timedelta(seconds=1))
    assert (up.decisions, up.debt_settled_count, up.debt_open) == (1, 1, False)


@pytest.mark.parametrize("setting,stays", [(None, True), ("stop", False), ("continue", True)])
def test_a_bot_stays_unless_the_setting_says_stop(setting, stays) -> None:
    config = {"url": "http://billing/authority"}
    if setting:
        config["continuation_on_unavailable"] = setting
    authority = build_service_authority_from_env({
        "VEXA_SERVICE_AUTHORITY_CONFIG": json.dumps(config),
        "VEXA_SERVICE_AUTHORITY_SECRET": "fixture-secret",
    })
    assert authority.continue_when_unavailable is stays


@pytest.mark.asyncio
@pytest.mark.parametrize("setting,debt_open,stopped", [({}, True, 0), ({"continuation_on_unavailable": "stop"}, False, 1)])
async def test_an_outage_keeps_the_bot_by_default_and_ends_it_with_stop(setting, debt_open, stopped) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(await request.aread())
        return _answer(body) if body["action"] == "admit" else _raise(httpx.ConnectError)(request, body)

    authority = HttpServiceAuthority(ServiceAuthorityConfig(
        url="http://billing/authority", secret="fixture-secret", timeout_seconds=2,
        response_max_age_seconds=30, mode="enforce", **setting,
    ), client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    repo, runtime, row = await _active(authority)
    result = await run_service_authority_sweep(repo, runtime, authority, now=_minute(1) + timedelta(seconds=1))
    assert (result.debt_open, result.teardowns_confirmed) == (debt_open, stopped)


def test_any_other_value_refuses_to_start() -> None:
    with pytest.raises(ValueError, match="continuation_on_unavailable"):
        build_service_authority_from_env({
            "VEXA_SERVICE_AUTHORITY_CONFIG": json.dumps(
                {"url": "http://billing/authority", "continuation_on_unavailable": "maybe"}),
            "VEXA_SERVICE_AUTHORITY_SECRET": "fixture-secret",
        })


# --- through the HTTP adapter ---------------------------------------------------------------------

def _answer(body: dict, **changes) -> httpx.Response:
    return httpx.Response(200, json={
        "authority_version": "service-authority.v1", "decision_id": f"d-{body['request_id']}",
        "request_id": body["request_id"], "service_identity": body["service_identity"],
        "allow": True, "reason": "allowed", "decided_at": datetime.now(UTC).isoformat(),
        "stop_scope": None, **changes})


def _raise(exc_type):
    def answer(request, _body):
        raise exc_type("fixture", request=request)
    return answer


async def _meetings(count: int, answer):
    """``count`` running meetings and an authority whose HTTP answers come from ``answer``."""
    asked: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(await request.aread())
        if body["action"] == "admit":
            return _answer(body)
        asked.append(body["service_identity"])
        return answer(request, body)

    authority = HttpServiceAuthority(ServiceAuthorityConfig(
        url="http://billing/authority", secret="fixture-secret", timeout_seconds=2,
        response_max_age_seconds=30, mode="enforce", continuation_on_unavailable="continue",
    ), client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    repo, runtime, first = await _active(authority)
    rows = [first]
    for n in range(1, count):
        _r, _rt, made = await _spawn(authority, repo=repo, runtime=runtime, native_meeting_id=f"fixture-{n}")
        row = repo._meetings[made["id"]]
        row["status"] = "active"
        row["data"]["status_transition"] = list(first["data"]["status_transition"])
        rows.append(row)
    return repo, runtime, authority, rows, asked


def _identity(row) -> str:
    return row["data"]["service_authority"]["service_identity"]


@pytest.mark.parametrize("answer", [
    _raise(httpx.ConnectError), _raise(httpx.ReadTimeout), _raise(httpx.RemoteProtocolError),
    lambda _r, _b: httpx.Response(500), lambda _r, _b: httpx.Response(503, text="down"),
], ids=["no connection", "timeout", "broken connection", "500", "503"])
@pytest.mark.asyncio
async def test_a_bot_stays_while_the_authority_cannot_be_reached(answer) -> None:
    repo, runtime, authority, (row,), _asked = await _meetings(1, answer)
    seen = await run_service_authority_sweep(repo, runtime, authority, now=_minute(2) + timedelta(seconds=1))
    assert row["status"] == "active" and runtime.deleted == []
    assert (seen.decisions, seen.faults, seen.debt_open) == (0, 1, True)


@pytest.mark.parametrize("answer", [
    lambda _r, _b: httpx.Response(400), lambda _r, _b: httpx.Response(302, headers={"location": "/x"}),
    lambda _r, _b: httpx.Response(200, text="<html>"), lambda _r, _b: httpx.Response(200, json={"allow": True}),
    lambda _r, b: _answer(b, request_id="another"), lambda _r, b: _answer(b, service_identity="another"),
    lambda _r, b: _answer(b, decided_at=(datetime.fromisoformat(b["boundary_at"]) - timedelta(minutes=5)).isoformat()),
    lambda _r, b: _answer(b, decided_at=(datetime.now(UTC) + timedelta(minutes=5)).isoformat()),
], ids=["400", "302", "not json", "incomplete", "other request", "other meeting", "before its minute", "in the future"])
@pytest.mark.asyncio
async def test_an_answer_that_cannot_be_trusted_stops_the_bot(answer) -> None:
    repo, runtime, authority, (row,), _asked = await _meetings(1, answer)
    await run_service_authority_sweep(repo, runtime, authority, now=_minute(1) + timedelta(seconds=1))
    kept = row["data"]["service_authority"]
    assert row["status"] == "stopping" and runtime.deleted == [row["bot_container_id"]]
    assert kept["reason"] == "service_authority_unavailable" and not kept.get("debt_boundaries")


@pytest.mark.parametrize("failing", [1, 4])
@pytest.mark.asyncio
async def test_meetings_that_never_get_an_answer_do_not_keep_a_denied_one_running(failing) -> None:
    fails: set[str] = set()

    def answer(_request, body):
        if body["service_identity"] in fails:
            return httpx.Response(500)
        return _answer(body, allow=False, reason="no_credit", stop_scope="billable_service")

    repo, runtime, authority, rows, asked = await _meetings(failing + 1, answer)
    fails.update(_identity(row) for row in rows[:failing])
    denied = rows[-1]
    for minute in range(1, 31):
        await run_service_authority_sweep(
            repo, runtime, authority, now=_minute(minute) + timedelta(seconds=1))
        if denied["status"] != "active":
            break
    # Up to three failures are asked about in one tick, so with one the denial is immediate.
    assert denied["status"] == "stopping" and runtime.deleted == [denied["bot_container_id"]]
    assert failing > 1 or minute == 1
    assert all(row["status"] == "active" for row in rows[:failing])


@pytest.mark.asyncio
async def test_a_full_outage_asks_about_a_few_meetings_and_not_always_the_same() -> None:
    repo, runtime, authority, rows, asked = await _meetings(8, _raise(httpx.ConnectTimeout))
    seen: set[str] = set()
    for minute in range(1, 21):
        asked.clear()
        await run_service_authority_sweep(
            repo, runtime, authority, now=_minute(minute) + timedelta(seconds=1))
        assert len(asked) == 3
        seen.update(asked)
    assert seen == {_identity(row) for row in rows}
    assert all(len(row["data"]["service_authority"]["debt_boundaries"]) == 20 for row in rows)


@pytest.mark.parametrize("allowed", [True, False], ids=["allowed", "denied"])
@pytest.mark.asyncio
async def test_a_slow_authority_is_believed_when_it_repeats_what_it_decided(allowed) -> None:
    """For three minutes every answer comes after the timeout, but the authority has decided and stored it. Asked
    again when it is fast, it repeats each decision with its first time. An allowed bot stays, a denied one stops,
    and no minute is decided twice."""
    stored: dict[str, dict] = {}
    slow = True

    def answer(request, body):
        key = body["request_id"]
        if key not in stored:
            decided_at = (datetime.fromisoformat(body["boundary_at"]) + timedelta(seconds=8)).isoformat()
            verdict = {} if allowed else {"allow": False, "reason": "no_credit", "stop_scope": "billable_service"}
            stored[key] = {"decided_at": decided_at, **verdict}
        if slow:
            raise httpx.ReadTimeout("fixture", request=request)
        return _answer(body, **stored[key])

    repo, runtime, authority, (row,), _asked = await _meetings(1, answer)
    for minute in (1, 2, 3):
        await run_service_authority_sweep(repo, runtime, authority, now=_minute(minute) + timedelta(seconds=10))
    kept = row["data"]["service_authority"]
    assert row["status"] == "active" and len(kept["debt_boundaries"]) == 3

    slow = False
    seen = await run_service_authority_sweep(repo, runtime, authority, now=_minute(4) + timedelta(seconds=10))
    kept = row["data"]["service_authority"]
    if allowed:
        assert row["status"] == "active" and runtime.deleted == []
        assert (seen.decisions, seen.debt_settled_count, seen.debt_open) == (4, 3, False)
        assert len(stored) == 4      # one decision for each minute, however often it was asked
    else:
        assert row["status"] == "stopping" and kept["reason"] == "no_credit"


# --- a refusal of the call is no decision on the customer -----------------------------------------

NO_VERDICT = [401, 403, 404, 429]


def _refusing(status: int, setting: dict, *, admit_too: bool = False):
    """An HTTP authority that answers ``status`` to every minute (and to the admission when ``admit_too``)."""
    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(await request.aread())
        if body["action"] == "admit" and not admit_too:
            return _answer(body)
        return httpx.Response(status, json={"detail": "fixture"})

    return HttpServiceAuthority(ServiceAuthorityConfig(
        url="http://billing/authority", secret="fixture-secret", timeout_seconds=2,
        response_max_age_seconds=30, mode="enforce", **setting,
    ), client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


@pytest.mark.parametrize("status", NO_VERDICT)
@pytest.mark.parametrize("setting,stays", [({}, True), ({"continuation_on_unavailable": "continue"}, True),
                                           ({"continuation_on_unavailable": "stop"}, False)])
@pytest.mark.asyncio
async def test_a_refused_call_treats_a_running_bot_as_an_outage_does(status, setting, stays, caplog) -> None:
    authority = _refusing(status, setting)
    repo, runtime, row = await _active(authority)
    with caplog.at_level("ERROR"):
        seen = await run_service_authority_sweep(repo, runtime, authority, now=_minute(2) + timedelta(seconds=1))
    kept = row["data"]["service_authority"]
    if stays:
        assert row["status"] == "active" and runtime.deleted == []
        assert (seen.decisions, seen.faults, seen.debt_open) == (0, 1, True)
        assert len(kept["debt_boundaries"]) == 2
    else:
        assert row["status"] == "stopping" and runtime.deleted == [row["bot_container_id"]]
        assert kept["reason"] == "service_authority_unavailable"
    said = [r.getMessage() for r in caplog.records if "service_authority_call_refused" in r.getMessage()]
    assert said and f"status={status}" in said[0]
    assert all("fixture-secret" not in line and "billing" not in line for line in said)


@pytest.mark.parametrize("status", NO_VERDICT)
@pytest.mark.parametrize("setting", [{}, {"continuation_on_unavailable": "stop"}])
@pytest.mark.asyncio
async def test_a_refused_call_still_refuses_a_new_bot(status, setting) -> None:
    from vexa_meeting_api.bots.authority import ServiceAuthorityUnavailable
    from vexa_meeting_api.bots.authority.tests.test_authority import FakeRuntimeClient, InMemoryMeetingRepo

    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    with pytest.raises(ServiceAuthorityUnavailable) as refused:
        await _spawn(_refusing(status, setting, admit_too=True), repo=repo, runtime=runtime)
    assert not isinstance(refused.value, ServiceAuthorityUnreachable)
    assert repo._meetings == {} and runtime.specs == []


@pytest.mark.parametrize("status", NO_VERDICT)
@pytest.mark.asyncio
async def test_minutes_booked_while_the_call_was_refused_are_asked_once_it_answers(status) -> None:
    answering = {"now": False}

    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(await request.aread())
        if body["action"] == "admit" or answering["now"]:
            return _answer(body)
        return httpx.Response(status)

    authority = HttpServiceAuthority(ServiceAuthorityConfig(
        url="http://billing/authority", secret="fixture-secret", timeout_seconds=2,
        response_max_age_seconds=30, mode="enforce",
    ), client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    repo, runtime, row = await _active(authority)
    for minute in (1, 2):
        await run_service_authority_sweep(repo, runtime, authority, now=_minute(minute) + timedelta(seconds=1))
    assert len(row["data"]["service_authority"]["debt_boundaries"]) == 2

    answering["now"] = True
    back = await run_service_authority_sweep(repo, runtime, authority, now=_minute(3) + timedelta(seconds=1))
    kept = row["data"]["service_authority"]
    assert (back.decisions, back.debt_settled_count, back.debt_open) == (3, 2, False)
    assert kept["debt_boundaries"] == [] and kept["last_boundary_at"] == _minute(3).isoformat()
    assert row["status"] == "active" and runtime.deleted == []
