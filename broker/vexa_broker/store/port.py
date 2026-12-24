"""The credential store port (ADR-0040): what the rest of the broker sees of the place where the keys rest.

The broker writes every credential through `Store`: a versioned key-value store whose values are
JSON objects. A write returns the new version and a receipt id the audit log records; a read names
a version so a credential that was rotated mid-operation is never mixed with its successor.

Retention: a write keeps the new version and the one before it (`KEEP_VERSIONS`) and destroys older
ones, so a superseded secret, refresh token or client secret does not outlive its successor's
successor; `delete` destroys every version of a path.

Nothing here logs or raises a value. A failure is a `StoreUnavailable` carrying a `kind`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional, Protocol

_PATH = re.compile(r"^[A-Za-z0-9_.-]{1,160}(/[A-Za-z0-9_.-]{1,160}){0,3}$")


#: Versions a path keeps: the current one, and the one before it so a reader that started on it can
#: finish while a write lands. Anything older is destroyed by the write that supersedes it.
KEEP_VERSIONS = 2


class StoreUnavailable(Exception):
    """The store could not complete an operation. `kind`: config · transport · integrity · conflict."""

    def __init__(self, kind: str) -> None:
        super().__init__("Credential store unavailable")
        self.kind = kind


@dataclass(frozen=True)
class Record:
    data: dict
    version: int
    receipt: str


class Store(Protocol):
    name: str

    def put(self, path: str, data: dict, *, cas: Optional[int] = None) -> Record: ...

    def get(self, path: str, *, version: Optional[int] = None) -> Optional[Record]: ...

    def delete(self, path: str) -> None: ...

    def healthy(self) -> bool:
        """True when the store answers this broker, or raises ``StoreUnavailable`` naming the kind."""
        ...


def check_path(path: str) -> str:
    if not _PATH.fullmatch(path) or ".." in path.split("/"):
        raise StoreUnavailable("config")
    return path
