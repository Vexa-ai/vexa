"""What the production service runs beside its routes: undelivered events are sent again and limits are
kept, each in a loop of its own. The tests move the clock and run the rounds by hand."""
import json
import os
import signal
import threading

import fakeredis
import pytest

from _caller import CALLBACK_SECRET, TOKEN, caller_client
from vexa_runtime import FakeClock, Runtime
from vexa_runtime import __main__ as production
from vexa_runtime.backends.port import WorkloadHandle
from vexa_runtime.profiles.deployment import default_registry
from vexa_runtime.spec.shapes import WorkloadSpec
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
        done = step()
        assert self.app.state.callback_queue.wait_sent()    # what the round made has had its first try
        return done

    def create(self, workload_id="w1", profile="meeting-bot", **spec) -> None:
        body = {"workloadId": workload_id, "profile": profile, "env": {}, "callbackUrl": URL, **spec}
        assert self.client.post("/workloads", json=body).status_code == 201
        assert self.app.state.callback_queue.wait_sent()

    def status(self, workload_id="w1") -> dict:
        return self.client.get(f"/workloads/{workload_id}").json()

    def states(self) -> list[str]:
        return [event["state"] for event in self.received]


@pytest.fixture
def service(monkeypatch):
    monkeypatch.setenv("RUNTIME_BACKEND", "process")
    monkeypatch.setenv("RUNTIME_STOP_GRACE_SEC", "1")
    monkeypatch.setenv("BOT_COMMAND", "sleep 300")
    monkeypatch.setenv("RUNTIME_API_TOKEN", TOKEN)
    monkeypatch.setenv("RUNTIME_CALLBACK_SECRET", CALLBACK_SECRET)
    for name in ("REDIS_URL", "BROWSER_IMAGE"):
        monkeypatch.delenv(name, raising=False)
    running = Service(monkeypatch)
    yield running
    for workload in running.client.get("/workloads").json():
        running.client.delete(f"/workloads/{workload['workloadId']}")


def test_the_loops_and_how_often_each_runs(service):
    assert {name: every for name, (_, every) in service.loops.items()} == {
        "event retries": 5.0, "limits": 5.0, "ended workloads": 10.0}


# ── events ───────────────────────────────────────────────────────────────────────────────────────


def test_an_event_that_was_not_accepted_comes_again_each_round_until_it_is(service):
    service.answer = 503
    service.create()
    assert service.states() == ["starting"]             # the later event waits behind it
    service.round("event retries")
    assert service.states() == ["starting"] * 2
    service.answer = 200
    service.round("event retries")
    service.round("event retries")
    assert service.states() == ["starting"] * 3 + ["running"]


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
    first, second = service.received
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


# ── workloads that end by themselves ──────────────────────────────────────────────────────────────


def test_a_bot_that_dies_is_reported_though_nobody_asks_for_it(service):
    service.create("w-dies")
    service.create("w-lives")
    assert service.round("ended workloads") == []
    handle = service.app.state.runtime._handles["w-dies"]
    os.killpg(os.getpgid(handle._impl.pid), signal.SIGKILL)
    handle._impl.wait(10)
    service.received.clear()
    assert service.round("ended workloads") == ["w-dies"]
    assert [(e["workloadId"], e["state"]) for e in service.received] == [("w-dies", "stopped")]
    assert service.received[0]["exitCode"] not in (0, None)
    assert service.round("ended workloads") == [] and len(service.received) == 1


class Substrate:
    """A backend that can list its workloads and counts what it is asked for one by one."""
    name = "k8s"

    def __init__(self) -> None:
        self.exits: dict = {}
        self.asked: list[str] = []
        self.answers = True

    def start(self, workload_id, runnable, env, resources=None, **_):
        self.exits[workload_id] = None
        return WorkloadHandle(id=workload_id, impl=workload_id)

    def list_workload_containers(self, workload_id=None, running_only=False, timeout_s=None):
        if not self.answers:
            return None if running_only else []
        return [{"workload_id": w, "name": w, "running": code is None, "exit_code": code}
                for w, code in self.exits.items() if code != "gone" and (code is None or not running_only)]

    def exit_code(self, handle):
        self.asked.append(handle.id)
        code = self.exits[handle.id]
        return 0 if code == "gone" else code


@pytest.fixture
def substrate():
    seen, backend = [], Substrate()
    runtime = Runtime(backend=backend, profiles={"bot": ["true"]}, on_event=seen.append)
    for workload_id in ("a", "b", "c"):
        runtime.create(WorkloadSpec(workloadId=workload_id, profile="bot", env={}))
    seen.clear()
    backend.asked.clear()
    return runtime, backend, seen


@pytest.mark.parametrize("end,code", [(137, 137), ("gone", 0)])
def test_only_the_one_the_listing_does_not_show_running_is_looked_at(substrate, end, code):
    runtime, backend, seen = substrate
    backend.exits["b"] = end
    assert runtime.notice_ended() == ["b"]
    assert backend.asked == ["b"]
    assert [(e.workloadId, e.exitCode) for e in seen] == [("b", code)]


def test_workloads_all_gone_from_a_substrate_that_answered_are_looked_at(substrate):
    runtime, backend, seen = substrate
    for workload_id in ("a", "b", "c"):
        backend.exits[workload_id] = "gone"
    assert runtime.notice_ended() == ["a", "b", "c"]
    assert [(e.workloadId, e.state.value) for e in seen] == [("a", "stopped"), ("b", "stopped"), ("c", "stopped")]


def test_a_substrate_that_does_not_answer_ends_nothing(substrate):
    runtime, backend, seen = substrate
    backend.answers = False
    assert runtime.notice_ended() == [] and backend.asked == [] and seen == []


# ── limits ───────────────────────────────────────────────────────────────────────────────────────


def test_a_lifetime_a_request_states_stops_the_workload(service):
    service.create(maxLifetimeSec=60)
    service.clock.advance(50)
    assert service.round("limits") == []
    assert service.status()["state"] == "running"
    assert service.round("limits") == ["w1"]
    assert (service.status()["state"], service.status()["stopReason"]) == ("stopped", "max_lifetime")
    assert service.received[-1]["stopReason"] == "max_lifetime"


def test_an_idle_limit_with_no_reported_activity_stops_nothing(service):
    """Nothing reports activity to the runtime, so an idle limit never starts counting."""
    service.create(idleTimeoutSec=60)
    service.clock.advance(50)
    service.round("limits")
    assert service.round("limits") == []
    assert service.status()["state"] == "running"


def test_a_workload_whose_request_states_no_limit_runs_on(service):
    service.create()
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
