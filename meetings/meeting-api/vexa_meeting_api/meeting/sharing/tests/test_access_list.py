"""Sharing a meeting: the owner sees who can read it and takes access back (deny tests, P20).

Offline over the in-memory fakes, driving the SHIPPED routes. Three people throughout:
OWNER shares, INVITEE is invited, OUTSIDER is never invited. Every read path is checked for the
outsider (nothing, live or after), for a removed invitee (loses it at once), and for the owner-only
management routes (an invitee cannot list, revoke, remove or change settings).
"""
from __future__ import annotations

import asyncio

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vexa_meeting_api.outputs.transcripts import create_app
from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore
from vexa_meeting_api.outputs.recordings import build_router, upload_chunk
from vexa_meeting_api.outputs.recordings.fakes import InMemoryRecordingRepo, InMemoryStorage

OWNER, INVITEE, OUTSIDER = 7, 8, 9
INVITEE_EMAIL = "invitee@example.test"
PLAT, NID = "google_meet", "abc-defg-hij"


def _h(uid, email=None):
    h = {"x-user-id": str(uid)}
    if email:
        h["x-user-email"] = email
    return h


def _setup(status="active"):
    store = InMemoryTranscriptStore()
    mid = store.seed_meeting(user_id=OWNER, platform=PLAT, native_meeting_id=NID, status=status,
                             segments=[{"segment_id": "s1", "text": "hello", "speaker": "A"}])
    return store, mid, TestClient(create_app(store, redis=None))


def _invite(client, mid, email=INVITEE_EMAIL):
    r = client.post(f"/meetings/{mid}/share",
                    json={"mode": "restricted", "allowed_emails": [email]}, headers=_h(OWNER))
    assert r.status_code == 200
    return r.json()


def _can_read(client, mid, uid):
    return client.get(f"/transcripts/by-id/{mid}", headers=_h(uid)).status_code == 200


def _can_subscribe(client, uid):
    r = client.post("/ws/authorize-subscribe",
                    json={"meetings": [{"platform": PLAT, "native_meeting_id": NID}]}, headers=_h(uid))
    return bool(r.json().get("authorized"))


def _can_see_meeting(client, mid, uid):
    return client.get(f"/meetings/{mid}", headers=_h(uid)).status_code == 200


def test_outsider_gets_nothing_live_or_after():
    for status in ("active", "completed"):
        store, mid, client = _setup(status)
        grant = _invite(client, mid)
        client.post("/transcripts/share/accept", json={"token": grant["token"]},
                    headers=_h(INVITEE, INVITEE_EMAIL))
        assert not _can_read(client, mid, OUTSIDER)
        assert not _can_subscribe(client, OUTSIDER)
        assert not _can_see_meeting(client, mid, OUTSIDER)
        # holding the invitee's link does not help: it is restricted to the invitee's address
        r = client.post("/transcripts/share/accept", json={"token": grant["token"]},
                        headers=_h(OUTSIDER, "outsider@example.test"))
        assert r.status_code == 403
        assert not _can_read(client, mid, OUTSIDER)


def test_invitee_reads_after_accepting_and_the_owner_sees_them():
    store, mid, client = _setup()
    grant = _invite(client, mid)
    pending = client.get(f"/meetings/{mid}/access", headers=_h(OWNER)).json()
    assert [i["emails"] for i in pending["invites"]] == [[INVITEE_EMAIL]]
    assert pending["people"] == []
    assert "token" not in str(pending) and "secret_hash" not in str(pending)

    client.post("/transcripts/share/accept", json={"token": grant["token"]},
                headers=_h(INVITEE, INVITEE_EMAIL))
    assert _can_read(client, mid, INVITEE) and _can_subscribe(client, INVITEE)
    view = client.get(f"/meetings/{mid}/access", headers=_h(OWNER)).json()
    assert view["people"] == [{**view["people"][0], "user_id": INVITEE, "email": INVITEE_EMAIL,
                               "role": "viewer"}]
    assert view["invites"] == []  # accepted, no longer pending


