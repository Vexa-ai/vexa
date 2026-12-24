"""L1 · Client ⇄ gateway contract — the real `Slim` SDK over a fake HTTP transport.

A real `Slim` makes real httpx requests, but an `httpx.MockTransport` answers them with canned api.v1
responses and records what went out: the METHOD + PATH, the body, and how the response is read.
"""
from __future__ import annotations

import json

import httpx
import pytest

from vexa_slim import cli, config
from vexa_slim import cookbook as cb
from vexa_slim.client import Slim

SEG = {"speaker": "Ann", "start": 0.0, "text": "hel"}


class Wire:
    """Routes (METHOD, PATH) → a canned api.v1 response, recording every request for assertion."""

    def __init__(self) -> None:
        self.seen: list[httpx.Request] = []
        self.transcripts = [{"segments": [SEG]}]
        self.status: dict = {}   # (METHOD, PATH) → a status other than 200
        self._routes = {
            ("GET", "/auth/me"): {"user_id": 1, "email": "ann@acme.test"},
            ("POST", "/bots"): {"ok": True},
            ("DELETE", "/bots/google_meet/abc"): {"ok": True},
        }

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        if (request.method, request.url.path) == ("GET", "/transcripts/google_meet/abc"):
            doc = self.transcripts.pop(0) if len(self.transcripts) > 1 else self.transcripts[0]
            return httpx.Response(200, json=doc)
        body = self._routes.get((request.method, request.url.path))
        if body is None:
            return httpx.Response(404, json={"detail": "no route"})
        return httpx.Response(self.status.get((request.method, request.url.path), 200), json=body)

    def lines(self) -> list:
        return [f"{r.method} {r.url.path}" for r in self.seen]


@pytest.fixture
def wire(monkeypatch) -> Wire:
    """Make every `httpx.AsyncClient` the client opens route through our MockTransport."""
    w = Wire()
    transport = httpx.MockTransport(w.handler)
    real = httpx.AsyncClient

    def patched(*args, **kwargs):
        kwargs["transport"] = transport
        return real(*args, **kwargs)

    monkeypatch.setattr("vexa_slim.client.httpx.AsyncClient", patched)
    return w


@pytest.fixture
def slim() -> Slim:
    return Slim("http://gw", "test-key")


async def test_bot_on_meeting_wire(wire, slim):
    await cb.bot_on_meeting(slim, "abc", meet_url="https://meet/x")
    assert wire.lines() == ["POST /bots"]
    body = json.loads(wire.seen[0].content)
    assert (body["native_meeting_id"], body["meeting_url"]) == ("abc", "https://meet/x")
    assert wire.seen[0].headers["X-API-Key"] == "test-key"


async def test_stop_bot_wire(wire, slim):
    assert await slim.meetings.stop_bot("abc") == 200
    assert wire.lines() == ["DELETE /bots/google_meet/abc"]


async def test_a_refused_stop_exits_non_zero(wire, slim, capsys):
    wire.status[("DELETE", "/bots/google_meet/abc")] = 500
    assert await cli._dispatch(cli.parse_args(["stop-bot", "abc"]), slim) == 1
    assert "HTTP 500" in capsys.readouterr().err


async def test_a_stop_of_a_meeting_the_key_does_not_have_says_so(wire, slim, capsys):
    assert await cli._dispatch(cli.parse_args(["stop-bot", "other"]), slim) == 1
    err = capsys.readouterr().err
    assert "no meeting google_meet/other" in err and "may still be in the meeting" not in err


async def test_a_meeting_the_account_does_not_have_reads_as_none(wire, slim):
    assert await slim.meetings.transcript("other") is None


async def test_watch_reports_new_and_changed_segments_once(wire, slim):
    done = {**SEG, "text": "hello"}
    more = {"speaker": "Bob", "start": 1.0, "text": "there"}
    wire.transcripts = [{"segments": [SEG]}, {"segments": [SEG]}, {"segments": [done, more]}]
    heard: list = []
    out = await slim.meetings.watch("abc", seconds=0.05, every=0.001,
                                    on_segment=lambda s: heard.append(s["text"]))
    assert heard == ["hel", "hello", "there"]
    assert out == [done, more]


async def test_the_client_calls_no_path_the_gateway_does_not_serve(wire, slim, capsys):
    """Every command, over the wire: identity, bots and transcripts, and nothing else."""
    for argv in (["whoami"], ["run", "abc", "--seconds", "0", "--send-bot", "https://meet/x"],
                 ["watch", "abc", "--seconds", "0"], ["transcript", "abc"],
                 ["send-bot", "abc", "--url", "https://meet/x"], ["stop-bot", "abc"]):
        assert await cli._dispatch(cli.parse_args(argv), slim) == 0, argv
    assert set(wire.lines()) == {"GET /auth/me", "POST /bots", "GET /transcripts/google_meet/abc",
                                 "DELETE /bots/google_meet/abc"}


async def test_login_saves_the_key_and_keeps_the_other_lines(wire, monkeypatch, tmp_path, capsys):
    env = tmp_path / ".env.local"
    env.write_text("GATEWAY_URL=http://gw\nVEXA_API_KEY=old\n")
    monkeypatch.setattr(config, "ENV_FILE", env)
    monkeypatch.setenv("GATEWAY_URL", "http://gw")
    monkeypatch.setenv("VEXA_API_KEY", "unused")
    assert await cli._login(cli.parse_args(["login", "--api-key", "new"])) == 0
    assert env.read_text() == "GATEWAY_URL=http://gw\nVEXA_API_KEY=new\n"
