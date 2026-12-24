"""What the tests of ``POST /bots`` share: the route over the stand-ins, its caller, and what a bot was given."""
from __future__ import annotations

import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vexa_meeting_api.bots.spawn import build_router
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo

SECRET = "test-admin-token"
USER = 7
HEADERS = {"x-user-id": str(USER)}


def bots_client(repo=None, runtime=None):
    app = FastAPI()
    app.include_router(build_router(repo or InMemoryMeetingRepo(), runtime or FakeRuntimeClient()))
    return TestClient(app)


def spawn_env(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-test")


def spawned_invocation(runtime) -> dict:
    """The invocation the spawn actually handed the runtime (BOT_CONFIG)."""
    return json.loads(runtime.specs[0]["env"]["BOT_CONFIG"])
