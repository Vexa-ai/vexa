"""Shared fixtures: `FakeSlim` records every call and returns canned data, so each cookbook verb's calls,
their order and arguments, and its return shape are asserted with zero IO."""
from __future__ import annotations

import pytest


class FakeMeetings:
    SEGMENTS = [{"speaker": "Ann", "start": 0.0, "text": "hello"},
                {"speaker": "Bob", "start": 1.5, "text": "there"}]

    def __init__(self, calls: list) -> None:
        self._calls = calls

    async def send_bot(self, native, *, url, platform="google_meet", bot_name="VexaSlim", language="en"):
        self._calls.append(("send_bot", {"native": native, "url": url, "platform": platform}))
        return {"ok": True, "bot": bot_name}

    async def stop_bot(self, native, *, platform="google_meet"):
        self._calls.append(("stop_bot", {"native": native, "platform": platform}))
        return 200

    async def transcript(self, native, *, platform="google_meet"):
        self._calls.append(("transcript", {"native": native, "platform": platform}))
        return {"segments": self.SEGMENTS} if native != "absent" else None

    async def watch(self, native, *, seconds, platform="google_meet", every=2.0, on_segment=None):
        self._calls.append(("watch", {"native": native, "seconds": seconds, "platform": platform}))
        return self.SEGMENTS


class FakeSlim:
    """Stand-in for `Slim`: a recording client with one ordered call log (`slim.calls`)."""

    def __init__(self) -> None:
        self.calls: list = []
        self.base = "http://fake-gateway"
        self._headers = {"X-API-Key": "fake-key"}
        self.meetings = FakeMeetings(self.calls)

    async def auth_me(self) -> dict:
        self.calls.append(("auth_me", {}))
        return {"user_id": 1, "email": "fake@vexa.ai", "scopes": ["bot"]}

    def names(self) -> list:
        """The ordered method names called."""
        return [name for name, _ in self.calls]

    def last(self, name: str) -> dict:
        """The kwargs of the most recent call to `name`."""
        for n, kw in reversed(self.calls):
            if n == name:
                return kw
        raise AssertionError(f"{name} was never called; calls={self.names()}")


@pytest.fixture
def slim() -> FakeSlim:
    return FakeSlim()
