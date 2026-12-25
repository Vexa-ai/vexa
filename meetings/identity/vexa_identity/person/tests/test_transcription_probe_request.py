"""The saved-endpoint probe's request carries what the hosted transcription API requires."""
from __future__ import annotations

import httpx

from vexa_shared import outbound_url
from vexa_identity.person import transcription_probe


def test_each_probe_carries_its_own_idempotency_key(monkeypatch):
    """The hosted transcription API answers 400 to a request without an `Idempotency-Key` of 1..255
    characters, before it prices the audio, so a probe without one never sees the 402 it looks for."""
    keys = []

    def answer(request: httpx.Request) -> httpx.Response:
        keys.append(request.headers.get("Idempotency-Key"))
        return httpx.Response(200)

    monkeypatch.setattr(outbound_url, "build_pinned_sync_transport", lambda resolver=None: httpx.MockTransport(answer))
    for _ in range(2):
        assert transcription_probe._status("https://stt.example", "tok") == 200
    assert all(k and len(k) <= 255 for k in keys) and keys[0] != keys[1]


def _answering(monkeypatch, code):
    """Every request the probe sends, answered with `code`."""
    seen = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(code)

    monkeypatch.setattr(outbound_url, "build_pinned_sync_transport", lambda resolver=None: httpx.MockTransport(answer))
    return seen


def _public(host):
    return ["93.184.216.34"]


def test_a_service_fault_is_unreachable_not_ok(monkeypatch):
    _answering(monkeypatch, 503)
    verdict = transcription_probe.probe_endpoint("https://stt.example", "tok", resolver=_public)
    assert verdict["ok"] is False and verdict["kind"] == "unreachable" and verdict["status"] == 503
    assert not transcription_probe.is_config_fault(verdict["kind"])

