"""THE NO-SEND BUILD CHECK (§5). Each test fails the build:

1. the allowlist of Gmail requests is exactly the reviewed one (a change here is a reviewed change);
2. no file in src/ names a Gmail send endpoint (the SMTP, Telegram and custom-service senders that
   were once named exemptions were deleted on R21). The declared configuration's half of design
   §5.2 is the broker.v1 schema's path `not` pattern (the brain's contract goldens refuse-19..27).
   A scan can be dodged by splitting a string; the runtime guard (check 3, brain_gmail.ALLOWED) is
   the control, this is the tripwire;
3. every declared Gmail call, run once against the recording fake Gmail, records no send, import,
   insert or settings path;
4. the broker mounts only the owned routes of broker-routes.v1.json: no SMTP credential, /call, /draft,
   /draft-update or /calendar-event route exists (deleted on R21; tests/test_route_table.py).
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from credential_broker import brain_gmail as g
from credential_broker import route_table
from credential_broker.app import create_app
from fake_gmail import FakeGmail

SRC = Path(__file__).resolve().parents[1] / "src" / "credential_broker"

# --- 1 ------------------------------------------------------------------------------------------
REVIEWED = [
    ("GET", r"/gmail/v1/users/me/history", {"startHistoryId", "historyTypes", "labelId", "maxResults"}),
    ("GET", r"/gmail/v1/users/me/messages", {"q", "maxResults"}),
    ("GET", r"/gmail/v1/users/me/messages/(?!(?:send|import|insert|batchDelete|batchModify|trash|untrash|modify)$)"
            r"[A-Za-z0-9_-]{1,128}", {"format"}),
    ("POST", r"/gmail/v1/users/me/drafts", set()),
    ("GET", r"/gmail/v1/users/me/profile", set()),
]


def test_gmail_allowlist_is_exactly_the_reviewed_one():
    assert [(m, rx.pattern, set(k)) for m, rx, k in g.ALLOWED] == REVIEWED
    assert g.GMAIL_HOST == "gmail.googleapis.com"
    assert set(g.SCOPE_OF) == {"gmail.history.list", "gmail.messages.list", "gmail.messages.get",
                               "gmail.drafts.create"}
    assert all(m != "POST" or rx.pattern == r"/gmail/v1/users/me/drafts" for m, rx, _ in g.ALLOWED)


# --- 2 ------------------------------------------------------------------------------------------
SEND = re.compile(r"(?i)(/messages/send|/drafts/send|upload/gmail|messages\.send|drafts\.send|"
                  r"gmail[^\n\"']{0,80}[/.:]send\b|\bsendAs\b|forwardingAddresses|/settings/)")
#: No exemptions: the files that sent by other means (SMTP, Telegram) were deleted on R21.
EXEMPT: dict[str, str] = {}


def test_no_source_names_a_gmail_send_endpoint():
    hits = []
    for path in sorted(SRC.rglob("*")):
        if path.is_file() and path.suffix in (".py", ".json", ".txt", ".toml", ".yaml", ".yml", ".md"):
            text = path.read_text(errors="replace")
            for m in SEND.finditer(text):
                if path.name not in EXEMPT:
                    hits.append(f"{path.name}: {m.group(0)}")
    assert hits == []


def test_the_scan_would_catch_a_send(tmp_path):
    for bad in ('"https://gmail.googleapis.com/gmail/v1/users/me/messages/send"',
                "'/upload/gmail/v1/users/me/messages/send'", "client.drafts.send(", "gmail.users.messages.send"):
        assert SEND.search(bad), bad


# --- 3 ------------------------------------------------------------------------------------------
def test_every_declared_call_against_the_recording_fake_records_no_send():
    fake = FakeGmail()
    value_r = {"access_token": "fake-access", "scope": "https://www.googleapis.com/auth/gmail.readonly"}
    value_d = {"access_token": "fake-access", "scope": "https://www.googleapis.com/auth/gmail.compose"}
    box = g.Mailbox("gmail-info", "info@example.test", "support")
    start = str(fake.history_id)
    fake.add("m1")
    with g.gmail_client(fake.transport()) as http:
        g.history_list(http, value_r, {"startHistoryId": start})
        g.messages_list(http, value_r, {})
        g.messages_get(http, value_r, {"id": "m1"}, mailbox=box)
        g.drafts_create(http, value_d, {"to": "customer@example.test", "subject": "Re", "body": "b",
                                        "thread": "tm1", "in_reply_to": "<m1@example.test>"},
                        request_id="77777777-7777-4777-8777-777777777777",
                        grant_id="44444444-4444-4444-8444-444444444444", cap=g.DraftCap())
        for method, url, hdr in (
                ("POST", "https://gmail.googleapis.com/gmail/v1/users/me/messages/send", {}),
                ("POST", "https://gmail.googleapis.com/gmail/v1/users/me/drafts/send", {}),
                ("POST", "https://gmail.googleapis.com/upload/gmail/v1/users/me/messages/send", {}),
                ("POST", "https://www.googleapis.com/upload/gmail/v1/users/me/messages/send", {}),
                ("POST", "https://gmail.googleapis.com/gmail/v1/users/me/drafts", {"X-HTTP-Method-Override": "PUT"})):
            with pytest.raises(g.Refused):
                http.request(method, url, headers=hdr)
    paths = [(r["method"], r["path"]) for r in fake.requests]
    assert len(paths) == 5                       # history, profile, list, get, drafts
    for method, path in paths:
        assert not re.search(r"(send|import|insert)$", path) and "/settings" not in path, path
    assert [p for p in paths if p[0] != "GET"] == [("POST", "/gmail/v1/users/me/drafts")]


# --- 4 ------------------------------------------------------------------------------------------
LEGACY_SEND = ("/api/internal/mail/smtp-credential", "/api/connections/{cid}/call", "/api/connections/{cid}/draft",
               "/api/connections/{cid}/draft-update", "/api/connections/{cid}/calendar-event")


def table(app):
    return route_table.table(app)


def test_the_broker_mounts_exactly_the_owned_routes(broker):
    routes = table(create_app(broker, routes="brain"))
    assert routes == route_table.pairs(route_table.load())
    assert not any(p in LEGACY_SEND for _, p in routes)


def test_unknown_deployment_refused(broker):
    for name in ("all", "everything", ""):
        with pytest.raises(ValueError):
            create_app(broker, routes=name)


def test_health_shape_is_the_contract_one(broker):
    # credential-broker.v1 Health is additionalProperties:false: the deployment is not reported there
    from fastapi.testclient import TestClient
    assert set(TestClient(create_app(broker, routes="brain")).get("/health").json()) == {"status", "service", "store"}


def test_table_records_routes_without_methods():
    class Mount:
        path = "/x"
    assert route_table._pairs(Mount()) == {("*", "/x", "Mount")}

