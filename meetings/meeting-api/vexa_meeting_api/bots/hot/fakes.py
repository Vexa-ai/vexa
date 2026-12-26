"""A stand-in for a deployment's storage, so hot bots run alone."""
from __future__ import annotations

from typing import Optional


class FakeHotSource:
    """Objects by key, in ``content``. A value that is an exception is raised, as a storage outage would.
    The keys read are kept under ``content["reads"]``."""

    def __init__(self, content: dict) -> None:
        self.content = content

    def read(self, key: str) -> Optional[bytes]:
        self.content.setdefault("reads", []).append(key)
        value = self.content.get(key)
        if isinstance(value, Exception):
            raise value
        return value

    def link(self, key: str) -> str:
        return f"https://s.example/b/{key}?sig"
