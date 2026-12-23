"""O-RT-2 retry-callback eval — durable RuntimeEvent delivery. A receiver that 500s twice then 200s is
retried (across sweeps) until it acks. Replaces the old fire-once POST.

Two layers:
  • CallbackQueue directly — a fake poster returns 500, 500, 200; the event stays queued until acked.
  • over the API — a FastAPI TestClient receiver that 500s twice then 200s receives the lifecycle
    event after enough sweeps, and the queue drains.
"""
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

import fakeredis

from vexa_runtime import CallbackQueue, FakeClock, RedisPendingStore, Runtime
from vexa_runtime.app import create_app
from vexa_runtime.workload.events import KEEP_SEC

from _caller import TOKEN, caller_client


def test_queue_retries_until_ack():
    codes = iter([500, 500, 200])
    posted = []

    def poster(url, payload, headers):
        posted.append((url, payload))
        return next(codes)

    q = CallbackQueue(poster=poster)
    q.enqueue("http://receiver/cb", {"workloadId": "w1", "state": "stopped"})

    # First attempt (in enqueue) got 500 → still pending.
    assert q.pending_count() == 1
    # Sweep → 500 again → still pending.
    assert q.sweep() == 1
    # Sweep → 200 → drained.
    assert q.sweep() == 0
    assert len(posted) == 3
    assert q.pending_count() == 0


def test_queue_gives_up_at_max_attempts():
    def always_500(url, payload, headers):
        return 500

    q = CallbackQueue(poster=always_500, max_attempts=2)
    q.enqueue("http://receiver/cb", {"workloadId": "w1"})  # attempt 1 → 500
    assert q.pending_count() == 1
    assert q.sweep() == 0  # attempt 2 → 500 → cap reached → dropped
    assert q.pending_count() == 0


def test_api_delivers_lifecycle_event_durably():
    # A receiver app that 500s its first two calls, then 200s.
    receiver = FastAPI()
    state = {"calls": 0, "received": []}

    @receiver.post("/runtime/callback")
    async def cb(req: Request):
        state["calls"] += 1
        body = await req.json()
        if state["calls"] <= 2:
            from fastapi.responses import JSONResponse
            return JSONResponse({"ok": False}, status_code=500)
        state["received"].append(body)
        return {"ok": True}

    receiver_client = TestClient(receiver)

    # Poster routes through the in-process receiver TestClient.
    def poster(url, payload, headers):
        return receiver_client.post("/runtime/callback", json=payload).status_code

    queue = CallbackQueue(poster=poster)
    rt = Runtime(profiles={"test": ["sleep", "30"]}, grace_sec=2.0)
    app = create_app(rt, callback_queue=queue, caller_token=TOKEN)
    client = caller_client(app)

    # Create with a callbackUrl → emits starting+running events; deliveries 500 (attempts 1,2).
    r = client.post(
        "/workloads",
        json={"workloadId": "w1", "profile": "test", "env": {}, "callbackUrl": "http://receiver/runtime/callback"},
    )
    assert r.status_code == 201

    # At least one event is still pending (the 500s).
    assert queue.pending_count() >= 1
    assert state["received"] == []  # nothing acked yet

    # Sweep until the receiver starts acking (3rd call onward → 200) and the queue drains.
    for _ in range(10):
        if queue.sweep() == 0:
            break
    assert queue.pending_count() == 0
    assert len(state["received"]) >= 1  # the lifecycle event was durably delivered

    client.post("/workloads/w1/stop")  # cleanup child process


# ── events kept in Redis ─────────────────────────────────────────────────────────────────────────


def _redis():
    return fakeredis.FakeStrictRedis(decode_responses=True)


def test_an_event_outlives_the_process_that_queued_it():
    redis, delivered = _redis(), []
    CallbackQueue(poster=lambda *a: 503, store=RedisPendingStore(redis)).enqueue(
        "http://receiver/cb", {"workloadId": "w1", "state": "stopped"})

    restarted = CallbackQueue(poster=lambda url, event, headers: delivered.append((url, event)) or 200,
                              store=RedisPendingStore(redis))
    assert restarted.sweep() == 0
    assert delivered == [("http://receiver/cb", {"workloadId": "w1", "state": "stopped"})]


def test_two_processes_never_overwrite_each_others_events():
    redis = _redis()
    for state in ("running", "stopped"):
        CallbackQueue(poster=lambda *a: 503, store=RedisPendingStore(redis)).enqueue(
            "http://receiver/cb", {"workloadId": "w1", "state": state})
    assert {r["event"]["state"] for r in RedisPendingStore(redis).get_all().values()} == {"running", "stopped"}


def test_a_receivers_own_keys_are_left_alone():
    """The receiver of these events may keep the signatures it has seen in the same Redis, under
    `runtime:callback:seen:`. They are not deliveries: never sent, never removed."""
    redis, delivered = _redis(), []
    redis.set("runtime:callback:seen:0a1b", "1")
    queue = CallbackQueue(poster=lambda *a: delivered.append(a) or 200, store=RedisPendingStore(redis))
    assert queue.pending_count() == 0 and queue.sweep() == 0
    assert delivered == [] and redis.get("runtime:callback:seen:0a1b") == "1"


def test_pending_events_are_retried_oldest_first():
    clock, down, sent = FakeClock(start=0.0), [True], []
    queue = CallbackQueue(poster=lambda url, event, h: 503 if down[0] else sent.append(event["state"]) or 200,
                          store=RedisPendingStore(_redis()), clock=clock)
    for state in ("starting", "running", "stopping", "stopped"):
        queue.enqueue("http://receiver/cb", {"workloadId": "w1", "state": state})
        clock.advance(1)
    down[0] = False
    assert queue.sweep() == 0
    assert sent == ["starting", "running", "stopping", "stopped"]


def test_an_event_nobody_accepts_is_dropped_after_its_time_and_logged(caplog):
    clock = FakeClock(start=0.0)
    queue = CallbackQueue(poster=lambda *a: 503, store=RedisPendingStore(_redis()), clock=clock)
    queue.enqueue("http://receiver/cb", {"workloadId": "w1", "state": "stopped"})
    clock.advance(KEEP_SEC - 1)
    assert queue.sweep() == 1
    clock.advance(1)
    assert queue.sweep() == 0
    assert "runtime_event_dropped workload=w1 state=stopped attempts=3" in caplog.text


def test_a_sweep_does_not_send_what_is_being_sent():
    sent = []

    def poster(url, event, headers):
        sent.append(event)
        if len(sent) == 1:
            queue.sweep()          # the sweep of another thread, while the first attempt is on its way
        return 200

    queue = CallbackQueue(poster=poster)
    queue.enqueue("http://receiver/cb", {"workloadId": "w1", "state": "stopped"})
    assert len(sent) == 1 and queue.pending_count() == 0
