"""Prometheus metrics for bot launches and hot bot rollouts, served at ``GET /metrics``.

Counts only. Every label value comes from a small fixed set (platform, outcome, reason, event);
a value outside its set is counted as ``other``. No user, workspace, meeting or session id is
ever a label, so a series never names a customer and nothing about one is kept here: the
numbers live in this process's memory and are gone when it restarts.

Self-contained, with no client library: the text exposition format (version 0.0.4) is a few
lines, and a dependency-free module keeps the image and the lock file unchanged. Thread-safe:
the spawn path, the lifecycle callbacks and the scrape may run on different threads.

Metrics:

* ``vexa_bot_launch_requests_total{platform,outcome,reason}`` — ``POST /bots`` answers.
  outcome: accepted | refused | failed. reason (refused/failed only): invalid, unauthenticated,
  not_allowed, conflict, limit, unavailable, spawn_failed, error; ``none`` when accepted.
* ``vexa_bot_launch_outcomes_total{platform,outcome,stage}`` — what a launched bot became:
  outcome joined | failed (stage: the lifecycle failure stage; ``none`` for joined).
* ``vexa_bot_time_to_join_seconds{platform}`` — histogram, from the meeting's request to the
  bot's first ``active``.
* ``vexa_bot_hot_launches_total{platform,reason}`` — hot bot choices made at launch (reason:
  the choice's reason: test_room, user, workspace, everyone, default, off, too_large,
  stops_unknown) and ``none`` when no rollout is in force.
* ``vexa_bot_hot_rollout_revision`` — gauge, the rollout revision this process last served.
* ``vexa_bot_hot_autostop_events_total{event}`` — automatic stop events: variant_stopped,
  account_stopped, failing.
* ``vexa_bot_bookings_warm`` — gauge, booked bots that start within the warm-up window
  (``bots/spawn/booking.py``); absent while warming is off. The capacity reserve reads it.
* ``vexa_bot_admission_queue_depth`` — gauge, bot requests waiting in the admission queue
  (``bots/spawn/admission_queue.py``); absent until the admit sweep first finds the queue on.
* ``vexa_bot_admission_queue_wait_seconds{outcome}`` — histogram, how long a queued request waited
  before it was admitted, expired or failed.
* ``vexa_read_log_failures_total{action}`` — reads whose row could not be written to the read log, by the
  way of reading.
"""
from __future__ import annotations

import bisect
import threading
from typing import Iterable, Optional

CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"

PLATFORMS = frozenset({"google_meet", "teams", "zoom", "jitsi", "voice_note", "vexa_call", "browser_session", "upload",
                       "discord", "nextcloud_talk"})
LAUNCH_OUTCOMES = frozenset({"accepted", "refused", "failed"})
LAUNCH_REASONS = frozenset({"none", "invalid", "unauthenticated", "not_allowed", "conflict", "limit",
                            "unavailable", "spawn_failed", "error"})
BOT_OUTCOMES = frozenset({"joined", "failed"})
FAILURE_STAGES = frozenset({"none", "requested", "joining", "awaiting_admission", "needs_help", "active"})
HOT_REASONS = frozenset({"none", "test_room", "user", "workspace", "everyone", "default", "off", "too_large",
                         "stops_unknown", "confirm"})
AUTOSTOP_EVENTS = frozenset({"variant_stopped", "account_stopped", "failing"})

#: Seconds from request to joined: a bot is usually in within a minute, a lobby can hold it ~15 min.
JOIN_BUCKETS = (5.0, 10.0, 15.0, 20.0, 30.0, 45.0, 60.0, 90.0, 120.0, 180.0, 300.0, 600.0, 900.0, 1800.0)


def bounded(value: object, allowed: frozenset) -> str:
    """``value`` when it is one of ``allowed``, else ``other``: no label value comes from a caller."""
    v = str(value) if value is not None else ""
    return v if v in allowed else "other"


def _escape(v: str) -> str:
    return v.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _labels(names: tuple, values: tuple, extra: Iterable[tuple] = ()) -> str:
    pairs = [*zip(names, values), *extra]
    if not pairs:
        return ""
    return "{" + ",".join(f'{k}="{_escape(v)}"' for k, v in pairs) + "}"


def _num(v: float) -> str:
    return repr(float(v)) if v != int(v) else str(int(v))


class _Family:
    def __init__(self, name: str, help_: str, kind: str, labels: tuple) -> None:
        self.name, self.help, self.kind, self.label_names = name, help_, kind, labels
        self._lock = threading.Lock()

    def _head(self) -> list:
        return [f"# HELP {self.name} {self.help}", f"# TYPE {self.name} {self.kind}"]


