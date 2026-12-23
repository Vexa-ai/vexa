"""The saved-endpoint probe's request carries what the hosted transcription API requires."""
from __future__ import annotations

import httpx

from vexa_identity import outbound_url as ssrf
from vexa_identity.person import transcription_probe


def test_each_probe_carries_its_own_idempotency_key(monkeypatch):
    """The hosted transcription API answers 400 to a request without an `Idempotency-Key` of 1..255
    characters, before it prices the audio, so a probe without one never sees the 402 it looks for."""
    keys = []

    def answer(request: httpx.Request) -> httpx.Response:
        keys.append(request.headers.get("Idempotency-Key"))
        return httpx.Response(200)

    monkeypatch.setattr(ssrf, "build_pinned_sync_transport", lambda resolver=None: httpx.MockTransport(answer))
    for _ in range(2):
        assert transcription_probe._status("https://stt.example", "tok") == 200
    assert all(k and len(k) <= 255 for k in keys) and keys[0] != keys[1]
