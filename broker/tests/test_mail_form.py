"""Mail as declared calls, against one recorded service: what leaves and what comes back; a draft is made at most once; nothing
sends. No network, no real token."""
from __future__ import annotations

import base64
import copy
import email
import json
import threading
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from fake_gmail import FakeGmail, b64
from test_declared_connection import BROKER_ID, GRANT, PERSON, PUBLIC_IP, Conns, FakeCore
from vexa_broker.calls import declared_call, mail_form, request as rr
from vexa_broker.connections import catalog as cx
from vexa_broker.connections.grants import Refused
from vexa_broker.store import StoreUnavailable
from vexa_broker.connections import limits

ME = "/gmail/v1/users/me"
CALLS = {
    "gmail.history.list": {"method": "GET", "path": ME + "/history", "args": ["startHistoryId", "pageToken"],
                           "fixed": {"historyTypes": "messageAdded", "labelId": "INBOX", "maxResults": 100},
                           "keep": ["history.id", "history.messagesAdded.message.id", "historyId", "nextPageToken"]},
    "gmail.messages.get": {"method": "GET", "path": ME + "/messages/{id}", "args": ["id"], "fixed": {"format": "full"}, "form": "read"},
    "gmail.drafts.create": {"method": "POST", "path": ME + "/drafts", "args": sorted(cx.COMPOSE_ARGS), "form": "compose",
                            "keep": ["id", "message.id", "message.threadId"]},
}
MAIL = {"kind": "Connection", "name": "mail", "host": "gmail.googleapis.com", "auth": "person", "grant_days": 90, "calls": CALLS}
R1, R2 = ("77777777-7777-4777-8777-77777777777%d" % i for i in (1, 2))
ARGS = {"to": "customer@example.test", "subject": "Your question", "body": "Thanks, here is the answer."}
REPLY = {**ARGS, "thread": "tm1", "in_reply_to": "<m1@example.test>", "references": "<m0@example.test>"}


class Keys:
    def get(self, grant, name):
        return "fake-access"


@pytest.fixture
def fake():
    return FakeGmail()


@pytest.fixture
def door(broker, fake, monkeypatch):
    monkeypatch.setattr(cx, "PINS", {**cx.PINS, "mail": {"host": MAIL["host"], "key_header": None,
                                                         "calls": {n: cx.digest(c) for n, c in CALLS.items()}}})
    monkeypatch.setattr(declared_call, "TRANSPORT", fake.transport())
    monkeypatch.setattr(declared_call, "RESOLVER", lambda host: [PUBLIC_IP])
    monkeypatch.setattr(declared_call, "CAPS", declared_call.Caps())
    core = FakeCore()
    core.add(GRANT, connection="mail")
    d = rr.Door(broker, core_public_key=None, broker_id=BROKER_ID, grants=core, kept=rr.KeptAnswers(broker), cap=mail_form.DraftCap())
    d.connections, d.keys = Conns(copy.deepcopy(MAIL)), Keys()
    return d


def ask(door, call="gmail.drafts.create", args=ARGS, rid=R1, **more):
    req = {"v": 1, "request_id": rid, "connection": "mail", "call": call, "args": args, "as": PERSON, "grant": GRANT,
           "sent_at": datetime.now(timezone.utc).isoformat(), **more}
    return door._answer(req, rid, rr.fingerprint(req))


def drafts(fake):
    return [r for r in fake.requests if r["method"] == "POST"]


def letter(request):
    """the message a draft leaves with, read back, and the thread it is put in"""
    message = json.loads(request["body"])["message"]
    return email.message_from_bytes(base64.urlsafe_b64decode(message["raw"])), message.get("threadId")


def test_the_connection_fits():
    assert cx.fits(MAIL) == ""


@pytest.mark.parametrize("change", [
    {"method": "GET"}, {"args": ["to"]}, {"args": ["to", "body", "bcc"]}, {"fixed": {"message": "x"}}, {"body": {"a": "{to}"}},
    {"path": ME + "/{to}/drafts"}, {"form": "read"}, {"form": "other"}, {"path": ME + "/drafts/send"}])
def test_a_compose_call_that_takes_or_sends_anything_else_does_not_fit(change):
    body = copy.deepcopy(MAIL)
    body["calls"]["gmail.drafts.create"].update(change)
    assert cx.fits(body)


def test_a_draft_leaves_as_one_plain_mail_and_nothing_else(door, fake):
    got = ask(door, args={**ARGS, "cc": ["a@example.test", "b@example.test"]})
    assert got["status"] == "ok" and got["answer"] == {"id": "d1", "message": {"id": "md1", "threadId": "tnew"}}
    assert [(r["method"], r["path"]) for r in fake.requests] == [("POST", ME + "/drafts")]
    mail, thread = letter(fake.requests[0])
    assert (mail["To"], mail["Cc"], mail["Bcc"]) == (ARGS["to"], "a@example.test, b@example.test", None)
    assert (mail["Subject"], mail.get_payload().strip()) == (ARGS["subject"], ARGS["body"])
    assert mail["X-Vexa-Request-Id"] == R1 and mail["In-Reply-To"] is None and thread is None


