"""The sensors role (ADR-0050): flows' calendar sensor reads a person's calendar CHANGES through the
broker — read-only, the token never leaves, the request signed for exactly the person it reads,
refused to every other role, audited — and the incremental read itself: sync tokens, 410 as resync,
cancellations as changes, and links only on the hosts the brain declares (neutral hosts here: the broker names no platform)."""
import time
from datetime import datetime, timezone
from unittest.mock import patch

import httpx

from vexa_broker.google import providers
from vexa_broker.google.calendar_sync import calendar_changes, links, normalise, video_link
from conftest import OWNER

PATH = "/api/internal/sensor/calendar-changes"
HOSTS = ("example-meet.test", "example-call.test")


def _calendar(stored_row, ready, store, *, actor=OWNER):
    cid = stored_row("google_calendar", actor=actor)   # the sensor route reads its own store name until it retires (3c)
    ready(cid)
    store.put(cid, {"owner": actor, "value": {"access_token": "SECRET", "expires_at": time.time() + 300}})
    return cid


def test_the_sensor_reads_changes_for_the_person_it_is_signed_for(signed, stored_row, ready, store):
    cid = _calendar(stored_row, ready, store)
    assert signed("agent", "POST", "/api/sensor-grants", {}, actor=OWNER).status_code == 200
    answer = {"items": [{"event_id": "e1", "status": "confirmed", "self_response": "accepted",
                         "organizer_self": False, "calendar_id": "primary"}],
              "cursor": "tok-2", "resync_required": False}
    with patch.object(providers, "calendar_changes", return_value=answer) as read:
        r = signed("sensors", "POST", PATH, {"owner": OWNER, "cursor": "tok-1"}, actor=OWNER)
    assert r.status_code == 200, r.text
    assert r.json() == {"connection_id": cid, **answer}
    assert read.call_args.args[0]["access_token"] == "SECRET" and read.call_args.args[1] == "tok-1"
    assert "SECRET" not in r.text


def test_a_sensor_key_cannot_read_another_person(signed, stored_row, ready, store):
    _calendar(stored_row, ready, store)
    r = signed("sensors", "POST", PATH, {"owner": OWNER}, actor="someone-else")
    assert r.status_code == 403


def test_every_other_role_is_refused(signed, stored_row, ready, store):
    _calendar(stored_row, ready, store)
    for role in ("agent", "human"):
        assert signed(role, "POST", PATH, {"owner": OWNER}, actor=OWNER).status_code == 403, role
    for role in ("git", "bots"):                          # keys no longer held: refused unsigned
        assert signed(role, "POST", PATH, {"owner": OWNER}, actor=OWNER).status_code == 401, role


def test_no_ready_calendar_is_a_409(signed):
    assert signed("sensors", "POST", PATH, {"owner": OWNER}, actor=OWNER).status_code == 409


def test_incremental_read_sync_token_resync_and_cancellation():
    seen = []

    def respond(req):
        seen.append(dict(req.url.params))
        assert req.method == "GET" and req.url.host == "www.googleapis.com"
        if req.url.params.get("syncToken") == "stale":
            return httpx.Response(410, json={})
        if "pageToken" not in req.url.params:
            return httpx.Response(200, json={"items": [
                {"id": "a", "etag": "1", "status": "confirmed", "summary": "Sync",
                 "start": {"dateTime": "2027-03-01T10:00:00+01:00"}, "end": {"dateTime": "2027-03-01T10:30:00+01:00"},
                 "hangoutLink": "https://example-meet.test/abc-defg-hij",
                 "attendees": [{"email": "x@y", "self": True, "responseStatus": "declined"}]}],
                "nextPageToken": "p2"})
        return httpx.Response(200, json={"items": [{"id": "b", "status": "cancelled"}], "nextSyncToken": "tok-1"})
    now = datetime(2027, 3, 1, tzinfo=timezone.utc)
    with httpx.Client(transport=httpx.MockTransport(respond)) as c:
        first = calendar_changes({"access_token": "x"}, None, http=c, now=now, hosts=HOSTS)
        stale = calendar_changes({"access_token": "x"}, "stale", http=c, hosts=HOSTS)
    assert first["cursor"] == "tok-1" and not first["resync_required"]
    a, b = first["items"]
    assert a["video_url"] == "https://example-meet.test/abc-defg-hij" and a["self_response"] == "declined"
    assert a["start"] == "2027-03-01T10:00:00+01:00"
    assert b == {"event_id": "b", "status": "cancelled", "etag": "", "updated": "", "self_response": "organizer",
                 "organizer_self": False, "calendar_id": "primary"}
    assert seen[0]["showDeleted"] == "true" and "timeMin" in seen[0] and "syncToken" not in seen[0]
    assert stale == {"items": [], "cursor": None, "resync_required": True}


