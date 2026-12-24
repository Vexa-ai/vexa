"""Shared eval fixtures: the lifecycle.v1 goldens + a fake webhook receiver + fakeredis.

All autonomous — no docker, no meeting, no network. The lifecycle goldens are loaded BY
PATH from the sealed contract (the seam, P8); the webhook receiver is an in-memory async
callable that records every delivery; the redis is `fakeredis.aioredis` (no server).
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

import pytest

# The suite runs as a dev stack: every switchable feature on (`VEXA_FEATURES=all`), so the bot-account
# routes are served. vexa_meeting_api/bots/bot_accounts/tests/test_feature_switch.py sets or clears it to test the release default.
os.environ.setdefault("VEXA_FEATURES", "all")


@pytest.fixture(autouse=True)
def _stt_configured(monkeypatch):
    """CC4 baseline: the product transcribes by default, so the suite runs as a TRANSCRIPTION-configured
    deployment — STT creds present → a default `transcribe_enabled=true` spawn is served (not 503). A test
    for the UNCONFIGURED case clears these explicitly (`monkeypatch.delenv`)."""
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "http://stt.test/transcribe")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "test-stt-token")


@pytest.fixture(autouse=True)
def _meeting_hosts_resolve_publicly(monkeypatch):
    """No network: every meeting host resolves to one public address, so a spawn's meeting-host
    rule (bots.spawn.meeting_host) decides on the host name alone. A test of the DNS half sets its
    own resolver (``monkeypatch.setattr(meeting_host, "resolver", ...)``)."""
    from vexa_meeting_api.bots.spawn import meeting_host

    monkeypatch.setattr(meeting_host, "resolver", lambda host: ["93.184.215.14"])


@pytest.fixture(autouse=True)
def _saved_stt_endpoint_answers_ok(monkeypatch):
    """No network: a Settings-saved STT endpoint's pre-spawn probe answers ok and the verdict
    cache starts empty. vexa_meeting_api/bots/spawn/tests/test_saved_endpoint_gate.py replaces the stub per test."""
    from vexa_meeting_api.bots.spawn import saved_stt_probe

    saved_stt_probe.reset_cache()
    monkeypatch.setattr(saved_stt_probe, "_probe", lambda url, token, model: {"ok": True, "kind": None, "status": 200})
    yield
    saved_stt_probe.reset_cache()


# --- lifecycle.v1 goldens (the seam) ---------------------------------------------------

def _repo_root() -> Path:
    rel = Path("meetings") / "shared" / "contracts" / "lifecycle.v1"
    for parent in Path(__file__).resolve().parents:
        if (parent / rel).is_dir():
            return parent
    raise FileNotFoundError("monorepo root with meetings/shared/contracts/lifecycle.v1 not found")


def _golden_dir() -> Path:
    return _repo_root() / "meetings" / "shared" / "contracts" / "lifecycle.v1" / "golden"


def load_golden(name: str) -> Dict[str, Any]:
    """Load a lifecycle.v1 golden by `LifecycleEvent.<case>` stem."""
    return json.loads((_golden_dir() / f"{name}.json").read_text())


# --- ws.v1 golden (the SHARED user-channel meeting.status contract) ---------------------
# Producer (meeting-api) and both consumers (gateway, terminal) pin to this ONE sealed frame:
#   meetings/shared/contracts/ws.v1/golden/MeetingStatus.scheduled.json
# _repo_root() resolves to .../vexa-ei/core (it locates `meetings/shared/contracts/lifecycle.v1`),
# so the gateway lane is `meetings/shared/contracts/ws.v1` from there.

def _ws_golden_path(name: str) -> Path:
    return _repo_root() / "meetings" / "shared" / "contracts" / "ws.v1" / "golden" / f"{name}.json"


def load_ws_golden(name: str = "MeetingStatus.scheduled") -> Dict[str, Any]:
    """Load a ws.v1 golden frame by stem (default the user-scoped meeting.status frame)."""
    return json.loads(_ws_golden_path(name).read_text())


@pytest.fixture
def goldens() -> Dict[str, Dict[str, Any]]:
    """Every lifecycle.v1 golden, keyed by case (e.g. 'joining', 'active')."""
    out: Dict[str, Dict[str, Any]] = {}
    for p in sorted(_golden_dir().glob("LifecycleEvent.*.json")):
        case = p.stem.split(".", 1)[1]
        out[case] = json.loads(p.read_text())
    return out


# --- fake webhook receiver -------------------------------------------------------------

@dataclass
class FakeReceiver:
    """An in-memory webhook receiver. `respond` decides the status code per call.

    Records (url, body bytes, headers) of every delivery so the eval can recompute the
    HMAC and assert what was/wasn't delivered. The default responds 200; tests can set
    `.next_codes` to script a 500-then-200 sequence (the retry path).
    """

    default_code: int = 200
    next_codes: List[int] = field(default_factory=list)
    received: List[Dict[str, Any]] = field(default_factory=list)

    async def __call__(self, url: str, body: bytes, headers: Dict[str, str]) -> "FakeResponse":
        code = self.next_codes.pop(0) if self.next_codes else self.default_code
        self.received.append({"url": url, "body": body, "headers": dict(headers), "code": code})
        return FakeResponse(code)


@dataclass
class FakeResponse:
    status_code: int


@pytest.fixture
def receiver() -> FakeReceiver:
    return FakeReceiver()


# --- fakeredis -------------------------------------------------------------------------

@pytest.fixture
async def fake_redis():
    """An async fakeredis client (no server). Flushed per test."""
    import fakeredis.aioredis as fakeaio

    client = fakeaio.FakeRedis(decode_responses=True)
    try:
        yield client
    finally:
        await client.flushall()
        await client.aclose()
