"""gate:health — the transcription-collector exposes a conforming liveness /health.

The collector's liveness probe: no auth (mirrors a real load-balancer health check), no store
call. 200 + {status:"ok", service:"transcription-collector"} = the process is up.
"""
from fastapi.testclient import TestClient

from vexa_meeting_api.outputs.transcripts import create_app
from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore


def _app():
    return create_app(InMemoryTranscriptStore(), redis=None)


def test_health_ok():
    client = TestClient(_app())
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["service"] == "transcription-collector"


def test_health_needs_no_user_identity():
    """Health must be reachable WITHOUT an x-user-id — it is not a client route."""
    client = TestClient(_app())
    assert client.get("/health").status_code == 200


# ──────────────────────────────────────────────────────────────────────────────────────────────
# #636 · C2/A4 — the UNIFIED meeting-api /health surfaces the collector-group PEL depth, so a
# crashed replica's orphaned (delivered-but-un-acked) batch is a reportable state, not a silent
# stall. Drives create_app (the app that carries the #527 `pipeline` section), with the
# pipeline redis wired to a fake exposing xinfo_groups + a bounded XPENDING summary.
# ──────────────────────────────────────────────────────────────────────────────────────────────


class _PendingRedis:
    """A pipeline-redis fake: xinfo_groups (lag) + xpending SUMMARY (delivered-but-un-acked total)."""

    def __init__(self, *, pending, lag=0):
        self._pending, self._lag = pending, lag

    async def xinfo_groups(self, stream):
        return [{"name": "collector_group", "lag": self._lag}]

    async def xpending(self, stream, group):
        return {"pending": self._pending, "min": "1-0", "max": "9-0", "consumers": []}


def _unified_health(*, pending, lag=0, pending_alarm=0):
    import time

    from vexa_meeting_api import create_app as create_unified_app
    from vexa_meeting_api.health import PipelineWatch

    app = create_unified_app(pipeline_watch=PipelineWatch(
        redis=_PendingRedis(pending=pending, lag=lag), stream="transcription_segments", group="collector_group",
        tick_stale_s=120.0, lag_alarm=500, pending_alarm=pending_alarm,
        ticks={"segment-consumer": time.monotonic(), "db-writer": time.monotonic()}))
    return TestClient(app).get("/health")


def test_pending_depth_is_reported_and_keeps_the_replica_in_service():
    """Delivered-but-unacknowledged entries above the alarm: /health reports ``pipeline.pending_depth == 5``
    and names it in ``over_alarm``, and stays ``ok`` / 200. The depth is the shared group's, the same at
    every replica; a replica that died mid-batch is mended by another's reclaim, not by a restart."""
    r = _unified_health(pending=5, pending_alarm=0)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "ok"
    assert body["pipeline"]["pending_depth"] == 5
    assert body["pipeline"]["over_alarm"] == ["pending_depth"]


def test_pending_depth_zero_is_ok():
    """No orphan: PEL total 0 (steady state — entries ack within a tick) → ``pending_depth == 0``,
    ``status: ok``, 200."""
    r = _unified_health(pending=0, pending_alarm=0)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "ok"
    assert body["pipeline"]["pending_depth"] == 0