def test_removed_invitee_loses_access_immediately_and_cannot_reuse_the_link():
    store, mid, client = _setup()
    grant = _invite(client, mid)
    client.post("/transcripts/share/accept", json={"token": grant["token"]},
                headers=_h(INVITEE, INVITEE_EMAIL))
    assert _can_read(client, mid, INVITEE)

    r = client.delete(f"/meetings/{mid}/viewers/{INVITEE}", headers=_h(OWNER))
    assert r.status_code == 200 and r.json()["people"] == []
    assert not _can_read(client, mid, INVITEE)
    assert not _can_subscribe(client, INVITEE)
    assert not _can_see_meeting(client, mid, INVITEE)
    again = client.post("/transcripts/share/accept", json={"token": grant["token"]},
                        headers=_h(INVITEE, INVITEE_EMAIL))
    assert again.status_code == 403
    assert not _can_read(client, mid, INVITEE)


def test_a_fresh_invite_after_removal_admits_them_again():
    store, mid, client = _setup()
    first = _invite(client, mid)
    client.post("/transcripts/share/accept", json={"token": first["token"]}, headers=_h(INVITEE, INVITEE_EMAIL))
    client.delete(f"/meetings/{mid}/viewers/{INVITEE}", headers=_h(OWNER))
    second = _invite(client, mid)
    ok = client.post("/transcripts/share/accept", json={"token": second["token"]},
                     headers=_h(INVITEE, INVITEE_EMAIL))
    assert ok.status_code == 200 and _can_read(client, mid, INVITEE)


def test_turning_a_link_off_removes_the_people_who_came_through_it():
    store, mid, client = _setup()
    link = client.post(f"/meetings/{mid}/share", json={"mode": "open"}, headers=_h(OWNER)).json()
    client.post("/transcripts/share/accept", json={"token": link["token"]}, headers=_h(INVITEE, INVITEE_EMAIL))
    view = client.get(f"/meetings/{mid}/access", headers=_h(OWNER)).json()
    assert view["links"][0]["joined"] == 1
    r = client.delete(f"/meetings/{mid}/share/{link['id']}", headers=_h(OWNER))
    assert r.status_code == 200 and r.json()["links"] == [] and r.json()["people"] == []
    assert not _can_read(client, mid, INVITEE)
    late = client.post("/transcripts/share/accept", json={"token": link["token"]},
                       headers=_h(OUTSIDER, "outsider@example.test"))
    assert late.status_code == 403


def test_management_routes_are_owner_only_and_leak_no_existence():
    store, mid, client = _setup()
    grant = _invite(client, mid)
    client.post("/transcripts/share/accept", json={"token": grant["token"]}, headers=_h(INVITEE, INVITEE_EMAIL))
    for uid in (INVITEE, OUTSIDER):
        assert client.get(f"/meetings/{mid}/access", headers=_h(uid)).status_code == 404
        assert client.patch(f"/meetings/{mid}/access", json={"recording": True}, headers=_h(uid)).status_code == 404
        assert client.delete(f"/meetings/{mid}/share/{grant['id']}", headers=_h(uid)).status_code == 404
        assert client.delete(f"/meetings/{mid}/viewers/{INVITEE}", headers=_h(uid)).status_code == 404
    # an unknown meeting reads exactly like a foreign one
    assert client.get("/meetings/99999/access", headers=_h(OWNER)).status_code == 404
    assert _can_read(client, mid, INVITEE)  # none of the refused calls changed anything


def test_the_roster_is_never_shipped_to_a_recipient():
    store, mid, client = _setup()
    grant = _invite(client, mid)
    client.post("/transcripts/share/accept", json={"token": grant["token"]}, headers=_h(INVITEE, INVITEE_EMAIL))
    data = client.get(f"/meetings/{mid}", headers=_h(INVITEE)).json()["data"]
    for key in ("share_grants", "transcript_viewers", "share_viewers", "share_removed"):
        assert key not in data


def test_settings_body_is_validated():
    store, mid, client = _setup()
    assert client.patch(f"/meetings/{mid}/access", json={"recording": "yes"}, headers=_h(OWNER)).status_code == 422
    r = client.patch(f"/meetings/{mid}/access", json={"recording": True}, headers=_h(OWNER))
    assert r.status_code == 200 and r.json()["recording"] is True


# ── the recording ──────────────────────────────────────────────────────────────────────────────
def _wav() -> bytes:
    import struct
    data = b"\x00" * 4
    fmt = struct.pack("<4sIHHIIHH", b"fmt ", 16, 1, 1, 16000, 32000, 2, 16)
    chunk = struct.pack("<4sI", b"data", len(data)) + data
    return struct.pack("<4sI4s", b"RIFF", 4 + len(fmt) + len(chunk), b"WAVE") + fmt + chunk


