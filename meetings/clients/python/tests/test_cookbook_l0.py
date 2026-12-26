"""L0 · Composition — every cookbook verb against a FakeSlim: the right SDK methods, in the right order,
with the right arguments, and the right return shape. No HTTP."""
from __future__ import annotations

import pytest

from vexa_slim import cookbook as cb


async def test_whoami_reads_auth_me(slim):
    me = await cb.whoami(slim)
    assert me["email"] == "fake@vexa.ai"
    assert "auth_me" in slim.names()


async def test_connect_requires_credentials():
    with pytest.raises(ValueError, match="api_key"):
        await cb.connect("http://gw")


async def test_connect_binds_key_and_verifies(monkeypatch):
    seen = {}

    async def fake_whoami(s):
        seen["base"], seen["key"] = s.base, s._headers["X-API-Key"]
        return {"user_id": 1}

    monkeypatch.setattr(cb, "whoami", fake_whoami)
    await cb.connect("http://gw", api_key="k123")
    assert seen == {"base": "http://gw", "key": "k123"}  # bound + verified, no token logic in the cookbook


async def test_bot_on_meeting_with_url_sends_the_bot(slim):
    await cb.bot_on_meeting(slim, "abc-defg-hij", meet_url="https://meet/x")
    assert slim.names() == ["send_bot"]
    assert slim.last("send_bot")["url"] == "https://meet/x"


async def test_bot_on_meeting_without_url_does_nothing(slim):
    out = await cb.bot_on_meeting(slim, "abc")
    assert slim.names() == []
    assert out["sent"] is False


async def test_listen_to_meeting_sends_the_bot_then_follows_the_transcript(slim):
    out = await cb.listen_to_meeting(slim, "abc", seconds=1.0, meet_url="https://meet/x", platform="teams")
    assert slim.names() == ["send_bot", "watch"]
    assert [s["text"] for s in out] == ["hello", "there"]
    assert slim.last("watch") == {"native": "abc", "seconds": 1.0, "platform": "teams"}


async def test_read_transcript_returns_segments_or_nothing(slim):
    assert len(await cb.read_transcript(slim, "abc")) == 2
    assert await cb.read_transcript(slim, "absent") == []