def test_a_reply_is_put_in_its_thread(door, fake):
    assert ask(door, args=REPLY)["status"] == "ok"
    mail, thread = letter(fake.requests[0])
    assert thread == "tm1" and mail["Subject"] == "Re: " + ARGS["subject"]
    assert (mail["In-Reply-To"], mail["References"]) == ("<m1@example.test>", "<m0@example.test> <m1@example.test>")


def test_a_message_and_the_history_are_read(door, fake):
    fake.add("m1", subject="Hello", body="Hi there")
    got = ask(door, "gmail.messages.get", {"id": "m1"})["answer"]
    assert (got["id"], got["threadId"], got["labels"], got["is_draft"]) == ("m1", "tm1", ["INBOX"], False)
    assert (got["headers"]["subject"], got["headers"]["message-id"], got["body"]) == ("Hello", "<m1@example.test>", "Hi there")
    assert got["auth"] == "pass" and got["truncated"] is False and got["attachments_included"] is False
    page = ask(door, "gmail.history.list", {"startHistoryId": "500"}, rid=R2)["answer"]
    assert page == {"history": [{"id": "501", "messagesAdded": [{"message": {"id": "m1"}}]}], "historyId": "501"}
    assert fake.requests[-1]["query"] == {"startHistoryId": ["500"], "historyTypes": ["messageAdded"], "labelId": ["INBOX"], "maxResults": ["100"]}


def test_a_page_of_a_mail_is_read_as_its_words(door, fake):
    fake.add("m1")
    fake.messages["m1"]["payload"].update(mimeType="text/html", body={"data": b64("<style>x</style><p>Hi</p><script>y</script>")})
    fake.messages["m1"]["labelIds"] = ["DRAFT"]
    got = ask(door, "gmail.messages.get", {"id": "m1"})["answer"]
    assert got["body"].strip() == "Hi" and got["is_draft"] is True


@pytest.mark.parametrize("lines,auth", [
    (["mx.google.com; spf=pass smtp.mailfrom=a.test; dmarc=pass"], "pass"),
    (["mx.google.com; spf=fail smtp.mailfrom=a.test; dmarc=pass"], "fail"),
    (["mx.google.com; spf=pass smtp.mailfrom=a.test"], "none"),
    (["evil.example; dmarc=pass"], "none"),
    (["mx.google.com; spf=softfail", "mx.google.com; dmarc=pass"], "none"),                    # only the first line is the receiving server's
    (["mx.google.com; spf=none (a; dmarc=pass) smtp.mailfrom=a.test"], "none"),                # a comment is the sender's words
    (["mx.google.com; dmarc=fail; dmarc=pass"], "fail"),
    ([], "none")])
def test_what_the_receiving_server_said_of_the_sender(lines, auth):
    assert mail_form.mail_auth([{"name": "Authentication-Results", "value": v} for v in lines]) == auth


@pytest.mark.parametrize("bad", [{**ARGS, "to": "a@example.test, b@example.test"},
                                 {**ARGS, "to": "=?utf-8?q?a=40example.test=2Cb=40example.test=2Cc?=@example.test"},
                                 {**ARGS, "cc": ["=?utf-8?b?YUBleGFtcGxlLnRlc3Q=?=@example.test"]}, {**ARGS, "subject": "hi\r\nBcc: x@example.test"},
                                 {**ARGS, "cc": ["c%d@example.test" % i for i in range(6)]}, {**ARGS, "thread": "tm1"},
                                 {**ARGS, "to": "Name <a@example.test>"}, {**ARGS, "to": "a@example.test\u2028"}, {**ARGS, "body": "x" * 50001},
                                 {**ARGS, "cc": ["ok@example.test\r\nBcc: x@example.test"]}, {**REPLY, "thread": "../send"},
                                 {**REPLY, "in_reply_to": "<m1@example.test>\r\nBcc: x@example.test"}, {**REPLY, "references": "<a> junk"}])
def test_a_message_that_is_not_one_plain_mail_never_leaves(door, fake, bad):
    assert ask(door, args=bad)["reason"] == "bad_args"
    assert not fake.requests


ODD = [{"subject": "one\u2028two"}, {"subject": "one\x0btwo"}, {"subject": "one\x85two"}]


@pytest.mark.parametrize("odd", ODD)
def test_a_mail_that_cannot_be_written_is_a_bad_argument(door, fake, odd):
    assert ask(door, args={**ARGS, **odd})["reason"] == "bad_args"
    assert not fake.requests


@pytest.mark.parametrize("cc", [["b@example.test", ".c@example.test"], ["b@example.test", ".@x.test?=.y"]])
def test_an_odd_address_is_written_or_refused_and_nothing_else(cc):
    """Which of the two it is depends on the library's version."""
    try:
        assert mail_form.draft_message("a@example.test", "Hello", "Hi", cc=cc)
    except mail_form.ProviderError as why:
        assert "cannot be written" in str(why)


