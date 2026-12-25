"""Where each workload's spec and status are kept, so the Runtime can list them. One port, two adapters:
memory, which the runtime service uses and a restart empties, and Redis, which a fresh process over the
same Redis reads back.

The owner is what a quota counts against. A runtime.v1 spec has no owner field, so a resolver takes it
from the spec (by default the `VEXA_OWNER` env entry) and it is kept on the record."""
from __future__ import annotations

import json
from typing import Callable, Optional, Protocol

from vexa_runtime.spec.shapes import WorkloadSpec, WorkloadStatus


def default_owner(spec: WorkloadSpec) -> str:
    """The owner of a spec: its `VEXA_OWNER` env entry, else the empty owner."""
    return spec.env.get("VEXA_OWNER", "")


class WorkloadRecord:
    """A workload as stored: its spec, its status and the owner its quota counts against."""

    __slots__ = ("spec", "status", "owner")

    def __init__(self, spec: WorkloadSpec, status: WorkloadStatus, owner: str) -> None:
        self.spec = spec
        self.status = status
        self.owner = owner

    def to_json(self) -> str:
        return json.dumps(
            {
                "spec": self.spec.model_dump(exclude_none=True),
                "status": self.status.model_dump(exclude_none=True),
                "owner": self.owner,
            }
        )

    @classmethod
    def from_json(cls, raw: str) -> "WorkloadRecord":
        d = json.loads(raw)
        return cls(
            spec=WorkloadSpec.model_validate(d["spec"]),
            status=WorkloadStatus.model_validate(d["status"]),
            owner=d.get("owner", ""),
        )


class WorkloadStore(Protocol):
    """The port."""

    def set(self, record: WorkloadRecord) -> None: ...
    def get(self, workload_id: str) -> Optional[WorkloadRecord]: ...
    def list(self) -> list[WorkloadRecord]: ...
    def delete(self, workload_id: str) -> None: ...
    def count_for_owner(self, owner: str) -> int:
        """Count active (non-terminal) workloads belonging to `owner` — the quota axis."""
        ...


# States that no longer occupy a quota slot.
_TERMINAL = {"stopped", "destroyed"}


def _is_active(record: WorkloadRecord) -> bool:
    return record.status.state.value not in _TERMINAL


class InMemoryStore:
    """A dict. One process; lost on restart."""

    def __init__(self) -> None:
        self._records: dict[str, WorkloadRecord] = {}

    def set(self, record: WorkloadRecord) -> None:
        self._records[record.spec.workloadId] = record

    def get(self, workload_id: str) -> Optional[WorkloadRecord]:
        return self._records.get(workload_id)

    def list(self) -> list[WorkloadRecord]:
        return list(self._records.values())

    def delete(self, workload_id: str) -> None:
        self._records.pop(workload_id, None)

    def count_for_owner(self, owner: str) -> int:
        return sum(1 for r in self._records.values() if r.owner == owner and _is_active(r))


def as_text(value) -> str:
    """A value Redis returned, as text: bytes are decoded, text is returned as it is."""
    return value.decode() if isinstance(value, (bytes, bytearray)) else value


class RedisStore:
    """One JSON value per workload under `prefix`. A fresh process over the same Redis reads back what
    ran before. The client may answer with text or with bytes."""

    KEY_PREFIX = "runtime:workload:"

    def __init__(self, redis, prefix: str = KEY_PREFIX) -> None:
        self._r = redis
        self._prefix = prefix

    def _key(self, workload_id: str) -> str:
        return f"{self._prefix}{workload_id}"

    def set(self, record: WorkloadRecord) -> None:
        self._r.set(self._key(record.spec.workloadId), record.to_json())

    def get(self, workload_id: str) -> Optional[WorkloadRecord]:
        raw = self._r.get(self._key(workload_id))
        if raw is None:
            return None
        return WorkloadRecord.from_json(as_text(raw))

    def list(self) -> list[WorkloadRecord]:
        records: list[WorkloadRecord] = []
        for key in self._r.scan_iter(match=f"{self._prefix}*"):
            raw = self._r.get(key)
            if raw is None:
                continue
            records.append(WorkloadRecord.from_json(as_text(raw)))
        return records

    def delete(self, workload_id: str) -> None:
        self._r.delete(self._key(workload_id))

    def count_for_owner(self, owner: str) -> int:
        count = 0
        for key in self._r.scan_iter(match=f"{self._prefix}*"):
            raw = self._r.get(key)
            if raw is None:
                continue
            record = WorkloadRecord.from_json(as_text(raw))
            if record.owner == owner and _is_active(record):
                count += 1
        return count


OwnerResolver = Callable[[WorkloadSpec], str]
