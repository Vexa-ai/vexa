"""Gmail.drafts.create, against the recording fake Gmail. Never a send."""
from __future__ import annotations

import base64
import email
import json

import httpx
import pytest

from vexa_broker.google import brain_gmail as g
from fake_gmail import FakeGmail

DRAFTER = {"access_token": "fake-access", "scope": "https://www.googleapis.com/auth/gmail.compose"}
READER = {"access_token": "fake-access", "scope": "https://www.googleapis.com/auth/gmail.readonly"}
GID = "44444444-4444-4444-8444-444444444444"
R1 = "77777777-7777-4777-8777-777777777771"
R2 = "77777777-7777-4777-8777-777777777772"
ARGS = {"to": "customer@example.test", "subject": "Your question", "body": "Thanks, here is the answer."}
REPLY = {**ARGS, "thread": "tm1", "in_reply_to": "<m1@example.test>", "references": "<m0@example.test>"}


@pytest.fixture
def fake():
    return FakeGmail()


@pytest.fixture
def http(fake):
    with g.gmail_client(fake.transport()) as c:
        yield c


def mime(fake, i=-1):
    raw = json.loads(fake.requests[i]["body"])["message"]["raw"]
    return email.message_from_bytes(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))


def make(http, args=ARGS, value=DRAFTER, rid=R1, cap=None):
    return g.drafts_create(http, value, args, request_id=rid, grant_id=GID, cap=cap or g.DraftCap())


def test_creates_a_draft_and_only_posts_drafts(fake, http):
    out = make(http)
    assert out["draft_id"] == "d1" and out["sent"] is False
    assert [(r["method"], r["path"]) for r in fake.requests] == [("POST", "/gmail/v1/users/me/drafts")]
    m = mime(fake)
    assert m["To"] == "customer@example.test" and m["X-Vexa-Request-Id"] == R1 and m["Bcc"] is None


def test_reply_headers_come_from_args_and_are_checked(fake, http):
    make(http, REPLY)
    m = mime(fake)
    assert m["In-Reply-To"] == "<m1@example.test>"
    assert m["References"] == "<m0@example.test> <m1@example.test>"
    assert m["Subject"] == "Re: Your question"
    assert json.loads(fake.requests[-1]["body"])["message"]["threadId"] == "tm1"


@pytest.mark.parametrize("bad", [
    {**ARGS, "bcc": "x@example.test"},
    {**ARGS, "attachments": "x"},
    {**ARGS, "to": "a@example.test, b@example.test"},
    {**ARGS, "to": "Name <a@example.test>"},
    {**ARGS, "subject": "hi\r\nBcc: x@example.test"},
    {**ARGS, "cc": ["c%d@example.test" % i for i in range(6)]},
    {**ARGS, "cc": ["ok@example.test\r\nBcc: x@example.test"]},
    {**REPLY, "in_reply_to": "<m1@example.test>\r\nBcc: x@example.test"},
    {**REPLY, "in_reply_to": "m1@example.test"},
    {**REPLY, "references": "<a> junk"},
    {**REPLY, "references": "<" + "a" * 8001 + ">"},
    {**REPLY, "thread": "../send"},
    {**ARGS, "thread": "tm1"},                      # a reply needs in_reply_to
    {**ARGS, "body": "x" * 50001},
    {"to": "a@example.test"},                        # body required
    {**ARGS, "to": ["a@example.test"]},
    {**ARGS, "to": "a@example.test\u2028"},
    {**ARGS, "to": "a@exa\u2028mple.test"},
    {**ARGS, "to": "a@example.test\x0c"},
    {**ARGS, "cc": ["b@example.test\x0b"]},
    {**ARGS, "subject": "hi\u2028Bcc: x@example.test"},
    {**ARGS, "subject": "hi\x85there"},
    {**REPLY, "in_reply_to": "<m1@exa\u2028mple.test>"},
])
def test_bad_args_refused_before_anything_leaves(fake, http, bad):
    with pytest.raises(g.Refused) as e:
        make(http, bad)
    assert e.value.reason == "bad_args"
    assert fake.requests == []


def test_reader_token_cannot_draft(fake, http):
    with pytest.raises(g.Refused) as e:
        make(http, value=READER)
    assert e.value.reason == "grant_scope" and fake.requests == []


