"""What the production service runs beside its routes: undelivered events are sent again and limits are
kept, each in a loop of its own. The tests move the clock and run the rounds by hand."""
import json
import threading

import fakeredis
import pytest

from _caller import CALLBACK_SECRET, TOKEN, caller_client
from vexa_runtime import FakeClock
from vexa_runtime import __main__ as production
from vexa_runtime.profiles.deployment import default_registry
from vexa_runtime.workload import events
from vexa_runtime.workload.events import KEEP_SEC, CallbackQueue

URL = "http://receiver:8080/runtime/callback"
DAY = 24 * 3600


class Service:
    """The production app over child processes, its clock and its loops."""

    def __init__(self, monkeypatch) -> None:
        self.monkeypatch = monkeypatch
        self.clock = FakeClock(start=1_000_000.0)
        self.received: list[dict] = []
        self.answer = 200
        monkeypatch.setattr(events, "http_poster", self._post)
        self.start()

    def _post(self, url, body, headers):
        assert url == URL and "X-Runtime-Signature" in headers
        self.received.append(body)
        return self.answer

    def start(self) -> None:
        self.loops: dict = {}
        self.monkeypatch.setattr(
            production, "repeat", lambda name, step, *, every_sec: self.loops.update({name: (step, every_sec)}))
        self.app = production.build_production_app(self.clock)
        self.client = caller_client(self.app)

    def round(self, name: str):
        step, every_sec = self.loops[name]
        self.clock.advance(every_sec)
        return step()

    def create(self, workload_id="w1", profile="meeting-bot", **spec) -> None:
        body = {"workloadId": workload_id, "profile": profile, "env": {}, "callbackUrl": URL, **spec}
        assert self.client.post("/workloads", json=body).status_code == 201

    def status(self, workload_id="w1") -> dict:
        return self.client.get(f"/workloads/{workload_id}").json()

    def states(self) -> list[str]:
        return [event["state"] for event in self.received]


@pytest.fixture
def service(monkeypatch):
    monkeypatch.setenv("RUNTIME_BACKEND", "process")
    monkeypatch.setenv("RUNTIME_STOP_GRACE_SEC", "1")
    monkeypatch.setenv("BOT_COMMAND", "sleep 300")
    monkeypatch.setenv("AGENT_WORKER_COMMAND", "sleep 300")
    monkeypatch.setenv("RUNTIME_API_TOKEN", TOKEN)
    monkeypatch.setenv("RUNTIME_CALLBACK_SECRET", CALLBACK_SECRET)
    for name in ("REDIS_URL", "AGENT_IMAGE", "BROWSER_IMAGE"):
        monkeypatch.delenv(name, raising=False)
    running = Service(monkeypatch)
    yield running
    for workload in running.client.get("/workloads").json():
        running.client.delete(f"/workloads/{workload['workloadId']}")


def test_both_loops_run_every_five_seconds(service):
    assert {name: every for name, (_, every) in service.loops.items()} == {"event retries": 5.0, "limits": 5.0}


# ── events ───────────────────────────────────────────────────────────────────────────────────────


def test_an_event_that_was_not_accepted_comes_again_each_round_until_it_is(service):
    service.answer = 503
    service.create()
    assert service.states() == ["starting", "running"]
    service.round("event retries")
    assert service.states() == ["starting", "running"] * 2
    service.answer = 200
    service.round("event retries")
    service.round("event retries")
    assert service.states() == ["starting", "running"] * 3


def test_an_event_nobody_accepts_comes_for_up_to_an_hour(service):
    service.answer = 503
    service.create()
    service.clock.advance(KEEP_SEC - 10)
    service.round("event retries")                      # five seconds before the hour: kept
    assert service.app.state.callback_queue.pending_count() == 2
    service.round("event retries")                      # at the hour: the last try
    service.received.clear()
    service.round("event retries")
    assert KEEP_SEC == 3600 and service.received == []


def test_the_same_event_may_arrive_twice_and_is_then_the_same_byte_for_byte(service):
    service.answer = 503                                # the receiver took it, its answer was lost
    service.create()
    service.round("event retries")
    first, second = service.received[:2], service.received[2:]
    assert json.dumps(first) == json.dumps(second)


def test_with_redis_an_event_that_waits_is_sent_after_a_restart(service, monkeypatch):
    redis = fakeredis.FakeStrictRedis(decode_responses=True)
    monkeypatch.setattr(production, "_redis", lambda: redis)
    service.start()
    service.answer = 503
    service.create("w-redis")
    service.client.delete("/workloads/w-redis")
    service.received.clear()
    service.start()
    service.answer = 200
    service.round("event retries")
    assert sorted(service.states()) == ["destroyed", "running", "starting"]


def test_a_store_that_does_not_answer_never_stops_an_event_or_its_workload():
    class Down:
        def put(self, key, value):
            raise ConnectionError("down")

        get_all = delete = put

    for answer in (200, 503):
        sent = []
        queue = CallbackQueue(poster=lambda url, body, headers: sent.append(body) or answer, store=Down())
        queue.enqueue(URL, {"state": "running"})
        assert sent == [{"state": "running"}]


# ── limits ───────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("field,reason", [("maxLifetimeSec", "max_lifetime"), ("idleTimeoutSec", "idle_timeout")])
def test_a_limit_a_request_states_stops_the_workload(service, field, reason):
    """Nothing reports activity, so the idle limit counts from the start, as the lifetime does."""
    service.create(**{field: 60})
    service.clock.advance(50)
    assert service.round("limits") == []
    assert service.status()["state"] == "running"
    assert service.round("limits") == ["w1"]
    assert (service.status()["state"], service.status()["stopReason"]) == ("stopped", reason)
    assert service.received[-1]["stopReason"] == reason


@pytest.mark.parametrize("profile", ["meeting-bot", "agent"])
def test_a_workload_whose_request_states_no_limit_runs_on(service, profile):
    service.create(profile=profile)
    service.clock.advance(30 * DAY)
    assert service.round("limits") == []
    assert service.status()["state"] == "running"


def test_no_profile_states_a_limit_of_its_own(monkeypatch):
    monkeypatch.setenv("SIGNED_IN_BROWSER_IMAGE", "bot:signed-in")
    registry = default_registry()
    for name in registry.names():
        profile = registry.get(name)
        assert not profile.idle_timeout_sec and not profile.max_lifetime_sec, name


# ── the loop itself ──────────────────────────────────────────────────────────────────────────────


def test_a_round_that_fails_is_logged_and_the_next_one_runs(caplog):
    rounds, third = [], threading.Event()

    def step():
        rounds.append(1)
        if len(rounds) == 1:
            raise RuntimeError("no answer")
        if len(rounds) == 3:
            third.set()

    with caplog.at_level("WARNING"):
        thread = production.repeat("example", step, every_sec=0.001)
        assert third.wait(10)
    assert thread.daemon
    assert "example round failed: no answer" in caplog.text