class Counter(_Family):
    def __init__(self, name: str, help_: str, labels: tuple = ()) -> None:
        super().__init__(name, help_, "counter", labels)
        self._values: dict = {}

    def inc(self, *values: str, by: float = 1.0) -> None:
        with self._lock:
            self._values[values] = self._values.get(values, 0.0) + by

    def value(self, *values: str) -> float:
        with self._lock:
            return self._values.get(values, 0.0)

    def render(self) -> list:
        with self._lock:
            items = sorted(self._values.items())
        return self._head() + [f"{self.name}{_labels(self.label_names, k)} {_num(v)}" for k, v in items]


class Gauge(_Family):
    def __init__(self, name: str, help_: str) -> None:
        super().__init__(name, help_, "gauge", ())
        self._value: Optional[float] = None

    def set(self, v: float) -> None:
        with self._lock:
            self._value = float(v)

    def value(self) -> Optional[float]:
        with self._lock:
            return self._value

    def render(self) -> list:
        with self._lock:
            v = self._value
        return self._head() + ([] if v is None else [f"{self.name} {_num(v)}"])


class Histogram(_Family):
    def __init__(self, name: str, help_: str, labels: tuple, buckets: tuple) -> None:
        super().__init__(name, help_, "histogram", labels)
        self.buckets = tuple(sorted(buckets))
        self._series: dict = {}                      # labels -> [counts per bucket..., sum, count]

    def observe(self, v: float, *values: str) -> None:
        if v < 0:
            return
        with self._lock:
            s = self._series.setdefault(values, [0] * len(self.buckets) + [0.0, 0])
            i = bisect.bisect_left(self.buckets, v)
            if i < len(self.buckets):
                s[i] += 1
            s[-2] += v
            s[-1] += 1

    def count(self, *values: str) -> int:
        with self._lock:
            s = self._series.get(values)
            return 0 if s is None else s[-1]

    def render(self) -> list:
        with self._lock:
            items = sorted((k, list(s)) for k, s in self._series.items())
        out = self._head()
        for k, s in items:
            running = 0
            for le, c in zip(self.buckets, s):
                running += c
                out.append(f"{self.name}_bucket{_labels(self.label_names, k, [('le', _num(le))])} {running}")
            out.append(f"{self.name}_bucket{_labels(self.label_names, k, [('le', '+Inf')])} {s[-1]}")
            out.append(f"{self.name}_sum{_labels(self.label_names, k)} {_num(s[-2])}")
            out.append(f"{self.name}_count{_labels(self.label_names, k)} {s[-1]}")
        return out


LAUNCH_REQUESTS = Counter("vexa_bot_launch_requests_total",
                          "Answers to bot launch requests, by platform, outcome and refusal reason.",
                          ("platform", "outcome", "reason"))
BOT_OUTCOMES_TOTAL = Counter("vexa_bot_launch_outcomes_total",
                             "What launched bots became: joined, or failed at a stage.",
                             ("platform", "outcome", "stage"))
TIME_TO_JOIN = Histogram("vexa_bot_time_to_join_seconds",
                         "Seconds from a meeting's bot request to the bot's first active status.",
                         ("platform",), JOIN_BUCKETS)
HOT_LAUNCHES = Counter("vexa_bot_hot_launches_total",
                       "Hot bot choices made at launch, by platform and the choice's reason.",
                       ("platform", "reason"))
HOT_REVISION = Gauge("vexa_bot_hot_rollout_revision", "The hot bot rollout revision this process last served.")
AUTOSTOP_EVENTS_TOTAL = Counter("vexa_bot_hot_autostop_events_total",
                                "Automatic stop events of hot bot variants.", ("event",))

class _SetOnlyGauge(Gauge):
    """A gauge that renders nothing, not even its HELP and TYPE lines, until it is first set."""

    def render(self) -> list:
        return super().render() if self.value() is not None else []


BOOKINGS_WARM = _SetOnlyGauge("vexa_bot_bookings_warm",
                              "Booked bots that start within the warm-up window, of accounts not held for no-shows.")

QUEUE_OUTCOMES = frozenset({"admitted", "expired", "failed"})
#: Seconds a queued request waits: a slot usually frees within minutes; the default max wait is 15 min.
QUEUE_WAIT_BUCKETS = (5.0, 15.0, 30.0, 60.0, 120.0, 300.0, 600.0, 900.0, 1800.0, 3600.0)
QUEUE_DEPTH = _SetOnlyGauge("vexa_bot_admission_queue_depth",
                            "Bot requests waiting in the admission queue.")
class _SeenHistogram(Histogram):
    """A histogram that renders nothing, not even its HELP and TYPE lines, until it first observes."""

    def render(self) -> list:
        with self._lock:
            seen = bool(self._series)
        return super().render() if seen else []


QUEUE_WAIT = _SeenHistogram("vexa_bot_admission_queue_wait_seconds",
                       "Seconds a queued bot request waited, by how it left the queue.",
                       ("outcome",), QUEUE_WAIT_BUCKETS)

READ_LOG_FAILURES = Counter("vexa_read_log_failures_total",
                            "Reads whose row could not be written to the read log, by the way of reading.", ("action",))

