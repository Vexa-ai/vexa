"""The collector's 3 HTTP routes, conforming to the SEALED api.v1 shapes (loaded BY PATH).

Drives ``create_app`` over the in-memory fakes, OFFLINE (TestClient, no docker, no DB):
  * GET /transcripts/{platform}/{native_meeting_id} → 200 + api.v1 TranscriptionResponse (owned),
    404 (not owned / not found);
  * GET /meetings → 200 + api.v1 MeetingListResponse (filtered by status/platform/limit/offset);
  * POST /ws/authorize-subscribe → the gateway /ws authorizer shape
    {authorized:[{platform,native_id,user_id,meeting_id}], errors:[]};
  * fail-closed: a request with no x-user-id (the header the gateway injects) → 401.
"""
from __future__ import annotations

from fastapi.testclient import TestClient

from vexa_meeting_api.outputs.transcripts import create_app
from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore

from doubles.public_api_contract import assert_api_conforms

USER = 7
GATEWAY_HEADERS = {"x-user-id": str(USER)}


def _seeded():
    store = InMemoryTranscriptStore()
    mid = store.seed_meeting(
        user_id=USER, platform="google_meet", native_meeting_id="abc-defg-hij",
        status="active", constructed_meeting_url="https://meet.google.com/abc-defg-hij",
        segments=[{
            "segment_id": "ch-0:1:a", "start": 1.0, "end": 2.5, "text": "This is Anna.",
            "language": "en", "speaker": "spk-Anna", "completed": True,
        }],
    )
    return store, mid


def test_get_transcript_conforms():
    store, _ = _seeded()
    client = TestClient(create_app(store, redis=None))
    r = client.get("/transcripts/google_meet/abc-defg-hij", headers=GATEWAY_HEADERS)
    assert r.status_code == 200, r.text
    body = r.json()
    assert_api_conforms("TranscriptionResponse", body)
    assert body["id"] >= 1
    assert body["platform"] == "google_meet"
    assert [s["text"] for s in body["segments"]] == ["This is Anna."]


def test_get_transcript_not_found_is_404():
    store, _ = _seeded()
    client = TestClient(create_app(store, redis=None))
    r = client.get("/transcripts/google_meet/does-not-exist", headers=GATEWAY_HEADERS)
    assert r.status_code == 404


def test_get_transcript_other_user_is_404():
    """OWNERSHIP: another user's key cannot read this meeting (not-found, not leaked)."""
    store, _ = _seeded()
    client = TestClient(create_app(store, redis=None))
    r = client.get("/transcripts/google_meet/abc-defg-hij", headers={"x-user-id": "999"})
    assert r.status_code == 404


def test_get_meetings_conforms():
    store, _ = _seeded()
    store.seed_meeting(user_id=USER, platform="zoom", native_meeting_id="99887766",
                       status="completed", created_at="2026-06-20T10:00:00Z")
    client = TestClient(create_app(store, redis=None))
    r = client.get("/meetings", headers=GATEWAY_HEADERS)
    assert r.status_code == 200, r.text
    body = r.json()
    assert_api_conforms("MeetingListResponse", body)
    assert len(body["meetings"]) == 2
    # #1222: the live (non-terminal) meeting pins above the newer-created terminal row —
    # the list orders by (non-terminal pin, event time), not created_at recency.
    assert body["meetings"][0]["platform"] == "google_meet"
    assert body["meetings"][1]["platform"] == "zoom"


def test_get_meetings_filters():
    store, _ = _seeded()
    store.seed_meeting(user_id=USER, platform="zoom", native_meeting_id="99887766",
                       status="completed", created_at="2026-06-20T10:00:00Z")
    client = TestClient(create_app(store, redis=None))
    r = client.get("/meetings", headers=GATEWAY_HEADERS, params={"platform": "zoom"})
    body = r.json()
    assert_api_conforms("MeetingListResponse", body)
    assert [m["platform"] for m in body["meetings"]] == ["zoom"]

    r2 = client.get("/meetings", headers=GATEWAY_HEADERS, params={"limit": 1})
    assert len(r2.json()["meetings"]) == 1


def test_get_meetings_can_exclude_planned_rows_before_pagination():
    store, _ = _seeded()
    store.seed_meeting(user_id=USER, platform="google_meet", native_meeting_id="future",
                       status="scheduled", created_at="2026-08-14T22:00:00Z")
    store.seed_meeting(user_id=USER, platform="unknown", native_meeting_id="",
                       status="idle", created_at="2026-08-14T21:00:00Z")
    client = TestClient(create_app(store, redis=None))

    response = client.get(
        "/meetings", headers=GATEWAY_HEADERS,
        params={"exclude_planned": "true", "limit": 1},
    )

    assert response.status_code == 200, response.text
    assert [meeting["status"] for meeting in response.json()["meetings"]] == ["active"]


