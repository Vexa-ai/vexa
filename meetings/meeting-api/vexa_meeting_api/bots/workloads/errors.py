"""Why the runtime did not start or remove a workload, one class per answer."""
from __future__ import annotations

from typing import Optional

from vexa_meeting_api.doors.outbound import runtime_fault


class QuotaExceeded(Exception):
    """The runtime kernel rejected the spawn for owner quota (429) — surfaced as HTTP 429.

    The runtime checks an owner quota only when it is built with one (``owner_quota``), and the runtime
    service sets none: the per-user concurrency cap is meeting-api's own check (``MaxBotsExceeded``)."""


class SpawnFailed(Exception):
    """The runtime kernel could not start the workload (non-201, non-429) — meeting → failed.

    ALSO raised (ROB3) when a post-spawn DB write fails AFTER the workload was created: the orphaned
    workload is torn down (``RuntimeClient.delete_workload``) and the spawn is re-raised as this, so
    the route maps it to 502 and no inconsistent half-spawned state is left behind.

    ``str()`` is always the fixed sentence of its ``kind`` (``runtime_fault``), safe on a row, in an
    answer or in a webhook. The HTTP ``status`` and the ``text_length`` of the runtime's answer are for the
    log (``runtime_fault.for_log``)."""

    def __init__(self, *, kind: str = runtime_fault.NOT_STARTED, reference: str = "",
                 status: Optional[int] = None, text_length: Optional[int] = None) -> None:
        super().__init__(runtime_fault.sentence(kind, reference))
        self.kind = kind
        self.reference = reference
        self.status = status
        self.text_length = text_length


class WorkloadUnknown(Exception):
    """The runtime answered 404 for a workload id — it does NOT know the workload.

    NOT evidence the container is gone: a runtime whose registry was lost (recreate) 404s over a
    STILL-RUNNING bot (the orphaned-live-bot incident). A delete/stop that gets this must report
    termination as UNCONFIRMED (fail loud), and the lifecycle FSM must never advance a meeting to
    a terminal state on it — only positive evidence (a tracked terminal workload state, or the
    bot's own lifecycle callback) advances the FSM."""

    def __init__(self, workload_id: str):
        self.workload_id = workload_id
        super().__init__(f"runtime does not know workload {workload_id!r} (termination unconfirmed)")