FAMILIES = (LAUNCH_REQUESTS, BOT_OUTCOMES_TOTAL, TIME_TO_JOIN, HOT_LAUNCHES, HOT_REVISION, AUTOSTOP_EVENTS_TOTAL,
            BOOKINGS_WARM, QUEUE_DEPTH, QUEUE_WAIT, READ_LOG_FAILURES)

# ── what the call sites use; none of these ever raises into the path that calls it ──

_STATUS_REASON = {400: "invalid", 401: "unauthenticated", 403: "not_allowed", 404: "invalid", 409: "conflict",
                  422: "invalid", 429: "limit", 502: "spawn_failed", 503: "unavailable"}


def launch_answered(platform: object, status_code: int) -> None:
    """One answer to ``POST /bots``: 2xx accepted, 4xx refused, 5xx failed (502: the spawn failed)."""
    try:
        if 200 <= status_code < 300:
            outcome, reason = "accepted", "none"
        else:
            outcome = "refused" if status_code < 500 or status_code == 503 else "failed"
            reason = _STATUS_REASON.get(status_code, "error")
        LAUNCH_REQUESTS.inc(bounded(platform, PLATFORMS), outcome, reason)
    except Exception:  # noqa: BLE001 — a metric never fails a request
        pass


def _epoch_seconds(value: object) -> Optional[float]:
    """Seconds since the epoch for a ``datetime`` or an ISO 8601 string (a trailing ``Z`` included).
    A value with no offset is read as UTC. Anything else gives ``None``."""
    from datetime import datetime, timezone

    if isinstance(value, str):
        text = value.strip()
        if text.endswith(("Z", "z")):
            text = text[:-1] + "+00:00"
        try:
            value = datetime.fromisoformat(text)
        except ValueError:
            return None
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.timestamp()


def bot_status_changed(platform: object, old_status: object, new_status: object, created_at: object,
                       failure_stage: object = None, now: Optional[float] = None) -> None:
    """One persisted lifecycle advance. The first ``active`` of a run counts as joined (and its time from
    the meeting's request is observed); a ``failed`` counts with the stage it failed at."""
    try:
        old = getattr(old_status, "value", old_status)
        new = getattr(new_status, "value", new_status)
        p = bounded(platform, PLATFORMS)
        if new == "active" and old in ("requested", "joining", "awaiting_admission", "needs_help", None):
            BOT_OUTCOMES_TOTAL.inc(p, "joined", "none")
            ts = _epoch_seconds(created_at)
            if ts is not None:
                import time

                TIME_TO_JOIN.observe((now if now is not None else time.time()) - ts, p)
        elif new == "failed":
            BOT_OUTCOMES_TOTAL.inc(p, "failed", bounded(getattr(failure_stage, "value", failure_stage),
                                                        FAILURE_STAGES))
    except Exception:  # noqa: BLE001
        pass


def hot_launch(platform: object, choice: object) -> None:
    """One launch's hot bot choice (``bot_hot.Choice``) or ``None`` when no rollout is in force."""
    try:
        if choice is None:
            HOT_LAUNCHES.inc(bounded(platform, PLATFORMS), "none")
            return
        HOT_LAUNCHES.inc(bounded(platform, PLATFORMS), bounded(getattr(choice, "reason", None), HOT_REASONS))
        rev = getattr(choice, "rollout_rev", None)
        if isinstance(rev, int) and not isinstance(rev, bool):
            HOT_REVISION.set(rev)
    except Exception:  # noqa: BLE001
        pass


def queue_left(outcome: str, waited_s: Optional[float]) -> None:
    """A queued bot request left the queue: admitted, expired or failed, after ``waited_s``."""
    try:
        if waited_s is not None:
            QUEUE_WAIT.observe(float(waited_s), bounded(outcome, QUEUE_OUTCOMES))
    except Exception:  # noqa: BLE001 — a metric never fails the sweep
        pass


def autostop_event(event: str) -> None:
    """One automatic stop event, named as it is logged without the ``bot_hot_`` prefix."""
    try:
        AUTOSTOP_EVENTS_TOTAL.inc(bounded(event.removeprefix("bot_hot_"), AUTOSTOP_EVENTS))
    except Exception:  # noqa: BLE001
        pass


def render() -> str:
    lines: list = []
    for f in FAMILIES:
        lines.extend(f.render())
    return "\n".join(lines) + "\n"


class LaunchMetricsMiddleware:
    """Pure ASGI: counts each ``POST /bots`` answer by its status code. The route puts the platform it
    parsed on ``request.state.bot_platform``; a request refused before that counts as ``other``."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http" or scope.get("method") != "POST" or scope.get("path") != "/bots":
            await self.app(scope, receive, send)
            return
        seen = {"status": 500}

        async def _send(message):
            if message.get("type") == "http.response.start":
                seen["status"] = int(message.get("status", 500))
            await send(message)

        try:
            await self.app(scope, receive, _send)
        finally:
            state = scope.get("state") or {}
            launch_answered(state.get("bot_platform"), seen["status"])