def _recording_client(data):
    repo, storage = InMemoryRecordingRepo(), InMemoryStorage()
    repo.seed(meeting_id=1, user_id=OWNER, session_uid="s", status="completed", data=data)
    rec = asyncio.run(upload_chunk(repo, storage, token_meeting_id=1, session_uid="s", data=_wav(),
                                   media_format="wav", chunk_seq=0, is_final=True))
    app = FastAPI()
    app.include_router(build_router(repo, storage, token_secret="t"))
    client = TestClient(app)
    media = client.get(f"/recordings/{rec['recording_id']}", headers=_h(OWNER)).json()["media_files"][0]["id"]
    return client, rec["recording_id"], media


def _recording_status(client, rid, media, uid, ws=None):
    h = _h(uid)
    if ws:
        h["x-user-workspaces"] = ws
    return (client.get(f"/recordings?meeting_id=1", headers=h).json()["total"],
            client.get(f"/recordings/{rid}", headers=h).status_code,
            client.get(f"/recordings/{rid}/media/{media}/raw?type=audio", headers=h).status_code)


def test_recording_needs_the_owners_permission_as_well_as_access():
    client, rid, media = _recording_client({"transcript_viewers": [INVITEE]})
    assert _recording_status(client, rid, media, INVITEE) == (0, 404, 404)  # access, no permission
    client2, rid2, media2 = _recording_client({"transcript_viewers": [INVITEE],
                                               "share_settings": {"recording": True}})
    assert _recording_status(client2, rid2, media2, INVITEE) == (1, 200, 200)
    assert _recording_status(client2, rid2, media2, OUTSIDER) == (0, 404, 404)
    assert _recording_status(client2, rid2, media2, OWNER) == (1, 200, 200)


def test_recording_for_a_workspace_member_follows_the_same_rule():
    data = {"workspace_id": "ws-team", "share_settings": {"recording": True}}
    client, rid, media = _recording_client(data)
    assert _recording_status(client, rid, media, OUTSIDER, ws="ws-team") == (1, 200, 200)
    assert _recording_status(client, rid, media, OUTSIDER, ws="ws-other") == (0, 404, 404)


def test_the_account_wide_list_stays_the_callers_own():
    """Without `meeting_id`, `GET /recordings` is still "my recordings" — a shared meeting's
    recording is reachable by its id and by naming the meeting, never mixed into the list."""
    client, rid, media = _recording_client({"transcript_viewers": [INVITEE],
                                            "share_settings": {"recording": True}})
    assert client.get("/recordings", headers=_h(INVITEE)).json()["total"] == 0


def test_a_recipient_cannot_delete_the_recording():
    client, rid, media = _recording_client({"transcript_viewers": [INVITEE],
                                            "share_settings": {"recording": True}})
    assert client.delete(f"/recordings/{rid}", headers=_h(INVITEE)).status_code == 404


# ── the invite mail (meeting.shared → flows `meeting_share`) ──────────────────────────────────────
def _capture(monkeypatch, landed=True):
    from vexa_meeting_api.events import bus as events
    sent = []

    async def fake_deliver(event_type, source_event_id, refs, *, timeout=None):
        sent.append((event_type, source_event_id, refs))
        return events.LANDED if landed else events.NOT_SENT
    monkeypatch.setattr(events, "deliver", fake_deliver)
    return sent


def test_an_invite_with_notify_hands_flows_a_fact_with_no_token_in_it(monkeypatch):
    """The fact names the meeting, the address and the grant — never the grant's secret.
    meeting-api keeps grants as hashes at rest; flows mints the recipient's own link at send time."""
    sent = _capture(monkeypatch)
    store, mid, client = _setup()
    store._meetings[mid]["data"]["title"] = "Board\r\nBcc: everyone@example.test " + "x" * 600
    r = client.post(f"/meetings/{mid}/share", headers={**_h(OWNER), "x-user-email": "owner@example.test"},
                    json={"mode": "restricted", "allowed_emails": [INVITEE_EMAIL], "notify": True})
    assert r.status_code == 200 and r.json()["notified"] == {INVITEE_EMAIL: True}
    [(etype, sid, refs)] = sent
    assert etype == "meeting.shared" and sid.startswith(f"share-{r.json()['id']}-")
    assert INVITEE_EMAIL not in sid, "the dedupe id carries no address"
    assert refs["email"] == INVITEE_EMAIL and refs["uid"] == str(OWNER) and refs["grant_id"] == r.json()["id"]
    assert "token" not in refs and r.json()["token"] not in str(refs), "no credential in the event"
    assert refs["inviter"] == "owner@example.test"
    # The owner's title is ONE bounded line of plain text
    assert "\r" not in refs["title"] and "\n" not in refs["title"] and len(refs["title"]) <= 200


