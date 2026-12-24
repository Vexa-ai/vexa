"""GET /metrics: bot launch counts by platform, outcome and reason, and nothing that names a customer."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from vexa_meeting_api.machinery.infra import metrics


@pytest.fixture()
def app():
    a = FastAPI()
    a.add_middleware(metrics.LaunchMetricsMiddleware)

    @a.post("/bots", status_code=201)
    async def bots(request: Request):
        body = await request.json()
        request.state.bot_platform = body.get("platform")
        if body.get("refuse"):
            raise HTTPException(status_code=int(body["refuse"]), detail="no")
        return {"ok": True}

    return a


def test_launch_answers_are_counted_by_platform_outcome_and_reason(app):
    c = TestClient(app)
    before_ok = metrics.LAUNCH_REQUESTS.value("teams", "accepted", "none")
    before_limit = metrics.LAUNCH_REQUESTS.value("zoom", "refused", "limit")
    before_other = metrics.LAUNCH_REQUESTS.value("other", "refused", "invalid")
    before_failed = metrics.LAUNCH_REQUESTS.value("google_meet", "failed", "spawn_failed")
    assert c.post("/bots", json={"platform": "teams"}).status_code == 201
    assert c.post("/bots", json={"platform": "zoom", "refuse": 429}).status_code == 429
    assert c.post("/bots", json={"platform": "user-42-secret", "refuse": 422}).status_code == 422
    assert c.post("/bots", json={"platform": "google_meet", "refuse": 502}).status_code == 502
    assert metrics.LAUNCH_REQUESTS.value("teams", "accepted", "none") == before_ok + 1
    assert metrics.LAUNCH_REQUESTS.value("zoom", "refused", "limit") == before_limit + 1
    assert metrics.LAUNCH_REQUESTS.value("other", "refused", "invalid") == before_other + 1
    assert metrics.LAUNCH_REQUESTS.value("google_meet", "failed", "spawn_failed") == before_failed + 1
    assert "user-42-secret" not in metrics.render()


def test_joined_observes_time_from_request_and_failed_counts_its_stage():
    created = datetime.now(timezone.utc) - timedelta(seconds=40)
    n = metrics.TIME_TO_JOIN.count("teams")
    joined = metrics.BOT_OUTCOMES_TOTAL.value("teams", "joined", "none")
    metrics.bot_status_changed("teams", "awaiting_admission", "active", created)
    assert metrics.TIME_TO_JOIN.count("teams") == n + 1
    assert metrics.BOT_OUTCOMES_TOTAL.value("teams", "joined", "none") == joined + 1
    # a second active (a run that was already in) is not a second join
    metrics.bot_status_changed("teams", "active", "active", created)
    assert metrics.TIME_TO_JOIN.count("teams") == n + 1
    failed = metrics.BOT_OUTCOMES_TOTAL.value("zoom", "failed", "joining")
    metrics.bot_status_changed("zoom", "joining", "failed", created, "joining")
    assert metrics.BOT_OUTCOMES_TOTAL.value("zoom", "failed", "joining") == failed + 1


def test_time_to_join_accepts_an_iso_string():
    created = datetime.now(timezone.utc) - timedelta(seconds=30)
    for value in (created.isoformat(), created.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                  created.replace(tzinfo=None).isoformat()):
        n = metrics.TIME_TO_JOIN.count("google_meet")
        metrics.bot_status_changed("google_meet", "joining", "active", value)
        assert metrics.TIME_TO_JOIN.count("google_meet") == n + 1
    n = metrics.TIME_TO_JOIN.count("google_meet")
    metrics.bot_status_changed("google_meet", "joining", "active", "not a time")
    assert metrics.TIME_TO_JOIN.count("google_meet") == n


def test_hot_choice_revision_and_autostop_events():
    class Choice:
        reason, rollout_rev = "test_room", 12

    before = metrics.HOT_LAUNCHES.value("google_meet", "test_room")
    metrics.hot_launch("google_meet", Choice())
    assert metrics.HOT_LAUNCHES.value("google_meet", "test_room") == before + 1
    assert metrics.HOT_REVISION.value() == 12
    stops = metrics.AUTOSTOP_EVENTS_TOTAL.value("variant_stopped")
    metrics.autostop_event("bot_hot_variant_stopped")
    assert metrics.AUTOSTOP_EVENTS_TOTAL.value("variant_stopped") == stops + 1


def test_exposition_format():
    text = metrics.render()
    assert "# TYPE vexa_bot_time_to_join_seconds histogram" in text
    assert "# TYPE vexa_bot_launch_requests_total counter" in text
    for line in text.splitlines():
        assert line.startswith("#") or " " in line
    assert text.endswith("\n")


def test_the_app_serves_metrics_open_like_health():
    from vexa_meeting_api.app import create_app

    r = TestClient(create_app()).get("/metrics")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/plain")
    assert "vexa_bot_launch_requests_total" in r.text
