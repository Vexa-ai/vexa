"""The saved-endpoint probe's request carries what the hosted transcription API requires."""
from __future__ import annotations

import asyncio
import time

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

    monkeypatch.setattr(outbound_url, "build_pinned_transport", lambda resolver=None: httpx.MockTransport(answer))
    for _ in range(2):
        assert asyncio.run(transcription_probe._status("https://stt.example", "tok")) == 200
    assert all(k and len(k) <= 255 for k in keys) and keys[0] != keys[1]


def _answering(monkeypatch, code):
    """Every request the probe sends, answered with `code`."""
    seen = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(code)

    monkeypatch.setattr(outbound_url, "build_pinned_transport", lambda resolver=None: httpx.MockTransport(answer))
    return seen


def _public(host):
    return ["93.184.216.34"]


def _verdict(resolver=_public):
    return asyncio.run(transcription_probe.probe_endpoint("https://stt.example", "tok", resolver=resolver))


def test_a_service_fault_is_unreachable_not_ok(monkeypatch):
    _answering(monkeypatch, 503)
    verdict = _verdict()
    assert verdict["ok"] is False and verdict["kind"] == "unreachable" and verdict["status"] == 503
    assert not transcription_probe.is_config_fault(verdict["kind"])


def test_a_host_that_does_not_resolve_is_unreachable(monkeypatch):
    seen = _answering(monkeypatch, 200)
    assert _verdict(lambda host: [])["kind"] == "unreachable"
    assert seen == []


def test_the_whole_check_ends_at_its_time_limit(monkeypatch):
    async def answer(request):
        await asyncio.sleep(5)
        return httpx.Response(200)

    monkeypatch.setattr(outbound_url, "build_pinned_transport", lambda resolver=None: httpx.MockTransport(answer))
    monkeypatch.setattr(transcription_probe, "PROBE_TIMEOUT_S", 0.2)
    started = time.monotonic()
    assert _verdict()["kind"] == "unreachable"
    assert time.monotonic() - started < 2


def test_the_status_is_taken_and_the_body_left(monkeypatch):
    read = []

    async def body():
        for n in range(50):
            read.append(n)
            yield b"x" * 1024

    async def answer(request):
        return httpx.Response(200, content=body())

    monkeypatch.setattr(outbound_url, "build_pinned_transport", lambda resolver=None: httpx.MockTransport(answer))
    assert _verdict() == {"ok": True}
    assert read == []