def test_no_mail_unless_asked_never_for_an_open_link_and_never_to_a_list(monkeypatch):
    """A share mail goes to exactly one address per request."""
    sent = _capture(monkeypatch)
    store, mid, client = _setup()
    assert client.post(f"/meetings/{mid}/share", headers=_h(OWNER),
                       json={"mode": "restricted", "allowed_emails": [INVITEE_EMAIL]}).status_code == 200
    assert client.post(f"/meetings/{mid}/share", headers=_h(OWNER),
                       json={"mode": "open", "notify": True}).status_code == 422
    assert client.post(f"/meetings/{mid}/share", headers=_h(OWNER),
                       json={"mode": "restricted", "allowed_emails": [INVITEE_EMAIL, "b@example.test"],
                             "notify": True}).status_code == 422
    assert sent == []


@pytest.mark.parametrize("entry", ["a@example.test,b@example.test", "a@example.test; b@example.test",
                                   "Ann <a@example.test>", "a@example.test\nBcc: b@example.test",
                                   "two words@example.test"])
def test_an_entry_that_is_not_one_address_is_refused_on_every_mint(entry):
    """An allow-list entry is one address. Anything that could expand into several
    recipients, or smuggle a header, is refused before it is stored."""
    store, mid, client = _setup()
    r = client.post(f"/meetings/{mid}/share", headers=_h(OWNER),
                    json={"mode": "restricted", "allowed_emails": [entry]})
    assert r.status_code == 422
    assert "share_grants" not in store._meetings[mid]["data"]


def test_invite_mail_is_capped_per_owner_per_hour(monkeypatch):
    """An owner cannot turn the share mail into a relay — past the hourly cap the request
    is refused before anything is minted, and the copied link remains the way to reach people."""
    from vexa_meeting_api.meeting.sharing import router as sharing
    monkeypatch.setattr(sharing, "SHARE_MAILS_PER_OWNER_PER_HOUR", 2)
    sent = _capture(monkeypatch)
    store, mid, client = _setup()
    for i in range(2):
        assert client.post(f"/meetings/{mid}/share", headers=_h(OWNER),
                           json={"mode": "restricted", "allowed_emails": [f"p{i}@example.test"],
                                 "notify": True}).status_code == 200
    before = len(store._meetings[mid]["data"]["share_grants"])
    r = client.post(f"/meetings/{mid}/share", headers=_h(OWNER),
                    json={"mode": "restricted", "allowed_emails": ["p9@example.test"], "notify": True})
    assert r.status_code == 429 and "last hour" in r.json()["detail"]
    assert len(store._meetings[mid]["data"]["share_grants"]) == before, "nothing minted on refusal"
    assert len(sent) == 2
    # without the mail, the owner can still invite and copy the link
    assert client.post(f"/meetings/{mid}/share", headers=_h(OWNER),
                       json={"mode": "restricted", "allowed_emails": ["p9@example.test"]}).status_code == 200


def test_mails_that_did_not_land_leave_the_hourly_cap_untouched(monkeypatch):
    from vexa_meeting_api.meeting.sharing import router as sharing
    monkeypatch.setattr(sharing, "SHARE_MAILS_PER_OWNER_PER_HOUR", 2)
    sent = _capture(monkeypatch, landed=False)
    store, mid, client = _setup()
    for i in range(3):
        r = client.post(f"/meetings/{mid}/share", headers=_h(OWNER),
                        json={"mode": "restricted", "allowed_emails": [f"p{i}@example.test"], "notify": True})
        assert r.status_code == 200, r.text
    assert len(sent) == 3


