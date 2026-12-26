"""Mail as declared calls: the same requests leave and the same facts come back as from the Gmail module, against one recorded
service; a draft is made at most once; nothing sends. No network, no real token."""
from __future__ import annotations

import copy
import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from fake_gmail import FakeGmail
from test_declared_connection import BROKER_ID, GRANT, PERSON, PUBLIC_IP, Conns, FakeCore
from vexa_broker.calls import declared_call, mail_form, request as rr
from vexa_broker.connections import catalog as cx
from vexa_broker.google import brain_gmail as g
from vexa_broker.store import StoreUnavailable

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
    d = rr.Door(broker, core_public_key=None, boxes={}, broker_id=BROKER_ID, grants=core, kept=rr.KeptAnswers(broker), cap=g.DraftCap())
    d.connections, d.keys = Conns(copy.deepcopy(MAIL)), Keys()
    return d


def ask(door, call="gmail.drafts.create", args=ARGS, rid=R1, **more):
    req = {"v": 1, "request_id": rid, "connection": "mail", "call": call, "args": args, "as": PERSON, "grant": GRANT,
           "sent_at": datetime.now(timezone.utc).isoformat(), **more}
    return door._answer(req, rid, rr.fingerprint(req))


def drafts(fake):
    return [r for r in fake.requests if r["method"] == "POST"]


def test_the_connection_fits():
    assert cx.fits(MAIL) == ""


@pytest.mark.parametrize("change", [
    {"method": "GET"}, {"args": ["to"]}, {"args": ["to", "body", "bcc"]}, {"fixed": {"message": "x"}}, {"body": {"a": "{to}"}},
    {"path": ME + "/{to}/drafts"}, {"form": "read"}, {"form": "other"}, {"path": ME + "/drafts/send"}])
def test_a_compose_call_that_takes_or_sends_anything_else_does_not_fit(change):
    body = copy.deepcopy(MAIL)
    body["calls"]["gmail.drafts.create"].update(change)
    assert cx.fits(body)


@pytest.mark.parametrize("args", [ARGS, REPLY, {**ARGS, "cc": ["a@example.test", "b@example.test"]}])
def test_the_same_draft_leaves_as_from_the_module(door, fake, args):
    got = ask(door, args=args)
    with g.gmail_client(fake.transport()) as http:
        old = g.drafts_create(http, {"access_token": "fake-access", "scope": g.DRAFT_SCOPE}, args, request_id=R1, grant_id=GRANT,
                              cap=g.DraftCap())
    new, was = drafts(fake)
    assert {**new, "host": was["host"]} == was          # a declared call goes to the checked address of its host
    assert got["status"] == "ok" and set(got["answer"]) == {"id", "message"} and old["draft_id"] == "d2" and got["answer"]["id"] == "d1"


def test_the_same_message_and_history_are_read_as_by_the_module(door, fake):
    fake.add("m1")
    fake.add("m2", auth_results=("evil.example; dmarc=pass",))
    box = g.Mailbox("gmail-info", "info@example.test", "mail")
    with g.gmail_client(fake.transport()) as http:
        for i, mid in enumerate(("m1", "m2")):
            old = g.messages_get(http, {"access_token": "fake-access"}, {"id": mid}, mailbox=box)
            new = ask(door, "gmail.messages.get", {"id": mid}, rid=(R1, R2)[i])["answer"]
            assert new == {k: v for k, v in old.items() if k not in ("mailbox", "web_url")}
        assert new["auth"] == "none"
        page = ask(door, "gmail.history.list", {"startHistoryId": "500"}, rid=R1.replace("7", "8"))["answer"]
        old = g.history_list(http, {"access_token": "fake-access"}, {"startHistoryId": "500"})
    assert [a["message"]["id"] for h in page["history"] for a in h["messagesAdded"]] == old["message_ids"]
    assert page["historyId"] == old["cursor"]
    asked = [r["query"] for r in fake.requests if r["path"].endswith("/history")]
    assert asked[0] == asked[1]


@pytest.mark.parametrize("bad", [{**ARGS, "to": "a@example.test, b@example.test"},
                                 {**ARGS, "to": "=?utf-8?q?a=40example.test=2Cb=40example.test=2Cc?=@example.test"},
                                 {**ARGS, "cc": ["=?utf-8?b?YUBleGFtcGxlLnRlc3Q=?=@example.test"]}, {**ARGS, "subject": "hi\r\nBcc: x@example.test"},
                                 {**ARGS, "cc": ["c%d@example.test" % i for i in range(6)]}, {**ARGS, "thread": "tm1"}])
def test_a_message_that_is_not_one_plain_mail_never_leaves(door, fake, bad):
    assert ask(door, args=bad)["reason"] == "bad_args"
    assert not fake.requests


ODD = [{"subject": "one\u2028two"}, {"subject": "one\x0btwo"}, {"subject": "one\x85two"}]


@pytest.mark.parametrize("odd", ODD)
def test_a_mail_that_cannot_be_written_is_a_bad_argument(door, fake, odd):
    assert ask(door, args={**ARGS, **odd})["reason"] == "bad_args"
    with g.gmail_client(fake.transport()) as http, pytest.raises(g.Refused, match="bad_args"):
        g.drafts_create(http, {"access_token": "fake-access", "scope": g.DRAFT_SCOPE}, {**ARGS, **odd}, request_id=R1, grant_id=GRANT,
                        cap=g.DraftCap())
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
    door.cap = g.DraftCap()                                  # a broker started again remembers only what it kept
    assert ask(door)["reason"] == mail_form.UNCONFIRMED and len(drafts(fake)) == 1


def test_nothing_leaves_when_the_mark_cannot_be_kept(door, fake, monkeypatch):
    def down(*a, **k):
        raise StoreUnavailable("down")

    monkeypatch.setattr(door.kept, "keep", down)
    assert ask(door)["reason"] == "store_unavailable" and not fake.requests


def test_the_hourly_cap_holds_whatever_the_connection_says(door, fake):
    rid = "77777777-7777-4777-8777-7777777777%02d"
    got = [ask(door, rid=rid % i) for i in range(g.DRAFTS_PER_HOUR + 1)]
    assert [a["status"] for a in got[:-1]] == ["ok"] * g.DRAFTS_PER_HOUR and got[-1]["reason"] == "draft_cap"


def test_no_other_way_to_a_call_composes(door, fake):
    with pytest.raises(g.Refused, match="compose_call"):
        declared_call.call(MAIL, "gmail.drafts.create", ARGS, "fake-access", person=PERSON)
    with pytest.raises(g.Refused, match="compose_call"):
        door.run_listed({"request_id": R1, "connection": "mail", "call": "gmail.drafts.create", "args": ARGS, "as": PERSON, "grant": GRANT,
                         "relay": True}, MAIL)
    assert not fake.requests


def test_the_contracts_mail_example_fits():
    golden = Path(__file__).resolve().parents[2] / "brain/shared/contracts/broker.v1/golden"
    body = json.loads(next(golden.glob("accept-18-*")).read_text())["value"]
    assert cx.fits(body) == ""