def test_twenty_an_hour_per_grant_and_one_per_request():
    now = [0.0]
    cap = g.DraftCap(clock=lambda: now[0])
    fake = FakeGmail()
    with g.gmail_client(fake.transport()) as c:
        for i in range(20):
            make(c, rid="77777777-7777-4777-8777-%012d" % i, cap=cap)
        with pytest.raises(g.Refused) as e:
            make(c, rid=R2, cap=cap)
        assert e.value.reason == "draft_cap"
        with pytest.raises(g.Refused) as e:
            make(c, rid="77777777-7777-4777-8777-%012d" % 3, cap=cap)
        assert e.value.reason == "already_drafted"
        now[0] = 3601
        make(c, rid=R2, cap=cap)
    assert len(fake.drafts) == 21


def test_unknown_outcome_is_check_drafts_not_failed(fake, http):
    cap = g.DraftCap()
    fake.timeout_next = True
    with pytest.raises(g.Refused) as e:
        make(http, cap=cap)
    assert e.value.reason == "check_drafts"
    with pytest.raises(g.Refused) as e:           # the same request is never sent again blindly
        make(http, cap=cap)
    assert e.value.reason == "already_drafted"
    fake.fail_next = 503
    with pytest.raises(g.Refused) as e:
        make(http, rid=R2, cap=cap)
    assert e.value.reason == "check_drafts"


def test_certain_non_creation_gives_the_slot_back(fake, http):
    cap = g.DraftCap()
    fake.fail_next = 429
    with pytest.raises(g.Failed):
        make(http, cap=cap)
    fake.fail_next = 401
    with pytest.raises(g.Failed) as f:
        make(http, cap=cap)
    assert f.value.reason == "token_expired"
    assert make(http, cap=cap)["draft_id"]          # same request id, now created once


def test_unguarded_client_refused(fake):
    with httpx.Client(transport=fake.transport()) as raw:
        with pytest.raises(g.Refused):
            make(raw)
    assert fake.requests == []


@pytest.mark.parametrize("status,body", [(400, {}), (403, {}), (404, {}),
                                         (403, {"error": {"errors": [{"reason": "rateLimitExceeded"}]}})])
def test_certain_refusals_give_the_slot_back(status, body):
    cap = g.DraftCap(per_hour=1)
    calls = []

    def answer(request):
        calls.append(1)
        return httpx.Response(status, json=body) if len(calls) == 1 else httpx.Response(200, json={"id": "d9"})
    with g.gmail_client(httpx.MockTransport(answer)) as c:
        with pytest.raises((g.Refused, g.Failed)):
            make(c, cap=cap)
        assert make(c, cap=cap)["draft_id"] == "d9"


@pytest.mark.parametrize("content", [b"not json", b'{"id": "../x"}', b'{"nope": 1}'])
def test_unreadable_success_is_check_drafts(content):
    with g.gmail_client(httpx.MockTransport(lambda r: httpx.Response(200, content=content))) as c:
        with pytest.raises(g.Refused) as e:
            make(c)
    assert e.value.reason == "check_drafts"


def test_connect_error_is_failed_and_gives_back():
    cap = g.DraftCap()
    n = []

    def answer(request):
        n.append(1)
        if len(n) == 1:
            raise httpx.ConnectError("no route", request=request)
        return httpx.Response(200, json={"id": "d1"})
    with g.gmail_client(httpx.MockTransport(answer)) as c:
        with pytest.raises(g.Failed):
            make(c, cap=cap)
        assert make(c, cap=cap)["draft_id"] == "d1"


def test_give_back_removes_only_its_own_slot():
    now = [0.0]
    cap = g.DraftCap(per_hour=2, clock=lambda: now[0])
    cap.take(GID, R1)            # t=0
    now[0] = 100.0
    cap.take(GID, R2)            # t=100
    cap.give_back(GID, R2)       # must remove t=100, not t=0
    now[0] = 3650.0              # t=0 expired, so two fit again only if t=100 was removed
    cap.take(GID, "77777777-7777-4777-8777-777777777773")
    cap.take(GID, "77777777-7777-4777-8777-777777777774")


def test_concurrent_takes_never_pass_the_cap():
    import threading
    cap = g.DraftCap(per_hour=20)
    ok, errs = [], []

    def one(i):
        try:
            cap.take(GID, "77777777-7777-4777-8777-%012d" % i)
            ok.append(i)
        except g.Refused:
            errs.append(i)
    ts = [threading.Thread(target=one, args=(i,)) for i in range(60)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(ok) == 20 and len(errs) == 40