def test_a_mail_whose_handover_timed_out_still_counts_toward_the_cap(monkeypatch):
    """The intake may have taken a fact it did not answer in time, and then the mail goes out."""
    import httpx

    from vexa_meeting_api.meeting.sharing import router as sharing
    monkeypatch.setattr(sharing, "SHARE_MAILS_PER_OWNER_PER_HOUR", 2)
    monkeypatch.setenv("VEXA_FLOWS_API_URL", "http://flows.test")
    sent = []

    async def post(self, url, *args, **kwargs):
        sent.append(url)
        raise httpx.ReadTimeout("no answer in time")
    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    store, mid, client = _setup()
    answers = [client.post(f"/meetings/{mid}/share", headers=_h(OWNER),
                           json={"mode": "restricted", "allowed_emails": [f"p{i}@example.test"], "notify": True})
               for i in range(3)]
    assert [r.status_code for r in answers] == [200, 200, 429]
    assert answers[0].json()["notified"] == {"p0@example.test": False}
    assert len(sent) == 2


def test_a_mail_that_did_not_land_is_reported_and_the_invite_still_stands(monkeypatch):
    _capture(monkeypatch, landed=False)
    store, mid, client = _setup()
    r = client.post(f"/meetings/{mid}/share", headers=_h(OWNER),
                    json={"mode": "restricted", "allowed_emails": [INVITEE_EMAIL], "notify": True})
    assert r.status_code == 200 and r.json()["notified"] == {INVITEE_EMAIL: False}
    ok = client.post("/transcripts/share/accept", json={"token": r.json()["token"]},
                     headers=_h(INVITEE, INVITEE_EMAIL))
    assert ok.status_code == 200


def test_a_stranger_cannot_mail_from_someone_elses_meeting(monkeypatch):
    sent = _capture(monkeypatch)
    store, mid, client = _setup()
    r = client.post(f"/meetings/{mid}/share", headers=_h(OUTSIDER),
                    json={"mode": "restricted", "allowed_emails": ["x@example.test"], "notify": True})
    assert r.status_code == 404 and sent == []


# ── readers who redeemed before the roster existed (one-time backfill) ───────────────────────────
LEGACY_EMAIL = "legacy@example.test"


def _legacy_setup(lookup):
    """A meeting shared the old way: a restricted invite to LEGACY_EMAIL, redeemed by INVITEE into
    `transcript_viewers` with NO roster entry — exactly what a pre-roster redeem left behind."""
    store = InMemoryTranscriptStore()
    mid = store.seed_meeting(user_id=OWNER, platform=PLAT, native_meeting_id=NID)
    client = TestClient(create_app(store, redis=None, reader_email=lookup))
    grant = client.post(f"/meetings/{mid}/share", headers=_h(OWNER),
                        json={"mode": "restricted", "allowed_emails": [LEGACY_EMAIL]}).json()
    data = store._meetings[mid]["data"]
    data["transcript_viewers"] = [INVITEE]
    for g in data["share_grants"]:
        g.pop("created_at", None)          # minted before grants carried a mint time
    data.pop("share_viewers", None)
    return store, mid, client, grant


def _lookup(table):
    calls = []

    async def email_of(uid):
        calls.append(uid)
        return table.get(uid)
    return email_of, calls


def test_the_owners_first_view_names_a_legacy_reader_and_settles_their_invite():
    lookup, calls = _lookup({INVITEE: LEGACY_EMAIL})
    store, mid, client, grant = _legacy_setup(lookup)
    view = client.get(f"/meetings/{mid}/access", headers=_h(OWNER)).json()
    assert view["people"] == [{"user_id": INVITEE, "email": LEGACY_EMAIL, "role": "viewer",
                               "grant_id": grant["id"], "since": None}]
    assert view["invites"] == [], "the invite they came in through is no longer pending"
    # ONE-TIME: the next view asks identity nothing
    client.get(f"/meetings/{mid}/access", headers=_h(OWNER))
    assert calls == [INVITEE]


def test_removing_a_backfilled_reader_withdraws_their_invite_and_keeps_them_out():
    lookup, _ = _lookup({INVITEE: LEGACY_EMAIL})
    store, mid, client, grant = _legacy_setup(lookup)
    client.get(f"/meetings/{mid}/access", headers=_h(OWNER))
    view = client.delete(f"/meetings/{mid}/viewers/{INVITEE}", headers=_h(OWNER)).json()
    assert view["people"] == [] and view["invites"] == []
    assert not _can_read(client, mid, INVITEE)
    again = client.post("/transcripts/share/accept", json={"token": grant["token"]},
                        headers=_h(INVITEE, LEGACY_EMAIL))
    assert again.status_code == 403


