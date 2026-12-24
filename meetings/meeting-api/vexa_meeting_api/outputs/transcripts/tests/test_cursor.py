"""``?since=`` on the transcript reads: a reader that polls with it holds what a full read returns."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from vexa_meeting_api.outputs.transcripts import create_app
from vexa_meeting_api.outputs.transcripts.cursor import RETRACTED_TTL_SEC, Cursor, iso, parse_instant
from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore

H = {"x-user-id": "7"}
URL = "/transcripts/google_meet/abc-defg-hij"


def _ago(seconds: float) -> str:
    return iso(datetime.now(timezone.utc) - timedelta(seconds=seconds))


def _seg(sid, start, text, ago, completed=True):
    return {"segment_id": sid, "start": start, "end": start + 1.0, "text": text, "language": "en",
            "speaker": "A", "completed": completed, "updated_at": _ago(ago)}


@pytest.fixture()
def world():
    store = InMemoryTranscriptStore()
    mid = store.seed_meeting(user_id=7, platform="google_meet", native_meeting_id="abc-defg-hij",
                             status="active", segments=[_seg("s1", 1.0, "one", 600)])
    return store, mid, TestClient(create_app(store, redis=None))


def _merge(held, body):
    if body["resynced"]:
        held.clear()
    held.update({s["segment_id"]: s["text"] for s in body["segments"]})
    for sid in body["retracted_segment_ids"]:
        held.pop(sid, None)


async def test_a_reader_with_the_cursor_ends_up_with_the_full_transcript(world):
    store, mid, client = world
    held: dict = {}

    def poll(since):
        body = client.get(URL, headers=H, params={"since": since}).json()
        _merge(held, body)
        full = client.get(URL, headers=H).json()
        assert held == {s["segment_id"]: s["text"] for s in full["segments"]}
        return body

    # Any old instant starts from the whole transcript.
    body = poll("1970-01-01T00:00:00Z")
    assert body["resynced"] is True
    await store.append_segment(mid, _seg("s2", 2.0, "two", 0, completed=False))
    await store.append_segment(mid, _seg("s1", 1.0, "one, corrected", 0))
    await store.append_segment(mid, _seg("d1", 3.0, "half a sen", 0, completed=False))
    body = poll(body["next_since"])
    assert body["resynced"] is False
    await store.append_segment(mid, _seg("s2", 2.0, "two, confirmed", 0))
    await store.delete_segments(mid, ["d1"])
    body = poll(body["next_since"])
    assert body["retracted_segment_ids"] == ["d1"]
    # A withdrawn id that came back is a segment again, not a withdrawal.
    await store.append_segment(mid, _seg("d1", 3.0, "half a sentence", 0))
    assert poll(body["next_since"])["retracted_segment_ids"] == []


def test_only_what_changed_is_sent(world):
    store, mid, client = world
    store._meetings[mid]["segments"]["s9"] = _seg("s9", 9.0, "fresh", 1)
    # A segment with no change time is always sent.
    store._meetings[mid]["segments"]["old"] = {"segment_id": "old", "start": 0.0, "end": 1.0, "text": "x"}
    for url in (URL, f"/transcripts/by-id/{mid}"):
        body = client.get(url, headers=H, params={"since": _ago(30)}).json()
        assert [s["segment_id"] for s in body["segments"]] == ["old", "s9"]


def test_a_read_without_since_is_unchanged(world):
    _, _, client = world
    body = client.get(URL, headers=H, params={"limit": 2}).json()
    assert not {"next_since", "resynced", "retracted_segment_ids"} & set(body)
    assert "updated_at" not in body["segments"][0]


def test_a_cursor_older_than_the_withdrawals_is_a_full_read(world):
    now = datetime.now(timezone.utc)
    assert Cursor.of(now - timedelta(seconds=RETRACTED_TTL_SEC), now).since is None
    fresh = Cursor.of(now - timedelta(seconds=30), now)
    assert fresh.since and fresh.next_since < now


@pytest.mark.parametrize("bad", ["last tuesday", "", "2026-13-01T00:00:00Z"])
def test_an_unreadable_since_is_refused(world, bad):
    _, _, client = world
    assert client.get(URL, headers=H, params={"since": bad}).status_code == 422


def test_an_instant_reads_as_utc():
    want = datetime(2026, 1, 1, 10, tzinfo=timezone.utc)
    for raw in ("2026-01-01T10:00:00Z", "2026-01-01T10:00:00", "2026-01-01T12:00:00+02:00",
                "2026-01-01T12:00:00 02:00"):
        assert parse_instant(raw) == want


def test_the_cursor_opens_nobody_else_s_meeting(world):
    _, _, client = world
    assert client.get(URL, headers={"x-user-id": "9"}, params={"since": _ago(5)}).status_code == 404
