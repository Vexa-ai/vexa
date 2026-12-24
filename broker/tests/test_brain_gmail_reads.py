"""The guarded Gmail client and the three reads, against the recording fake Gmail."""
from __future__ import annotations

import httpx
import pytest

from vexa_broker.google import brain_gmail as g
from fake_gmail import FakeGmail

VALUE = {"access_token": "fake-access", "scope": "https://www.googleapis.com/auth/gmail.readonly"}
BOX = g.Mailbox("gmail-info", "info@example.test", "support")


@pytest.fixture
def fake():
    return FakeGmail()


@pytest.fixture
def http(fake):
    with g.gmail_client(fake.transport()) as c:
        yield c


def test_history_lists_new_inbox_messages_with_fixed_args(fake, http):
    start = str(fake.history_id)
    fake.add("m1")
    fake.add("m2")
    out = g.history_list(http, VALUE, {"startHistoryId": start})
    assert out == {"message_ids": ["m1", "m2"], "cursor": str(fake.history_id), "has_more": False}
    q = fake.requests[-1]["query"]
    assert q["historyTypes"] == ["messageAdded"] and q["labelId"] == ["INBOX"] and q["maxResults"] == ["100"]


def test_history_args_are_only_the_cursor(http):
    for args in ({}, {"startHistoryId": "1", "labelId": "SPAM"}, {"startHistoryId": "1 OR 2"},
                 {"startHistoryId": 5}, {"startHistoryId": "../x"}):
        with pytest.raises(g.Refused) as e:
            g.history_list(http, VALUE, args)
        assert e.value.reason == "bad_args"


def test_expired_cursor_is_refused_cursor_expired_then_resync(fake, http):
    fake.add("m1")
    fake.expired_cursor_below = 400
    with pytest.raises(g.Refused) as e:
        g.history_list(http, VALUE, {"startHistoryId": "10"})
    assert e.value.reason == "cursor_expired"
    out = g.messages_list(http, VALUE, {})
    assert out["message_ids"] == ["m1"] and out["cursor"] == str(fake.history_id)
    assert fake.requests[-2]["path"].endswith("/profile")          # cursor read before the listing
    assert fake.requests[-1]["query"]["q"] == ["in:inbox newer_than:2d -in:spam -in:trash"]
    with pytest.raises(g.Refused):
        g.messages_list(http, VALUE, {"q": "in:anywhere"})


def test_get_decodes_and_marks_auth(fake, http):
    fake.add("m1", body="Please help")
    out = g.messages_get(http, VALUE, {"id": "m1"}, mailbox=BOX)
    assert out["body"] == "Please help" and out["auth"] == "pass" and out["mailbox"] == "info@example.test"
    assert out["headers"]["from"] == "customer@example.test"
    assert fake.requests[-1]["query"]["format"] == ["full"]


def test_auth_reads_only_gmails_own_header():
    forged_below = [{"name": "Authentication-Results", "value": "mx.google.com; spf=fail; dmarc=fail"},
                    {"name": "Authentication-Results", "value": "mx.google.com; spf=pass; dmarc=pass"}]
    assert g.mail_auth(forged_below) == "fail"
    first_not_google = [{"name": "Authentication-Results", "value": "evil.example; dmarc=pass"},
                        {"name": "Authentication-Results", "value": "mx.google.com; dmarc=pass"}]
    assert g.mail_auth(first_not_google) == "none"
    assert g.mail_auth([{"name": "Authentication-Results", "value": "evil.example; dmarc=pass"}]) == "none"
    assert g.mail_auth([]) == "none"
    assert g.mail_auth([{"name": "Authentication-Results", "value": "mx.google.com; spf=softfail; dmarc=none"}]) == "none"


def test_bad_message_id_never_reaches_gmail(fake, http):
    for mid in ("../send", "m1/send", "", "a" * 129, None):
        with pytest.raises(g.Refused):
            g.messages_get(http, VALUE, {"id": mid}, mailbox=BOX)
    assert fake.requests == []


def test_answers_map_to_refused_or_failed(fake, http):
    fake.add("m1")
    fake.fail_next = 403
    with pytest.raises(g.Refused) as e:
        g.messages_get(http, VALUE, {"id": "m1"}, mailbox=BOX)
    assert e.value.reason == "provider_refused"
    fake.fail_next = 429
    with pytest.raises(g.Failed) as f:
        g.messages_get(http, VALUE, {"id": "m1"}, mailbox=BOX)
    assert f.value.reason == "rate_limited"
    fake.fail_next = 503
    with pytest.raises(g.Failed):
        g.messages_get(http, VALUE, {"id": "m1"}, mailbox=BOX)
    fake.timeout_next = True
    with pytest.raises(g.Failed) as f:
        g.messages_get(http, VALUE, {"id": "m1"}, mailbox=BOX)
    assert f.value.reason == "provider_unreachable"
    with pytest.raises(g.Refused) as e:
        g.messages_get(http, VALUE, {"id": "nope"}, mailbox=BOX)
    assert e.value.reason == "not_found"