def test_get_meetings_empty_for_other_user_conforms():
    store, _ = _seeded()
    client = TestClient(create_app(store, redis=None))
    r = client.get("/meetings", headers={"x-user-id": "999"})
    assert r.status_code == 200
    body = r.json()
    assert_api_conforms("MeetingListResponse", body)
    assert body["meetings"] == []


def test_ws_authorize_subscribe_authorizes_owned_meeting():
    store, mid = _seeded()
    client = TestClient(create_app(store, redis=None))
    r = client.post(
        "/ws/authorize-subscribe",
        headers=GATEWAY_HEADERS,
        json={"meetings": [{"platform": "google_meet", "native_meeting_id": "abc-defg-hij"}]},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["errors"] == []
    assert len(body["authorized"]) == 1
    auth = body["authorized"][0]
    # The EXACT shape gateway _run_multiplex reads (platform/native_id/user_id/meeting_id).
    assert auth["platform"] == "google_meet"
    assert auth["native_id"] == "abc-defg-hij"
    assert auth["user_id"] == str(USER)
    assert auth["meeting_id"] == str(mid)


def test_ws_authorize_subscribe_rejects_unowned():
    store, _ = _seeded()
    client = TestClient(create_app(store, redis=None))
    r = client.post(
        "/ws/authorize-subscribe",
        headers=GATEWAY_HEADERS,
        json={"meetings": [{"platform": "zoom", "native_meeting_id": "never-seen"}]},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["authorized"] == []
    assert len(body["errors"]) == 1


def test_ws_authorize_subscribe_by_id_answers_with_that_meeting_or_none():
    from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore

    store = InMemoryTranscriptStore()
    link = {"platform": "google_meet", "native_meeting_id": "abc-defg-hij"}
    older, newer = (store.seed_meeting(user_id=USER, **link) for _ in range(2))
    foreign = store.seed_meeting(user_id=USER + 1, **link)
    client = TestClient(create_app(store, redis=None))

    def ask(**ref):
        body = client.post("/ws/authorize-subscribe", headers=GATEWAY_HEADERS, json={"meetings": [{**link, **ref}]}).json()
        assert len(body["authorized"]) + len(body["errors"]) == 1
        return [int(a["meeting_id"]) for a in body["authorized"]]

    assert ask() == [newer]
    assert ask(meeting_id=older) == [older]
    assert ask(meeting_id=foreign) == []
    assert ask(meeting_id=older, native_meeting_id="another-link") == []
    for bad in (None, 0, -1, True, str(older), 2**31, [older]):
        assert ask(meeting_id=bad) == [], bad


async def test_a_viewer_of_one_meeting_on_a_link_is_named_no_other_by_id():
    from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore

    store = InMemoryTranscriptStore()
    shared = store.seed_meeting(user_id=7, platform="google_meet", native_meeting_id="abc-defg-hij",
                                data={"transcript_viewers": [9]})
    later = store.seed_meeting(user_id=7, platform="google_meet", native_meeting_id="abc-defg-hij", status="active")
    assert await store.authorize_subscribe(9, "google_meet", "abc-defg-hij", meeting_id=shared) == shared
    assert await store.authorize_subscribe(9, "google_meet", "abc-defg-hij", meeting_id=later) is None


async def test_a_link_used_for_two_meetings_a_viewer_may_read_names_the_newest():
    from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore

    store = InMemoryTranscriptStore()
    older, newer = (store.seed_meeting(user_id=7, platform="google_meet", native_meeting_id="abc-defg-hij",
                                       data={"transcript_viewers": [9]}) for _ in range(2))
    assert older < newer
    assert await store.authorize_subscribe(9, "google_meet", "abc-defg-hij") == newer


async def test_a_link_names_the_meeting_a_bot_is_in_before_a_newer_one():
    from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore

    store = InMemoryTranscriptStore()
    link = {"platform": "google_meet", "native_meeting_id": "abc-defg-hij", "data": {"transcript_viewers": [9]}}
    now = store.seed_meeting(user_id=7, status="active", **link)
    ended = store.seed_meeting(user_id=7, status="completed", **link)
    planned = store.seed_meeting(user_id=8, status="scheduled", **link)
    for reader in (7, 9):
        assert await store.authorize_subscribe(reader, "google_meet", "abc-defg-hij") == now
    assert (await store.get_transcript(7, "google_meet", "abc-defg-hij"))["id"] == now
    assert now < ended < planned
    store._meetings[now]["status"] = "completed"
    assert await store.authorize_subscribe(7, "google_meet", "abc-defg-hij") == ended
    assert await store.authorize_subscribe(9, "google_meet", "abc-defg-hij") == planned


async def test_a_deleted_meeting_on_a_link_gives_way_to_one_the_viewer_may_read():
    from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore

    store = InMemoryTranscriptStore()
    gone = {"artifact_deletion": {"state": "completed"}}
    store.seed_meeting(user_id=9, platform="google_meet", native_meeting_id="abc-defg-hij", data=gone)
    shared = store.seed_meeting(user_id=7, platform="google_meet", native_meeting_id="abc-defg-hij",
                                data={"transcript_viewers": [9]})
    store.seed_meeting(user_id=7, platform="google_meet", native_meeting_id="abc-defg-hij",
                       data={"transcript_viewers": [9], **gone})
    assert await store.authorize_subscribe(9, "google_meet", "abc-defg-hij") == shared


async def test_a_shared_meeting_reads_by_its_link_behind_many_newer_ones():
    from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore
    from vexa_meeting_api.outputs.transcripts.read import TranscriptReads

    store = InMemoryTranscriptStore()
    shared = {"transcript_viewers": [9]}
    old = store.seed_meeting(user_id=7, platform="google_meet", native_meeting_id="old-link", data=shared)
    for i in range(51):
        store.seed_meeting(user_id=7, platform="google_meet", native_meeting_id=f"link-{i}", data=dict(shared))
    doc = await TranscriptReads(store, lambda *a, **k: {}).room_transcript(9, "google_meet", "old-link", None, "test")
    assert doc["id"] == old


async def test_a_link_whose_own_meeting_was_deleted_reads_the_one_shared_with_the_caller():
    from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore
    from vexa_meeting_api.outputs.transcripts.read import TranscriptReads

    store = InMemoryTranscriptStore()
    store.seed_meeting(user_id=9, platform="google_meet", native_meeting_id="room-x",
                       data={"artifact_deletion": {"state": "completed"}})
    shared = store.seed_meeting(user_id=7, platform="google_meet", native_meeting_id="room-x",
                                data={"transcript_viewers": [9]})
    doc = await TranscriptReads(store, lambda *a, **k: {}).room_transcript(9, "google_meet", "room-x", None, "test")
    assert doc["id"] == shared


async def test_an_owner_whose_newest_meeting_on_a_link_was_deleted_reads_the_one_before_as_their_own():
    from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore
    from vexa_meeting_api.outputs.transcripts.read import TranscriptReads

    store = InMemoryTranscriptStore()
    before = store.seed_meeting(user_id=7, platform="google_meet", native_meeting_id="weekly")
    store.seed_meeting(user_id=7, platform="google_meet", native_meeting_id="weekly",
                       data={"artifact_deletion": {"state": "completed"}})
    doc, owned = await TranscriptReads(store, lambda *a, **k: {}).room_transcript_owned(
        7, "google_meet", "weekly", None, "test")
    assert (doc["id"], owned) == (before, True)


async def test_a_link_whose_only_meeting_was_deleted_answers_410():
    from fastapi import HTTPException

    from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore
    from vexa_meeting_api.outputs.transcripts.read import TranscriptReads

    store = InMemoryTranscriptStore()
    store.seed_meeting(user_id=7, platform="google_meet", native_meeting_id="room-y",
                       data={"transcript_viewers": [9], "artifact_deletion": {"state": "completed"}})
    try:
        await TranscriptReads(store, lambda *a, **k: {}).room_transcript(9, "google_meet", "room-y", None, "test")
    except HTTPException as e:
        assert e.status_code == 410
    else:
        raise AssertionError("a deleted meeting was read")


def test_ws_authorize_subscribe_empty_list_is_422():
    store, _ = _seeded()
    client = TestClient(create_app(store, redis=None))
    r = client.post("/ws/authorize-subscribe", headers=GATEWAY_HEADERS, json={"meetings": []})
    assert r.status_code == 422


def test_routes_fail_closed_without_user_identity():
    """AUTH-NEGATIVE: no x-user-id (the gateway-injected identity) → 401 on every client route."""
    store, _ = _seeded()
    client = TestClient(create_app(store, redis=None))
    assert client.get("/transcripts/google_meet/abc-defg-hij").status_code == 401
    assert client.get("/meetings").status_code == 401
    assert client.post(
        "/ws/authorize-subscribe",
        json={"meetings": [{"platform": "google_meet", "native_meeting_id": "abc-defg-hij"}]},
    ).status_code == 401
