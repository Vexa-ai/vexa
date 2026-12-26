"""Two creates of one workload id at the same moment start it once; the second is a touch, counted as one."""
from __future__ import annotations

import threading

from vexa_runtime import Runtime
from vexa_runtime.backends.port import WorkloadHandle
from vexa_runtime.profiles.runnable import Runnable
from vexa_runtime.service import metrics
from vexa_runtime.service.workloads import Handlers
from vexa_runtime.spec.shapes import WorkloadSpec
from vexa_runtime.workload.store import InMemoryStore


class _Substrate:
    name = "process"

    def __init__(self) -> None:
        self.starts = 0

    def start(self, workload_id, runnable, env, resources=None, **_):
        self.starts += 1
        return WorkloadHandle(id=workload_id, impl=workload_id)

    def exit_code(self, h):
        return None

    def terminate(self, h): ...
    def kill(self, h): ...
    def cleanup(self, h): ...


class _MeetingStore(InMemoryStore):
    """A store whose first two reads wait for each other after they have read (for at most half a second),
    so that two creates both find no workload whenever nothing keeps them apart."""

    def __init__(self) -> None:
        super().__init__()
        self._meet = threading.Barrier(2)
        self._reads = 0

    def get(self, workload_id):
        got = super().get(workload_id)
        self._reads += 1
        if self._reads <= 2:
            try:
                self._meet.wait(0.5)
            except threading.BrokenBarrierError:
                pass
        return got


def test_two_creates_at_once_start_one_workload_and_count_one_touch():
    substrate = _Substrate()
    routes = Handlers(Runtime(substrate, {"bot": Runnable(image="img")}, store=_MeetingStore()))
    started = metrics.starts("bot", "default", "started")
    touched = metrics.starts("bot", "default", "touched")
    answers: list = []
    creates = [threading.Thread(target=lambda: answers.append(
        routes.create(WorkloadSpec(workloadId="w1", profile="bot", env={}))["state"])) for _ in range(2)]
    for create in creates:
        create.start()
    for create in creates:
        create.join(10)

    assert answers == ["running", "running"]
    assert substrate.starts == 1
    assert metrics.starts("bot", "default", "started") == started + 1
    assert metrics.starts("bot", "default", "touched") == touched + 1