@pytest.mark.parametrize("why", mail_form.UNWRITABLE)
def test_whatever_the_writer_raises_is_one_refusal(monkeypatch, why):
    def cannot(*a, **k):
        raise why("cannot be written")
    monkeypatch.setattr(mail_form, "_written", cannot)
    with pytest.raises(mail_form.ProviderError):
        mail_form.draft_message("a@example.test", "Hello", "Hi")


def test_the_same_request_makes_one_draft(door, fake):
    first = ask(door)
    assert ask(door) == first and len(drafts(fake)) == 1


@pytest.mark.parametrize("status", [500, 503, 409, 302])
def test_an_answer_that_leaves_it_open_is_never_tried_again(door, fake, status):
    fake.fail_next = status
    assert ask(door)["reason"] == mail_form.UNCONFIRMED
    assert ask(door)["reason"] == mail_form.UNCONFIRMED and len(drafts(fake)) == 1


def test_no_answer_is_never_tried_again(door, fake):
    fake.timeout_next = True
    assert ask(door)["reason"] == mail_form.UNCONFIRMED
    assert ask(door)["reason"] == mail_form.UNCONFIRMED and not drafts(fake)


@pytest.mark.parametrize("body", [b"", b"not json", b"{}", b"[]"])
def test_an_answer_without_a_drafts_id_leaves_it_open(door, monkeypatch, body):
    monkeypatch.setattr(declared_call, "TRANSPORT", httpx.MockTransport(lambda r: httpx.Response(200, content=body)))
    assert ask(door)["reason"] == mail_form.UNCONFIRMED


def test_a_draft_certainly_not_made_may_be_tried_again(door, fake):
    fake.fail_next = 429
    assert ask(door)["status"] == "failed"
    assert ask(door)["status"] == "ok"


def test_a_stop_after_the_call_left_is_not_followed_by_a_second_draft(door, fake, monkeypatch):
    class Stopped(BaseException):
        pass

    def stop(*a, **k):
        raise Stopped

    monkeypatch.setattr(mail_form, "made", stop)
    with pytest.raises(Stopped):
        ask(door)
    monkeypatch.undo()
    door.cap = mail_form.DraftCap()                                  # a broker started again remembers only what it kept
    assert ask(door)["reason"] == mail_form.UNCONFIRMED and len(drafts(fake)) == 1


def test_nothing_leaves_when_the_mark_cannot_be_kept(door, fake, monkeypatch):
    def down(*a, **k):
        raise StoreUnavailable("down")

    monkeypatch.setattr(door.kept, "keep", down)
    assert ask(door)["reason"] == "store_unavailable" and not fake.requests


def test_the_hourly_cap_holds_whatever_the_connection_says(door, fake):
    rid = "77777777-7777-4777-8777-7777777777%02d"
    got = [ask(door, rid=rid % i) for i in range(limits.USUAL["drafts_an_hour"] + 1)]
    assert [a["status"] for a in got[:-1]] == ["ok"] * limits.USUAL["drafts_an_hour"] and got[-1]["reason"] == "draft_cap"


def test_a_draft_not_made_gives_back_its_own_place_in_the_hour_and_no_other(monkeypatch):
    monkeypatch.setattr(limits, "_said", {})
    limits.hear({"drafts_an_hour": 2})
    now = [0.0]
    cap = mail_form.DraftCap(clock=lambda: now[0])
    cap.take(GRANT, "a")
    now[0] = 100.0
    cap.take(GRANT, "b")
    cap.give_back(GRANT, "b")
    now[0] = 3650.0                                          # the first is an hour old: two fit only if the second was the one given back
    cap.take(GRANT, "c")
    cap.take(GRANT, "d")
    with pytest.raises(Refused, match="draft_cap"):
        cap.take(GRANT, "e")
    with pytest.raises(Refused, match="already_drafted"):
        cap.take(GRANT, "c")


def test_drafts_asked_at_once_never_pass_the_cap():
    cap, made = mail_form.DraftCap(), []

    def one(i):
        try:
            cap.take(GRANT, str(i))
            made.append(i)
        except Refused:
            pass
    asked = [threading.Thread(target=one, args=(i,)) for i in range(3 * limits.USUAL["drafts_an_hour"])]
    for t in asked:
        t.start()
    for t in asked:
        t.join()
    assert len(made) == limits.USUAL["drafts_an_hour"]


def test_no_other_way_to_a_call_composes(door, fake):
    with pytest.raises(Refused, match="compose_call"):
        declared_call.call(MAIL, "gmail.drafts.create", ARGS, "fake-access", person=PERSON)
    with pytest.raises(Refused, match="compose_call"):
        door.run_listed({"request_id": R1, "connection": "mail", "call": "gmail.drafts.create", "args": ARGS, "as": PERSON, "grant": GRANT,
                         "relay": True}, MAIL)
    assert not fake.requests


def test_the_contracts_mail_example_fits():
    golden = Path(__file__).resolve().parents[2] / "brain/shared/contracts/broker/golden"
    body = json.loads(next(golden.glob("accept-18-*")).read_text())["value"]
    assert cx.fits(body) == ""