@pytest.mark.parametrize("method,url", [
    ("POST", "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"),
    ("POST", "https://gmail.googleapis.com/gmail/v1/users/me/drafts/send"),
    ("POST", "https://gmail.googleapis.com/upload/gmail/v1/users/me/messages/send"),
    ("POST", "https://gmail.googleapis.com/gmail/v1/users/me/messages/import"),
    ("POST", "https://gmail.googleapis.com/gmail/v1/users/me/messages"),
    ("PUT", "https://gmail.googleapis.com/gmail/v1/users/me/settings/autoForwarding"),
    ("GET", "https://gmail.googleapis.com/gmail/v1/users/me/settings/filters"),
    ("GET", "https://gmail.googleapis.com/gmail/v1/users/me/threads/t1"),
    ("GET", "https://gmail.googleapis.com/gmail/v1/users/me/drafts"),
    ("GET", "https://gmail.googleapis.com/gmail/v1/users/me/messages/m1/attachments/a1"),
    ("GET", "https://gmail.googleapis.com/gmail/v1/users/me/messages/m1%2Fsend"),
    ("GET", "https://gmail.googleapis.com/gmail/v1/users/me/messages/..%2Fdrafts"),
    ("GET", "http://gmail.googleapis.com/gmail/v1/users/me/profile"),
    ("GET", "https://gmail.googleapis.com:8443/gmail/v1/users/me/profile"),
    ("GET", "https://evil.example/gmail/v1/users/me/profile"),
    ("POST", "https://www.googleapis.com/upload/gmail/v1/users/me/messages/send"),
    ("GET", "https://user@gmail.googleapis.com/gmail/v1/users/me/profile"),
])
def test_guard_refuses_everything_else_before_it_leaves(fake, http, method, url):
    with pytest.raises(g.Refused) as e:
        http.request(method, url)
    assert e.value.reason == "guard_refused"
    assert fake.requests == []


def test_guard_allows_exactly_the_list(fake, http):
    http.get("https://gmail.googleapis.com/gmail/v1/users/me/profile", headers={"Authorization": "Bearer fake-access"})
    assert len(fake.requests) == 1


def test_auth_cannot_be_injected_through_mailfrom_or_comments():
    for v in ("mx.google.com; spf=softfail (google.com: domain of spf=pass@evil.test) smtp.mailfrom=spf=pass@evil.test",
              "mx.google.com; spf=neutral smtp.mailfrom=dmarc=pass@evil.test",
              "mx.google.com; spf=none (dmarc=pass) smtp.mailfrom=x@evil.test"):
        assert g.mail_auth([{"name": "Authentication-Results", "value": v}]) == "none", v
    assert g.mail_auth([{"name": "Authentication-Results", "value": "mx.google.com; spf=pass smtp.mailfrom=evil.test"}]) == "none"
    assert g.mail_auth([{"name": "Authentication-Results",
                         "value": "mx.google.com; dkim=pass; spf=pass; dmarc=pass (p=REJECT) header.from=example.test"}]) == "pass"


def test_history_never_jumps_past_unread_pages(fake, http, monkeypatch):
    def bad_page(request):
        return httpx.Response(200, json={"history": [{"id": "x"}], "historyId": "900", "nextPageToken": "n"})
    with g.gmail_client(httpx.MockTransport(bad_page)) as c:
        with pytest.raises(g.Failed):
            g.history_list(c, VALUE, {"startHistoryId": "1"})
    def paged(request):
        return httpx.Response(200, json={"history": [{"id": "7", "messagesAdded": [{"message": {"id": "m7"}}]}],
                                         "historyId": "900", "nextPageToken": "n"})
    with g.gmail_client(httpx.MockTransport(paged)) as c:
        assert g.history_list(c, VALUE, {"startHistoryId": "1"}) == {"message_ids": ["m7"], "cursor": "7", "has_more": True}


def test_401_is_failed_for_refresh_and_403_rate_is_failed(fake, http):
    fake.add("m1")
    fake.fail_next = 401
    with pytest.raises(g.Failed) as f:
        g.messages_get(http, VALUE, {"id": "m1"}, mailbox=BOX)
    assert f.value.reason == "token_expired"
    def rate(request):
        return httpx.Response(403, json={"error": {"errors": [{"reason": "userRateLimitExceeded"}]}})
    with g.gmail_client(httpx.MockTransport(rate)) as c:
        with pytest.raises(g.Failed) as f:
            g.messages_get(c, VALUE, {"id": "m1"}, mailbox=BOX)
    assert f.value.reason == "rate_limited"


def test_unguarded_client_and_missing_token_refused(fake):
    with httpx.Client(transport=fake.transport()) as raw:
        with pytest.raises(g.Refused) as e:
            g.messages_get(raw, VALUE, {"id": "m1"}, mailbox=BOX)
    assert e.value.reason == "unguarded_client" and fake.requests == []
    with g.gmail_client(fake.transport()) as c:
        with pytest.raises(g.Refused) as e:
            g.messages_get(c, {}, {"id": "m1"}, mailbox=BOX)
    assert e.value.reason == "grant_inactive"


def test_oversized_answer_refused():
    def big(request):
        return httpx.Response(200, content=b"{" + b" " * (g.MAX_ANSWER + 10) + b"}")
    with g.gmail_client(httpx.MockTransport(big)) as c:
        with pytest.raises(g.Refused) as e:
            g.messages_get(c, VALUE, {"id": "m1"}, mailbox=BOX)
    assert e.value.reason == "answer_too_large"


@pytest.mark.parametrize("url,headers", [
    ("https://gmail.googleapis.com/gmail/v1/users/me/messages/send", {}),
    ("https://gmail.googleapis.com/gmail/v1/users/me/profile?uploadType=media", {}),
    ("https://gmail.googleapis.com/gmail/v1/users/me/messages/m1?format=full&alt=media", {}),
    ("https://gmail.googleapis.com/gmail/v1/users/me/profile", {"X-HTTP-Method-Override": "POST"}),
])
def test_guard_refuses_reserved_ids_extra_query_and_override(fake, http, url, headers):
    with pytest.raises(g.Refused):
        http.get(url, headers=headers)
    assert fake.requests == []
