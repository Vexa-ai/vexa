"""/health answers, and the process keeps serving, while the STT probe is on the wire."""
from __future__ import annotations

import asyncio
import threading
import time

import httpx
import pytest

from vexa_meeting_api.machinery.infra import declared_settings as cp
from vexa_meeting_api import create_app

HELD_S = 5.0


@pytest.fixture
def held_probe(monkeypatch):
    """A probe that hangs until ``release``; the cache starts with a stale good verdict."""
    calls, started, release = [], threading.Event(), threading.Event()

    def probe(_spec, _env):
        calls.append(threading.get_ident())
        if len(calls) > 1:
            started.set()
            release.wait(HELD_S)
            return {"ok": False, "status": 401, "reason": "unauthorized"}
        return {"ok": True, "status": 400}

    monkeypatch.setattr("vexa_shared.settings_check.check.run_probe", probe)
    cp.forget_probes()
    yield calls, started, release
    release.set()
    cp.forget_probes()


def _expire():
    cp.settings._probes["stt"]["at"] -= 10_000


async def _health(client) -> dict:
    response = await client.get("/health")
    assert response.status_code == 200
    return response.json()["capabilities"]["stt"]


async def _scenario(calls, started, release):
    transport = httpx.ASGITransport(app=create_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        assert (await _health(client))["probe"]["ok"] is True
        _expire()

        t0 = time.monotonic()
        polls = [asyncio.create_task(_health(client)) for _ in range(5)]
        while not started.is_set():
            assert time.monotonic() - t0 < HELD_S, "the probe never started off the loop"
            await asyncio.sleep(0.01)
        rows = await asyncio.gather(*polls)
        assert time.monotonic() - t0 < HELD_S / 2, "a poll waited for the whole probe"
        assert all(r["probe"]["ok"] for r in rows), "the last known rows answer meanwhile"
        assert len(calls) == 2, "concurrent polls share one probe"
        assert threading.get_ident() not in calls

        release.set()
        deadline = time.monotonic() + HELD_S
        while (row := await _health(client))["state"] != cp.MISCONFIGURED:
            assert time.monotonic() < deadline
            await asyncio.sleep(0.01)
        assert row["probe"]["status"] == 401
        assert len(calls) == 2


def test_a_stale_probe_never_holds_health(held_probe):
    asyncio.run(_scenario(*held_probe))
