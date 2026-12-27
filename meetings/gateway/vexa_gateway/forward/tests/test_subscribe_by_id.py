"""A subscribe that names a meeting by its id streams that meeting or none (ws.v1 ``meeting_id``)."""
from __future__ import annotations

import asyncio
import json

import pytest

import vexa_gateway.forward.multiplex as mux
from vexa_gateway.forward.multiplex import _run_multiplex
from conftest import FakeAuthorizer, FakeRedis
from test_multiplex import API_KEY, SUBSCRIBE, _WS

LINK = {"platform": "google_meet", "native_id": "room-1"}
OLD, NEW = 42, 43


class LinkAuthorizer(FakeAuthorizer):
    """A link with two meetings: by the link the newest, by an id that one, as meeting-api answers."""

    def __init__(self, readable=(OLD, NEW), knows_ids=True):
        super().__init__(valid_key=API_KEY)
        self.readable, self.knows_ids, self.asked = list(readable), knows_ids, []

    async def authorize_subscribe(self, api_key, meetings):
        self.asked.append(meetings)
        authorized, errors = [], []
        for m in meetings:
            wanted = m.get("meeting_id") if self.knows_ids else None
            rows = [r for r in self.readable if wanted in (None, r)]
            if rows:
                authorized.append({"platform": m["platform"], "native_id": m["native_meeting_id"],
                                   "user_id": "7", "meeting_id": str(max(rows))})
            else:
                errors.append("not authorized or not found for user")
        return {"authorized": authorized, "errors": errors}


def subscribe(*ids):
    return {"action": "subscribe", "meetings": [{**LINK, "meeting_id": i} for i in ids]}


async def settle(n=30):
    for _ in range(n):
        await asyncio.sleep(0)


async def opened(auth, *frames):
    ws, redis = _WS(inbound=list(frames), api_key=API_KEY, close_when_drained=False), FakeRedis()
    task = asyncio.ensure_future(_run_multiplex(ws, auth, redis))
    await settle()
    return ws, redis, task


async def heard(ws, redis):
    """Which of the two meetings the socket hears now."""
    before = len(ws.sent)
    for row in (OLD, NEW):
        await redis.publish(f"tc:meeting:{row}:mutable", json.dumps({"type": "transcription_segment", "text": str(row)}))
        await settle()
    return [int(f["text"]) for f in ws.sent[before:] if f.get("type") == "transcription_segment"]


def errors_of(ws):
    return [f["error"] for f in ws.sent if f.get("type") == "error"]


@pytest.mark.parametrize("written", [OLD, str(OLD)])
async def test_the_named_meeting_is_streamed_not_the_newest_on_the_link(written):
    ws, redis, task = await opened(LinkAuthorizer(), subscribe(written))
    assert {"type": "subscribed", "meetings": [{**LINK, "meeting_id": OLD}]} in ws.sent
    assert await heard(ws, redis) == [OLD]
    ws.disconnect()
    await task


async def test_without_an_id_the_link_names_the_newest_and_the_ack_is_as_before():
    ws, redis, task = await opened(LinkAuthorizer(), SUBSCRIBE)
    assert {"type": "subscribed", "meetings": [LINK]} in ws.sent
    assert await heard(ws, redis) == [NEW]
    ws.disconnect()
    await task


@pytest.mark.parametrize("auth", [LinkAuthorizer(readable=[NEW]), LinkAuthorizer(knows_ids=False)],
                         ids=["not readable", "a meeting-api that does not know the field"])
async def test_a_meeting_that_cannot_be_opened_is_refused_and_no_other_is_streamed(auth):
    ws, redis, task = await opened(auth, subscribe(OLD))
    assert errors_of(ws) == ["authorization_service_error"]
    assert not [f for f in ws.sent if f.get("type") == "subscribed"]
    assert await heard(ws, redis) == []
    ws.disconnect()
    await task


@pytest.mark.parametrize("bad", [None, "", "abc", "4 2", "-1", "\u0664\u0662", 0, -1, 4.2, True, [OLD], 2**31, "9" * 40])
async def test_an_id_that_cannot_be_read_never_falls_back_to_the_link(bad):
    auth = LinkAuthorizer()
    ws, redis, task = await opened(auth, subscribe(bad))
    assert errors_of(ws) == ["invalid_subscribe_payload"] and auth.asked == []
    assert await heard(ws, redis) == []
    ws.disconnect()
    await task


