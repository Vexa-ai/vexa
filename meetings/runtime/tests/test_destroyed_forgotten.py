"""The record of a destroyed workload is kept for a day, so that a destroy asked again still answers
`destroyed`, and then removed with its handle: the runtime's memory does not grow with every bot."""
from __future__ import annotations

from vexa_runtime import FakeClock, Runtime
from vexa_runtime.backends.port import WorkloadHandle
from vexa_runtime.profiles.runnable import Runnable
from vexa_runtime.spec.shapes import RuntimeState, WorkloadSpec
from vexa_runtime.workload.limits import Enforcer

DAY = 24 * 3600.0


class _Substrate:
    name = "process"

    def start(self, workload_id, runnable, env, resources=None, **_):
        return WorkloadHandle(id=workload_id, impl=workload_id)

    def exit_code(self, h):
        return 0

    def terminate(self, h): ...
    def kill(self, h): ...
    def cleanup(self, h): ...


def test_destroyed_records_go_after_a_day_and_answer_destroyed_until_then():
    clock = FakeClock(start=1_000_000.0)
    rt = Runtime(_Substrate(), {"bot": Runnable(image="img")}, clock=clock)
    for n in range(100):
        rt.create(WorkloadSpec(workloadId=f"w{n}", profile="bot", env={}))
        rt.destroy(f"w{n}")

    clock.advance(DAY - 60)
    Enforcer(rt).sweep()
    assert len(rt.store.list()) == 100
    assert rt.destroy("w7").state is RuntimeState.destroyed      # asked again: still destroyed

    clock.advance(60)
    Enforcer(rt).sweep()
    assert rt.store.list() == [] and rt._handles == {}