def test_a_failed_lookup_leaves_the_reader_listed_and_still_removable():
    lookup, _ = _lookup({})                 # identity unreachable or the subject has no address
    store, mid, client, grant = _legacy_setup(lookup)
    view = client.get(f"/meetings/{mid}/access", headers=_h(OWNER)).json()
    assert view["people"][0]["user_id"] == INVITEE and view["people"][0]["email"] is None
    assert client.delete(f"/meetings/{mid}/viewers/{INVITEE}", headers=_h(OWNER)).status_code == 200
    assert not _can_read(client, mid, INVITEE)
    # the pending invite is still withdrawable on its own row
    assert client.delete(f"/meetings/{mid}/share/{grant['id']}", headers=_h(OWNER)).json()["invites"] == []


def test_one_slow_lookup_does_not_hold_the_view_or_the_other_names(monkeypatch):
    import time

    from vexa_meeting_api.meeting.sharing import reader_directory
    monkeypatch.setattr(reader_directory, "TIMEOUT_S", 0.5)
    readers = list(range(100, 125))

    async def email_of(uid):
        if uid == readers[0]:
            await asyncio.sleep(30)
        return f"r{uid}@example.test"
    store, mid, client, _ = _legacy_setup(email_of)
    store._meetings[mid]["data"]["transcript_viewers"] = readers
    started = time.monotonic()
    view = client.get(f"/meetings/{mid}/access", headers=_h(OWNER)).json()
    assert time.monotonic() - started < 5
    assert {p["user_id"] for p in view["people"] if p.get("email")} == set(readers[1:])


def test_readers_identity_cannot_name_do_not_keep_the_next_from_being_named():
    readers = list(range(100, 126))
    lookup, calls = _lookup({readers[-1]: "last@example.test"})
    store, mid, client, _ = _legacy_setup(lookup)
    store._meetings[mid]["data"]["transcript_viewers"] = readers
    first = client.get(f"/meetings/{mid}/access", headers=_h(OWNER)).json()
    assert not [p for p in first["people"] if p.get("email")]
    second = client.get(f"/meetings/{mid}/access", headers=_h(OWNER)).json()
    assert [p["user_id"] for p in second["people"] if p.get("email")] == [readers[-1]]


def test_a_reader_whose_lookup_failed_once_is_named_on_the_next_view():
    answers = iter([None, LEGACY_EMAIL])

    async def email_of(uid):
        return next(answers)
    store, mid, client, _ = _legacy_setup(email_of)
    assert client.get(f"/meetings/{mid}/access", headers=_h(OWNER)).json()["people"][0]["email"] is None
    assert client.get(f"/meetings/{mid}/access", headers=_h(OWNER)).json()["people"][0]["email"] == LEGACY_EMAIL


def test_a_view_has_at_most_a_few_lookups_open_at_once():
    readers = list(range(100, 125))
    open_now, most = [0], [0]

    async def email_of(uid):
        open_now[0] += 1
        most[0] = max(most[0], open_now[0])
        await asyncio.sleep(0.01)
        open_now[0] -= 1
        return f"r{uid}@example.test"
    store, mid, client, _ = _legacy_setup(email_of)
    store._meetings[mid]["data"]["transcript_viewers"] = readers
    view = client.get(f"/meetings/{mid}/access", headers=_h(OWNER)).json()
    assert len([p for p in view["people"] if p.get("email")]) == len(readers)
    assert most[0] <= 5, f"{most[0]} lookups were open at once"


def test_the_backfill_never_runs_for_a_non_owner():
    lookup, calls = _lookup({INVITEE: LEGACY_EMAIL})
    store, mid, client, _ = _legacy_setup(lookup)
    assert client.get(f"/meetings/{mid}/access", headers=_h(OUTSIDER)).status_code == 404
    assert calls == []


def test_the_identity_lookup_is_off_without_its_door(monkeypatch):
    from vexa_meeting_api.meeting.sharing import reader_directory
    monkeypatch.delenv("ADMIN_API_URL", raising=False)
    monkeypatch.setenv("INTERNAL_API_SECRET", "s")
    assert reader_directory.from_env() is None
    monkeypatch.setenv("ADMIN_API_URL", "http://127.0.0.1:1")
    lookup = reader_directory.from_env()
    import asyncio
    assert asyncio.run(lookup(33)) is None, "an unreachable identity names nobody and raises nothing"



