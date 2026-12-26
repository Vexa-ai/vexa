"""Prometheus metrics for workload starts, served at ``GET /metrics``.

Counts only. Labels are the workload's profile (one of the runtime's configured profile names,
else ``other``), the lane (``test_room`` for a test-room resource class, else ``default``) and
the outcome. No workload, user or meeting id is ever a label; the numbers live in this
process's memory and are gone when it restarts.

Self-contained, with no client library (text exposition format 0.0.4), so the image and the
lock file are unchanged.

* ``vexa_runtime_workload_starts_total{profile,lane,outcome}`` — outcome: started,
  start_failed, quota_refused, invalid.
* ``vexa_runtime_workload_start_seconds{profile,lane}`` — histogram, how long a start took to
  submit (the Pod's create call on Kubernetes). Pending to Running and the warm reserve are read
  from kube-state-metrics, which already sees every Pod.
"""
from __future__ import annotations

import bisect
import threading
from typing import Iterable, Optional

from fastapi.responses import PlainTextResponse

CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"
OUTCOMES = frozenset({"started", "touched", "start_failed", "quota_refused", "invalid"})
START_BUCKETS = (0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0, 30.0, 60.0)

_lock = threading.Lock()
_starts: dict = {}
_durations: dict = {}                    # (profile, lane) -> [per-bucket counts..., sum, count]


def _escape(v: str) -> str:
    return v.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _labels(pairs: Iterable[tuple]) -> str:
    return "{" + ",".join(f'{k}="{_escape(v)}"' for k, v in pairs) + "}"


def _num(v: float) -> str:
    return repr(float(v)) if v != int(v) else str(int(v))


def labels_for(profile: object, resource_class: Optional[str], known_profiles: Iterable[str]) -> tuple:
    """(profile, lane): the profile only when it is a configured one."""
    p = str(profile) if profile is not None and str(profile) in set(known_profiles) else "other"
    lane = "test_room" if resource_class and str(resource_class).startswith("test_room") else "default"
    return p, lane


def workload_started(profile: str, lane: str, outcome: str, seconds: Optional[float] = None) -> None:
    """One answer to a workload create. Never raises into the create path."""
    try:
        o = outcome if outcome in OUTCOMES else "other"
        with _lock:
            key = (profile, lane, o)
            _starts[key] = _starts.get(key, 0) + 1
            if seconds is not None and seconds >= 0:
                s = _durations.setdefault((profile, lane), [0] * len(START_BUCKETS) + [0.0, 0])
                i = bisect.bisect_left(START_BUCKETS, seconds)
                if i < len(START_BUCKETS):
                    s[i] += 1
                s[-2] += seconds
                s[-1] += 1
    except Exception:  # noqa: BLE001
        pass


def starts(profile: str, lane: str, outcome: str) -> int:
    with _lock:
        return _starts.get((profile, lane, outcome), 0)


def render() -> str:
    with _lock:
        started = sorted(_starts.items())
        durations = sorted((k, list(v)) for k, v in _durations.items())
    out = ["# HELP vexa_runtime_workload_starts_total Workload create answers, by profile, lane and outcome.",
           "# TYPE vexa_runtime_workload_starts_total counter"]
    for (p, lane, o), n in started:
        out.append(f"vexa_runtime_workload_starts_total{_labels([('profile', p), ('lane', lane), ('outcome', o)])} {n}")
    out += ["# HELP vexa_runtime_workload_start_seconds Seconds a workload start took to submit.",
            "# TYPE vexa_runtime_workload_start_seconds histogram"]
    for (p, lane), s in durations:
        base = [("profile", p), ("lane", lane)]
        running = 0
        for le, c in zip(START_BUCKETS, s):
            running += c
            out.append(f"vexa_runtime_workload_start_seconds_bucket{_labels(base + [('le', _num(le))])} {running}")
        out.append(f"vexa_runtime_workload_start_seconds_bucket{_labels(base + [('le', '+Inf')])} {s[-1]}")
        out.append(f"vexa_runtime_workload_start_seconds_sum{_labels(base)} {_num(s[-2])}")
        out.append(f"vexa_runtime_workload_start_seconds_count{_labels(base)} {s[-1]}")
    return "\n".join(out) + "\n"


def route():
    """The `/metrics` handler."""
    def metrics_text():
        return PlainTextResponse(render(), media_type=CONTENT_TYPE)

    return metrics_text