def test_a_text_only_link_on_a_declared_host_is_the_video_url():
    e = {"id": "t", "location": "https://example-call.test/j/1600000000?pwd=x",
         "description": "join https://other.test/example-call.test or https://user:pw@example-call.test/j/9"}
    out = normalise(e, HOSTS)
    assert out["links"] == ["https://example-call.test/j/1600000000?pwd=x"]
    assert out["video_url"] == "https://example-call.test/j/1600000000?pwd=x"


def test_a_subdomain_of_a_declared_host_matches_and_a_lookalike_does_not():
    e = {"id": "s", "description": "https://us02web.example-call.test/j/8 https://example-call.test.evil.test/j/8 "
                                   "https://notexample-call.test/j/8"}
    assert normalise(e, HOSTS)["links"] == ["https://us02web.example-call.test/j/8"]


def test_a_doc_link_with_a_token_is_dropped():
    e = {"id": "d", "description": "agenda https://docs.example.test/d/1?token=SECRET then https://example-meet.test/x"}
    out = normalise(e, HOSTS)
    assert out["links"] == ["https://example-meet.test/x"] and "SECRET" not in str(out)


def test_no_declared_hosts_is_no_links_and_the_provider_entry_only():
    e = {"id": "n", "hangoutLink": "https://example-meet.test/a", "location": "https://example-call.test/j/1"}
    assert normalise(e, ())["links"] == [] and normalise(e, ())["video_url"] == "https://example-meet.test/a"
    text_only = {"id": "n2", "location": "https://example-call.test/j/1"}
    assert normalise(text_only, ())["video_url"] is None


TEXT_ONLY = {"id": "t1", "status": "confirmed", "summary": "Sync", "location": "https://example-call.test/j/1?pwd=x",
             "start": {"dateTime": "2027-03-01T10:00:00+01:00"}}


def _page(seen):
    def respond(req):
        seen.append(req.url.path)
        return httpx.Response(200, json={"items": [TEXT_ONLY], "nextSyncToken": "tok-next"})
    return respond


def test_a_transient_host_read_is_a_retryable_fault_with_no_cursor_then_the_link_is_kept(monkeypatch):
    import pytest
    from vexa_broker.google import calendar_sync
    from vexa_broker.google import link_hosts
    from vexa_broker.outside.faults import UpstreamFault

    class Flaky:
        up = False

        def hosts(self):
            if not self.up:
                raise link_hosts.Transient("core answered 503")
            return HOSTS
    reader, seen = Flaky(), []
    monkeypatch.setattr(calendar_sync, "_READER", reader)
    with httpx.Client(transport=httpx.MockTransport(_page(seen))) as c:
        with pytest.raises(UpstreamFault) as fault:
            calendar_changes({"access_token": "x"}, "tok-1", http=c)
        assert fault.value.status == 503 and seen == []                  # no change read, no cursor answered
        reader.up = True
        again = calendar_changes({"access_token": "x"}, "tok-1", http=c)
    assert again["cursor"] == "tok-next"
    assert again["items"][0]["video_url"] == "https://example-call.test/j/1?pwd=x"


def test_not_installed_proceeds_with_no_links(monkeypatch):
    from vexa_broker.google import calendar_sync

    class NotInstalled:
        def hosts(self):
            return ()
    seen = []
    for reader in (NotInstalled(), None):
        monkeypatch.setattr(calendar_sync, "_READER", reader)
        with httpx.Client(transport=httpx.MockTransport(_page(seen))) as c:
            got = calendar_changes({"access_token": "x"}, "tok-1", http=c)
        assert got["cursor"] == "tok-next" and got["items"][0]["links"] == [] and got["items"][0]["video_url"] is None


def test_video_url_is_the_provider_marked_entry_unfiltered():
    assert video_link({"location": "https://example-call.test/j/123?pwd=x"}) is None
    assert video_link({"hangoutLink": "https://anything.test/x"}) == "https://anything.test/x"
    assert video_link({"hangoutLink": "http://example-meet.test/x"}) is None
    assert video_link({"conferenceData": {"entryPoints": [{"entryPointType": "video", "uri": "https://user:pw@example-call.test/j/1"}]},
                       "hangoutLink": "https://example-meet.test/x"}) == "https://example-meet.test/x"


