"""Every way the lifecycle refuses or fails, as a type a caller can catch by name."""
from __future__ import annotations


class QuotaExceeded(Exception):
    """Raised by create() when an owner is already at their active-workload cap."""

    def __init__(self, owner: str, cap: int) -> None:
        self.owner = owner
        self.cap = cap
        super().__init__(f"owner {owner!r} at quota cap ({cap})")


class StartFailed(Exception):
    """Raised by create() when the backend could not START the workload (e.g. the docker
    image is absent → a 404 on container create). The honest ``stopped``/``start_failed``
    record is persisted and its RuntimeEvent emitted BEFORE this raises, so ``GET /workloads``
    and the callback stream still tell the truth; the raise carries the backend's own reason
    text so the API answers a non-201 that NAMES the cause instead of a false ``spawned`` 201
    over a workload that never came up."""

    def __init__(self, workload_id: str, reason: str) -> None:
        self.workload_id = workload_id
        self.reason = reason
        super().__init__(reason)
