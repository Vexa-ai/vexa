"""#527 · C1/A1 — /health exposes pipeline liveness so a dead consumer no longer looks alive.

On 2026-04-26 the persistence consumer froze inside one await for 10h38m: /health kept returning
200, the k8s probe kept passing, and live WS kept flowing (a separate path) — while zero rows
reached the DB and 20 meetings' transcripts were lost. These drive the UNIFIED app (meeting_api.
create_app) and hand it the watch the background loops stamp, so the /health decision is
proven offline without redis. (tests/test_health.py covers lifecycle.receiver.create_app — a
DIFFERENT app — so this is the only lane over the unified /health pipeline section.)
"""
from __future__ import annotations

import time

from fastapi.testclient import TestClient

from vexa_meeting_api import create_app
from vexa_meeting_api.health import PipelineWatch


class _FakeRedis:
    def __init__(self, lag=0, ok=True):
        self._lag, self._ok = lag, ok

    async def xinfo_groups(self, stream):
        if not self._ok:
            raise RuntimeError("NOGROUP")
        return [{"name": "collector_group", "lag": self._lag}]


def _client(*, ticks, lag=0, ok=True, stale_s=120, lag_alarm=500):
    app = create_app(pipeline_watch=PipelineWatch(
        redis=_FakeRedis(lag=lag, ok=ok), stream="transcription_segments", group="collector_group",
        tick_stale_s=float(stale_s), lag_alarm=int(lag_alarm), ticks=ticks))
    return TestClient(app)


def test_bare_app_omits_pipeline_section_and_stays_ok():
    """Regression guard: the app-factory path (no loops wired → no pipeline_watch) keeps
    the pre-#527 /health verbatim — status ok, no pipeline section — so every existing consumer works."""
    r = TestClient(create_app()).get("/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"
    assert "pipeline" not in r.json()


def test_healthy_pipeline_is_ok_with_section():
    now = time.monotonic()
    r = _client(ticks={"segment-consumer": now, "db-writer": now}, lag=3).get("/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"
    assert r.json()["pipeline"]["consumer_lag"] == 3
    assert set(r.json()["pipeline"]["loops"]) == {"segment-consumer", "db-writer"}


def test_stale_loop_degrades_503():
    """A loop whose heartbeat is older than the threshold (a hang) flips status→degraded + 503 — the
    signal that was missing on 2026-04-26."""
    r = _client(ticks={"segment-consumer": time.monotonic() - 9999,
                       "db-writer": time.monotonic()}, stale_s=120).get("/health")
    assert r.status_code == 503 and r.json()["status"] == "degraded"
    assert r.json()["pipeline"]["loops"]["segment-consumer"] > 120


def test_high_consumer_lag_is_reported_and_keeps_the_replica_in_service():
    """The lag is the shared stream's: every replica sees the same number. It is named in the body, and
    neither /health nor /ready fails on it, or every replica would leave service and restart at once."""
    client = _client(ticks={"segment-consumer": time.monotonic()}, lag=10_000, lag_alarm=500)
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"
    assert r.json()["pipeline"]["consumer_lag"] == 10_000
    assert r.json()["pipeline"]["over_alarm"] == ["consumer_lag"]
    ready = client.get("/ready")
    assert ready.status_code == 200 and ready.json()["checks"] == {"pipeline": True}


def test_lag_probe_failure_reports_unavailable_not_a_hang():
    """The probe itself must never hang: a dead/absent group → consumer_lag 'unavailable', 200 (the
    loops are fresh) — observability, never a blocked request."""
    r = _client(ticks={"segment-consumer": time.monotonic()}, ok=False).get("/health")
    assert r.status_code == 200
    assert r.json()["pipeline"]["consumer_lag"] == "unavailable"


def test_a_lag_past_its_alarm_is_warned_once_and_its_return_once(capsys):
    """Crossing the alarm writes one warning however often /health is read; going back under writes one line."""
    import json

    fake = _FakeRedis(lag=10_000)
    client = TestClient(create_app(pipeline_watch=PipelineWatch(
        redis=fake, stream="transcription_segments", group="collector_group",
        tick_stale_s=120.0, lag_alarm=500, ticks={"segment-consumer": time.monotonic()})))

    def events():
        lines = [json.loads(x) for x in capsys.readouterr().out.splitlines() if x.startswith("{")]
        return [(x["event"], x["level"], x.get("fields", {}).get("figure")) for x in lines
                if x["event"].startswith("pipeline_")]

    client.get("/health")
    client.get("/health")
    assert events() == [("pipeline_over_alarm", "warning", "consumer_lag")]
    fake._lag = 10
    client.get("/health")
    client.get("/health")
    assert events() == [("pipeline_alarm_cleared", "info", "consumer_lag")]