def test_links_keep_the_candidate_order_dedupe_and_cap():
    e = {"conferenceData": {"entryPoints": [{"entryPointType": "phone", "uri": "tel:+1"},
                                            {"entryPointType": "video", "uri": "https://us02.example-call.test/j/8"}]},
         "hangoutLink": "https://example-meet.test/a",
         "location": "https://example-meet.test/a https://example-call.test/l/1",
         "description": " ".join("https://h%d.example-meet.test/x" % i for i in range(40))}
    got = links(e, HOSTS)
    assert got[:3] == ["https://us02.example-call.test/j/8", "https://example-meet.test/a", "https://example-call.test/l/1"]
    assert len(got) == 20 and len(set(got)) == 20 and got[3] == "https://h0.example-meet.test/x"
    assert all(len(u) <= 500 for u in links({"description": "https://example-meet.test/" + "a" * 900}, HOSTS))
    assert links({"summary": "lunch"}, HOSTS) == []


def test_a_read_that_runs_out_of_pages_resumes_where_it_stopped(monkeypatch):
    from vexa_broker.google import calendar_sync
    monkeypatch.setattr(calendar_sync, "PAGES_MAX", 2)
    seen = []

    def respond(req):
        params = dict(req.url.params)
        seen.append(params)
        page = params.get("pageToken", "p1")
        body = {"items": [{"id": "e-" + page, "status": "confirmed", "summary": page}]}
        body.update({"p1": {"nextPageToken": "p2"}, "p2": {"nextPageToken": "p3"}, "p3": {"nextSyncToken": "tok-9"}}[page])
        return httpx.Response(200, json=body)
    now = datetime(2027, 3, 1, tzinfo=timezone.utc)
    with httpx.Client(transport=httpx.MockTransport(respond)) as c:
        first = calendar_changes({"access_token": "x"}, None, http=c, now=now, hosts=HOSTS)
        second = calendar_changes({"access_token": "x"}, first["cursor"], http=c, hosts=HOSTS)
    assert [e["event_id"] for e in first["items"]] == ["e-p1", "e-p2"] and not first["resync_required"]
    assert first["cursor"] and len(first["cursor"]) <= 4096
    assert [e["event_id"] for e in second["items"]] == ["e-p3"] and second["cursor"] == "tok-9"
    resumed = seen[2]
    assert resumed["pageToken"] == "p3" and "syncToken" not in resumed
    assert (resumed["timeMin"], resumed["timeMax"]) == (seen[0]["timeMin"], seen[0]["timeMax"])


def test_a_read_of_changes_that_runs_out_of_pages_resumes_under_its_sync_token(monkeypatch):
    from vexa_broker.google import calendar_sync
    monkeypatch.setattr(calendar_sync, "PAGES_MAX", 1)
    seen = []

    def respond(req):
        params = dict(req.url.params)
        seen.append(params)
        if "pageToken" in params:
            return httpx.Response(200, json={"items": [], "nextSyncToken": "tok-2"})
        return httpx.Response(200, json={"items": [], "nextPageToken": "p2"})
    with httpx.Client(transport=httpx.MockTransport(respond)) as c:
        first = calendar_changes({"access_token": "x"}, "tok-1", http=c, hosts=HOSTS)
        second = calendar_changes({"access_token": "x"}, first["cursor"], http=c, hosts=HOSTS)
    assert first["cursor"].startswith("page:") and second["cursor"] == "tok-2"
    assert (seen[1]["syncToken"], seen[1]["pageToken"]) == ("tok-1", "p2")


def test_a_resume_cursor_that_cannot_be_read_asks_for_a_new_read():
    def respond(req):
        raise AssertionError("nothing is read for a cursor that cannot be read")
    with httpx.Client(transport=httpx.MockTransport(respond)) as c:
        for cursor in ("page:", "page:not-base64!", "page:" + "e30="):
            assert calendar_changes({"access_token": "x"}, cursor, http=c, hosts=HOSTS) == {
                "items": [], "cursor": None, "resync_required": True}


def test_a_page_token_google_no_longer_takes_asks_for_a_new_read(monkeypatch):
    from vexa_broker.google import calendar_sync
    monkeypatch.setattr(calendar_sync, "PAGES_MAX", 1)

    def respond(req):
        if "pageToken" in req.url.params:
            return httpx.Response(400, json={"error": {"message": "Invalid page token"}})
        return httpx.Response(200, json={"items": [], "nextPageToken": "p2"})
    with httpx.Client(transport=httpx.MockTransport(respond)) as c:
        first = calendar_changes({"access_token": "x"}, None, http=c, now=datetime(2027, 3, 1, tzinfo=timezone.utc),
                                 hosts=HOSTS)
        again = calendar_changes({"access_token": "x"}, first["cursor"], http=c, hosts=HOSTS)
    assert first["cursor"].startswith("page:")
    assert again == {"items": [], "cursor": None, "resync_required": True}
