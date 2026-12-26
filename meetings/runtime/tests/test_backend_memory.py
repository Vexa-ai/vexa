"""What a backend keeps of each workload it ran is bounded: Kubernetes keeps at most 10,000 observed exits and
drops one at its cleanup, and the process backend forgets a child once its end is seen."""
from __future__ import annotations

import sys

from k8s_fake import FakeApi

from vexa_runtime.backends.k8s.backend import K8sBackend
from vexa_runtime.backends.port import WorkloadHandle
from vexa_runtime.backends.process.backend import ProcessBackend
from vexa_runtime.profiles.runnable import Runnable


def test_kubernetes_keeps_at_most_ten_thousand_exits(monkeypatch):
    FakeApi().install(monkeypatch)
    backend = K8sBackend(instance="rel")
    for n in range(20_000):
        assert backend.exit_code(WorkloadHandle(id=f"w{n}", impl=f"vexa-w{n}")) == 1
    assert len(backend._exited) == 10_000 and "vexa-w19999" in backend._exited
    backend.cleanup(WorkloadHandle(id="w19999", impl="vexa-w19999"))
    assert "vexa-w19999" not in backend._exited


def test_the_process_backend_forgets_a_child_whose_end_it_saw(monkeypatch, tmp_path):
    monkeypatch.setenv("PROCESS_LOG_DIR", str(tmp_path / "logs"))
    backend = ProcessBackend()
    h = backend.start("w-1", Runnable(command=[sys.executable, "-c", "raise SystemExit(3)"]), {})
    h._impl.wait(10)
    assert backend.exit_code(h) == 3
    assert backend._capture == {}