async def test_one_link_with_two_different_meetings_in_a_subscribe_is_refused():
    for frame in (subscribe(OLD, NEW), {"action": "subscribe", "meetings": [LINK, {**LINK, "meeting_id": OLD}]}):
        ws, redis, task = await opened(LinkAuthorizer(), frame)
        assert errors_of(ws) == ["invalid_subscribe_payload"]
        assert await heard(ws, redis) == []
        ws.disconnect()
        await task


async def test_the_recheck_asks_for_the_named_meeting_and_ends_with_it(monkeypatch):
    monkeypatch.setattr(mux, "WS_REAUTH_INTERVAL_SEC", 0.01)
    auth = LinkAuthorizer()
    ws, redis, task = await opened(auth, subscribe(OLD))
    await asyncio.sleep(0.05)
    assert len(auth.asked) > 1 and all(refs[0]["meeting_id"] == OLD for refs in auth.asked)
    assert await heard(ws, redis) == [OLD]
    auth.readable.remove(OLD)
    await asyncio.sleep(0.05)
    assert "subscription_revoked" in errors_of(ws)
    assert await heard(ws, redis) == []
    ws.disconnect()
    await task


async def account_frames(ws, redis):
    """How many status frames of the account's other meetings the socket gets now."""
    before = len(ws.sent)
    for channel in ("u:7:meetings", "w:ws-team:meetings", "w:ws-new:meetings"):
        await redis.publish(channel, json.dumps({"type": "meeting.status", "meeting": {"id": 99}}))
        await settle()
    return len(ws.sent) - before


async def test_account_status_false_leaves_only_the_subscribed_meetings_frames(monkeypatch):
    monkeypatch.setattr(mux, "WS_REAUTH_INTERVAL_SEC", 0.01)
    auth = LinkAuthorizer()
    auth._user["workspaces"] = ["ws-team"]
    ws, redis, task = await opened(auth)
    assert await account_frames(ws, redis) == 2          # as every socket
    ws.feed({**subscribe(OLD), "account_status": False})
    await settle()
    assert await account_frames(ws, redis) == 0
    auth._user["workspaces"] = ["ws-team", "ws-new"]     # a new membership does not bring them back
    await asyncio.sleep(0.05)
    ws.feed(subscribe(OLD))
    await settle()
    assert await account_frames(ws, redis) == 0
    await redis.publish(f"bm:meeting:{OLD}:status", json.dumps({"type": "meeting.status", "meeting": {"id": OLD}}))
    await settle()
    assert ws.sent[-1]["meeting"] == {"id": OLD} and await heard(ws, redis) == [OLD]
    ws.disconnect()
    await task


async def test_account_status_false_holds_also_when_the_meeting_is_refused():
    ws, redis, task = await opened(LinkAuthorizer(readable=[NEW]), {**subscribe(OLD), "account_status": False})
    assert errors_of(ws) == ["authorization_service_error"] and await account_frames(ws, redis) == 0
    ws.disconnect()
    await task


@pytest.mark.parametrize("bad", [True, None, 0, "false"])
async def test_any_other_account_status_is_refused(bad):
    auth = LinkAuthorizer()
    ws, redis, task = await opened(auth, {**subscribe(OLD), "account_status": bad})
    assert errors_of(ws) == ["invalid_subscribe_payload"] and auth.asked == []
    ws.disconnect()
    await task


async def test_a_later_subscribe_by_the_link_alone_lets_the_name_go(monkeypatch):
    monkeypatch.setattr(mux, "WS_REAUTH_INTERVAL_SEC", 0.01)
    auth = LinkAuthorizer()
    ws, redis, task = await opened(auth, subscribe(NEW))
    ws.feed(SUBSCRIBE)
    await asyncio.sleep(0.05)
    assert "meeting_id" not in auth.asked[-1][0]
    assert await heard(ws, redis) == [NEW]
    ws.feed(subscribe(OLD))
    await settle()
    assert await heard(ws, redis) == [OLD]
    ws.disconnect()
    await task