# ── Turning a link off takes back exactly what it gave ─────────────────────────────────
def _redeem(client, token, uid, email):
    return client.post("/transcripts/share/accept", json={"token": token}, headers=_h(uid, email))


def test_a_link_off_removes_its_readers_but_not_one_who_also_holds_a_live_invite():
    store, mid, client = _setup()
    link = client.post(f"/meetings/{mid}/share", json={"mode": "open"}, headers=_h(OWNER)).json()
    invite = _invite(client, mid)
    _redeem(client, link["token"], OUTSIDER, "outsider@example.test")   # came only through the link
    _redeem(client, link["token"], INVITEE, INVITEE_EMAIL)               # through the link…
    _redeem(client, invite["token"], INVITEE, INVITEE_EMAIL)             # …and their own invite
    client.delete(f"/meetings/{mid}/share/{link['id']}", headers=_h(OWNER))
    assert not _can_read(client, mid, OUTSIDER)
    assert _can_read(client, mid, INVITEE), "their invite still admits them"


def test_a_link_off_removes_a_reader_whose_redeem_left_no_attribution():
    """A reader with no record of which grant admitted them — a redeem from before grants were
    recorded — is not left behind when an open link is turned off."""
    store, mid, client = _setup()
    link = client.post(f"/meetings/{mid}/share", json={"mode": "open"}, headers=_h(OWNER)).json()
    data = store._meetings[mid]["data"]
    data["transcript_viewers"] = [OUTSIDER]            # admitted, no roster entry at all
    client.delete(f"/meetings/{mid}/share/{link['id']}", headers=_h(OWNER))
    assert not _can_read(client, mid, OUTSIDER)


def test_a_redeem_through_a_second_grant_does_not_erase_the_first():
    store, mid, client = _setup()
    link = client.post(f"/meetings/{mid}/share", json={"mode": "open"}, headers=_h(OWNER)).json()
    invite = _invite(client, mid)
    _redeem(client, invite["token"], INVITEE, INVITEE_EMAIL)
    _redeem(client, link["token"], INVITEE, INVITEE_EMAIL)
    roster = store._meetings[mid]["data"]["share_viewers"]
    assert set(roster[0]["grant_ids"]) == {invite["id"], link["id"]}


def test_two_live_grants_for_one_address_are_one_pending_invite_withdrawn_together():
    store, mid, client = _setup()
    a, b = _invite(client, mid), _invite(client, mid)
    view = client.get(f"/meetings/{mid}/access", headers=_h(OWNER)).json()
    assert len(view["invites"]) == 1 and set(view["invites"][0]["ids"]) == {a["id"], b["id"]}


# ── No recording metadata for a reader who may not play it ─────────────────────────────
def test_a_reader_without_recording_permission_sees_no_recording_metadata():
    store = InMemoryTranscriptStore()
    rec = [{"id": 5, "media_files": [{"id": 6, "storage_path": "s3://bucket/key", "duration_seconds": 9}]}]
    mid = store.seed_meeting(user_id=OWNER, platform=PLAT, native_meeting_id=NID, status="completed",
                             data={"recordings": rec, "transcript_viewers": [INVITEE]},
                             segments=[{"segment_id": "s1", "text": "hello", "speaker": "A"}])
    client = TestClient(create_app(store, redis=None))
    t = client.get(f"/transcripts/by-id/{mid}", headers=_h(INVITEE)).json()
    d = client.get(f"/meetings/{mid}", headers=_h(INVITEE)).json()
    assert t["recordings"] == [] and "recordings" not in t["data"] and "recordings" not in d["data"]
    assert "s3://bucket/key" not in str(t) + str(d)
    # the owner still sees them, and so does the reader once the owner allows it
    assert client.get(f"/transcripts/by-id/{mid}", headers=_h(OWNER)).json()["recordings"] == rec
    client.patch(f"/meetings/{mid}/access", json={"recording": True}, headers=_h(OWNER))
    assert client.get(f"/transcripts/by-id/{mid}", headers=_h(INVITEE)).json()["recordings"] == rec
