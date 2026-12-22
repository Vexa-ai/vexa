"""G45: a package declares a person's OAuth account as data, `credential.oauth2`, for any client in broker.v1's allow-list;
the broker holds it to that client's allow-list on this deployment (oauth_clients.v1) instead of a pin per Connection.

Google Calendar and Gmail run on the same Google client, each with its own scopes; the live google-calendar node (as the
brain holds it on 7 Dec 2026) runs unchanged; a Gmail draft is answered under a person's grant and a send never leaves."""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path

import pytest

from credential_broker import connections as cx, declared_call
from credential_broker.grants import Refused
from conftest import nodes
from test_credential_account import Conns, refused, world  # noqa: F401  (world: the request door over a made-up upstream)
from test_declared_connection import GRANT, PERSON

ROOT = Path(__file__).resolve().parents[2]
GOLDEN = ROOT / "core" / "contracts" / "broker.v1" / "golden"
#: the deployment's OAuth allow-list: the file BROKER_OAUTH_CLIENTS names, else <top>/deploy/oauth-clients.v1.json beside core/brain/
CLIENTS_FILE = Path(os.environ.get("BROKER_OAUTH_CLIENTS") or ROOT.parent / "deploy" / "oauth-clients.v1.json")
if not CLIENTS_FILE.is_file():
    pytest.skip("no oauth_clients.v1 file at %s (set BROKER_OAUTH_CLIENTS)" % CLIENTS_FILE, allow_module_level=True)
CLIENTS = cx.load_oauth_clients(str(CLIENTS_FILE))


def golden(prefix):
    return json.loads(next(GOLDEN.glob(prefix + "-*.json")).read_text())["value"]


GMAIL = golden("accept-18")
CALENDAR = golden("accept-17")
#: the live google-calendar Connection node (rev 4, written 2 Dec 2026 10:40Z), byte for byte as the brain answers it
LIVE = json.loads(r'''{"kind": "Connection", "name": "google-calendar", "host": "www.googleapis.com", "auth": "person",
 "credential": {"provider": "google_calendar", "oauth2": {"client": "google", "authorize": "https://accounts.google.com/o/oauth2/v2/auth",
   "token": "https://oauth2.googleapis.com/token",
   "scopes": ["https://www.googleapis.com/auth/calendar.events.readonly", "https://www.googleapis.com/auth/calendar.calendarlist.readonly"],
   "params": {"access_type": "offline", "prompt": "select_account consent"}, "account": {"call": "calendar.primary", "at": "id"}}},
 "grant_days": 365,
 "hook": {"scheme": "token", "spec": {"token_header": "x-goog-channel-token", "id_headers": ["x-goog-channel-id", "x-goog-message-number"],
   "keep_headers": ["x-goog-channel-id", "x-goog-resource-id", "x-goog-resource-state", "x-goog-channel-expiration"]}},
 "calls": {
  "calendar.watch": {"method": "POST", "path": "/calendar/v3/calendars/{resource}/events/watch", "args": ["resource", "channel_id"],
   "body": {"id": "{channel_id}", "type": "web_hook", "address": "{hook.url}", "token": "{hook.token}"}, "money": false,
   "cap": {"n": 20, "per": "hour"}, "keep": ["id", "resourceId", "expiration"]},
  "calendar.unwatch": {"method": "POST", "path": "/calendar/v3/channels/stop", "args": ["channel_id", "resource_id"],
   "body": {"id": "{channel_id}", "resourceId": "{resource_id}"}, "money": false, "cap": {"n": 20, "per": "hour"}},
  "calendar.events": {"method": "GET", "path": "/calendar/v3/calendars/{resource}/events",
   "args": ["resource", "sync_token", "pageToken", "timeMin", "timeMax", "singleEvents", "maxResults"], "query": {"syncToken": "{sync_token}"},
   "money": false, "cap": {"n": 120, "per": "hour"},
   "keep": ["nextSyncToken", "nextPageToken", "items.id", "items.iCalUID", "items.status", "items.summary", "items.start.dateTime",
            "items.start.date", "items.end.dateTime", "items.hangoutLink", "items.location", "items.conferenceData.entryPoints.uri",
            "items.conferenceData.entryPoints.entryPointType", "items.attendees.self", "items.attendees.responseStatus",
            "items.organizer.self", "items.creator.self", "items.description"]},
  "calendar.list": {"method": "GET", "path": "/calendar/v3/users/me/calendarList", "args": ["minAccessRole", "maxResults"], "money": false,
   "cap": {"n": 60, "per": "hour"}, "keep": ["items.id", "items.summary", "items.primary", "items.accessRole", "nextPageToken"]},
  "calendar.primary": {"method": "GET", "path": "/calendar/v3/users/me/calendarList/primary", "args": [], "money": false,
   "cap": {"n": 60, "per": "hour"}, "keep": ["id"]}}}''')


# ---- the live node and the two Google Connections ------------------------------------------------------------------------------
def test_the_live_google_calendar_node_runs_unchanged():
    assert cx.fits(LIVE) == "" and cx.pinned(LIVE) == "" and cx.held(LIVE, CLIENTS) == ""
    c = cx.Connections("http://core:8000", "/nonexistent", "11111111-1111-4111-8111-111111111111")
    c._by_name = {"google-calendar": LIVE}
    assert c.oauth("google_calendar", CLIENTS) == (LIVE, "")


def test_google_calendar_and_gmail_run_on_one_google_client_each_with_its_own_scopes():
    for body in (CALENDAR, GMAIL):
        assert cx.fits(body) == "" and cx.pinned(body) == "" and cx.held(body, CLIENTS) == "", body["name"]
    assert CALENDAR["credential"]["oauth2"]["client"] == GMAIL["credential"]["oauth2"]["client"] == "google"
    assert not set(CALENDAR["credential"]["oauth2"]["scopes"]) & set(GMAIL["credential"]["oauth2"]["scopes"])
    c = cx.Connections("http://core:8000", "/nonexistent", "11111111-1111-4111-8111-111111111111")
    c._by_name = {"google-calendar": CALENDAR, "gmail": GMAIL}
    assert c.oauth("gmail", CLIENTS) == (GMAIL, "") and c.oauth("google_calendar", CLIENTS) == (CALENDAR, "")


def _gmail(**oauth2):
    b = copy.deepcopy(GMAIL)
    b["credential"]["oauth2"].update(oauth2)
    return b


@pytest.mark.parametrize("change,why", [
    ({"authorize": "https://accounts.example.com/o/oauth2/v2/auth"}, "oauth2 authorize"),
    ({"token": "https://oauth2.example.com/token"}, "oauth2 token"),
    ({"client": "acme2"}, "oauth2 client"),
    ({"scopes": ["https://mail.google.com/"]}, "oauth2 scopes"),
    ({"scopes": ["https://www.googleapis.com/auth/gmail.send"]}, "oauth2 scopes"),
])
def test_a_block_outside_broker_v1s_allow_list_never_runs(change, why):
    assert cx.fits(_gmail(**change)) == why


def test_a_scope_the_deployment_does_not_let_the_client_ask_for_is_not_run():
    b = _gmail(scopes=["https://www.googleapis.com/auth/calendar.readonly"])     # in broker.v1's list, over this deployment's ceiling
    assert cx.fits(b) == "" and cx.held(b, CLIENTS) == "oauth2 scopes over the ceiling"


G, M = "https://www.googleapis.com/auth/", "https://graph.microsoft.com/"


@pytest.mark.parametrize("scope", [G + "gmail.modify", G + "gmail.settings.basic", G + "gmail.settings.sharing", G + "gmail.insert",
                                   G + "gmail.send", G + "chat.messages", G + "chat.spaces", G + "calendar", G + "calendar.events", "https://mail.google.com/",
                                   G + "GMAIL.READONLY"])
def test_google_scopes_are_an_allow_list(scope):
    """G45 review 2: each client's scopes are enumerated; anything else is refused, not only `.send`"""
    assert cx.fits(_gmail(scopes=[G + "gmail.readonly", scope])) == "oauth2 scopes"


@pytest.mark.parametrize("scope", [M + "Mail.Send", M + "Mail.Send.Shared", M + "Mail.Read.Shared", M + "Mail.ReadWrite.Shared",
                                   M + "Calendars.ReadWrite.Shared", M + "MailboxSettings.ReadWrite", M + "MailboxSettings.Read",
                                   M + "Chat.ReadWrite", M + "Chat.Read", M + "ChatMessage.Send", M + "Calendars.ReadWrite", "Mail.Read", M + "mail.read"])
def test_microsoft_scopes_are_an_allow_list(scope):
    b = copy.deepcopy(OUTLOOK)
    b["credential"]["oauth2"]["scopes"].append(scope)
    assert cx.fits(b) == "oauth2 scopes"


def test_the_contracts_scope_lists_are_the_brokers():
    schema = json.loads((GOLDEN.parent / "broker.schema.json").read_text())
    listed = {b["if"]["properties"]["client"]["const"]: set(b["then"]["properties"]["scopes"]["items"]["enum"])
              for b in schema["$defs"]["oauth2"]["allOf"]}
    assert listed == {"google": set(cx.GOOGLE_SCOPES), "microsoft": set(cx.MICROSOFT_SCOPES)}


def test_one_connection_cannot_ask_for_anothers_scopes_or_call_its_api():
    """G45 review 4: Calendar and Gmail share the Google client; each is held to its own name's scopes and paths"""
    cal = copy.deepcopy(CALENDAR)
    cal["credential"]["oauth2"]["scopes"].append(G + "gmail.readonly")         # within the client's ceiling, not the name's
    assert cx.fits(cal) == "" and cx.held(cal, CLIENTS) == "oauth2 scopes over the ceiling"
    cal = copy.deepcopy(CALENDAR)
    cal["calls"]["mail.list"] = {"method": "GET", "path": "/gmail/v1/users/me/messages", "args": [], "money": False}
    assert cx.fits(cal) == "" and cx.held(cal, CLIENTS) == "oauth2 path not allowed"
    mail = copy.deepcopy(GMAIL)
    mail["calls"]["cal.list"] = {"method": "GET", "path": "/calendar/v3/users/me/calendarList", "args": [], "money": False}
    assert cx.held(mail, CLIENTS) == "oauth2 path not allowed"
    other = {**copy.deepcopy(GMAIL), "name": "gmail-2"}
    assert cx.held(other, CLIENTS) == "oauth2 connection not allowed"
    assert cx.held(CALENDAR, CLIENTS) == cx.held(GMAIL, CLIENTS) == cx.held(LIVE, CLIENTS) == ""


def test_the_rules_of_credential_hold():
    for change, why in (({"auth": "service"}, "credential"), ({"key_header": "X-Api-Key"}, "credential"),
                        ({"sign_in": {"signed_in": {"field": "email", "value": "a@b.co"}}}, "credential")):
        assert cx.fits({**copy.deepcopy(GMAIL), **change}) == why
    b = copy.deepcopy(GMAIL)
    b["calls"]["gmail.messages.list"]["args"].append("account")
    assert cx.fits(b) == "credential"


# ---- drafts answered, sends never ----------------------------------------------------------------------------------------------
def drafted(world, call="gmail.drafts.create", **args):  # noqa: F811
    world.core.add(GRANT, connection="gmail", state="active")
    req = {"connection": "gmail", "call": call, "args": args, "as": PERSON, "grant": GRANT, "run_as": None}
    return world.door.run_listed(req, world.door.connections.get("gmail"))


@pytest.fixture
def mail(world, broker, tmp_path):  # noqa: F811
    """the request door with Gmail running on the Google client, and the person's ready Gmail account"""
    secret = tmp_path / "google-client-secret"
    secret.write_text("fixture-google-secret\n")
    object.__setattr__(broker.settings, "oauth_allow", CLIENTS)
    object.__setattr__(broker.settings, "oauth_clients", {"google": ("fixture-google-client", str(secret))})
    broker.nodes = nodes(copy.deepcopy(GMAIL))
    world.door.connections = Conns(copy.deepcopy(GMAIL))
    world.cid = world.account(provider="gmail")
    return world


def test_a_draft_under_the_persons_grant_is_answered(mail):
    mail.up.answers["/gmail/v1/users/me/drafts"] = (200, {"id": "d1", "message": {"id": "m1", "threadId": "t1", "raw": "x"}})
    out = drafted(mail, account=mail.cid, to="a@example.test", subject="Hi", body="Hello")
    assert out == {"id": "d1", "message": {"id": "m1", "threadId": "t1"}}
    req = mail.up.requests[-1]
    assert req.method == "POST" and req.headers["host"] == "gmail.googleapis.com" and req.url.path == "/gmail/v1/users/me/drafts"
    assert req.headers["authorization"] == "Bearer tok-live"


def test_a_send_is_refused_and_nothing_leaves(mail):
    b = copy.deepcopy(GMAIL)
    b["calls"]["drafts.go"] = {"method": "POST", "path": "/gmail/v1/users/me/drafts/send", "args": ["id"], "money": False}
    assert cx.fits(b) == "call path"                              # declared: the Connection never runs
    b = copy.deepcopy(GMAIL)
    b["calls"]["drafts.do"] = {"method": "POST", "path": "/gmail/v1/users/me/drafts/{op}", "args": ["op", "id"], "money": False}
    assert cx.fits(b) == ""                                       # a place a caller fills: checked again once filled
    mail.door.connections = Conns(b)
    refused(drafted, "bad_argument", mail, call="drafts.do", account=mail.cid, op="send", id="d1")
    assert mail.up.requests == []


SENDING = ["/gmail/v1/users/me/messages/send", "/gmail/v1/users/me/drafts/send", "/v1.0/me/sendMail",
           "/v1.0/me/messages/m1/reply", "/v1.0/me/messages/m1/replyAll", "/v1.0/me/messages/m1/forward",
           "/v1/things:send", "/v1/x/SEND",
           # G45 review 3: after a dot, batches, chats and channels, forwarding and inbox rules
           "/v1.0/me/microsoft.graph.sendMail", "/v1.0/me/messages/m1/microsoft.graph.send", "/v1.0/me/messages/m1/microsoft.graph.forward",
           "/batch/gmail/v1", "/v1.0/$batch", "/v1.0/%24batch", "/v1.0/%2524batch", "/v1.0/me/chats/c1/messages",
           "/v1.0/teams/t1/channels/c1/messages", "/v1.0/chats/c1/messages/m1/replies",
           "/gmail/v1/users/me/settings/forwardingAddresses", "/gmail/v1/users/me/settings/autoForwarding",
           "/v1.0/me/mailFolders/inbox/messageRules", "/v1.0/me/mailFolders/inbox/MessageRules/r1",
           # an event answer mails the organizer or attendees
           "/v1.0/me/events/e1/accept", "/v1.0/me/events/e1/decline", "/v1.0/me/events/e1/tentativelyAccept",
           "/v1.0/me/events/e1/cancel", "/v1.0/me/events/e1/forward", "/v1.0/me/events/e1/microsoft.graph.decline"]


@pytest.mark.parametrize("path", SENDING)
def test_every_sending_path_is_refused_when_filled(path):
    with pytest.raises(Refused):
        declared_call.fill(path, {}, set())


@pytest.mark.parametrize("path", [p for p in SENDING if "$" not in p and "%" not in p])
def test_every_sending_path_is_refused_when_declared(path):
    b = copy.deepcopy(GMAIL)
    b["calls"]["extra"] = {"method": "POST", "path": path, "args": [], "money": False}
    assert cx.fits(b) == "call path"


@pytest.mark.parametrize("value", ["send", "SendMail", "microsoft.graph.sendMail", "$batch", "%24batch", "batch", "forwardingAddresses",
                                   "messageRules", "autoForwarding"])
def test_a_value_that_makes_the_filled_path_send_or_batch_is_refused(value):
    with pytest.raises(Refused):
        declared_call.fill("/v1.0/me/{op}", {"op": value}, set())


@pytest.mark.parametrize("name", ["sendUpdates", "sendNotifications", "SENDUPDATES", "sendnotifications"])
def test_no_call_asks_the_service_to_mail_people(name):
    """a Google Calendar call with sendUpdates or sendNotifications mails the attendees: never an argument, a fixed value or a key"""
    def edited(**call):
        b = copy.deepcopy(LIVE)
        b["calls"]["calendar.events"].update(call)
        return b
    ev = LIVE["calls"]["calendar.events"]
    assert cx.fits(edited(args=ev["args"] + [name])) == "call args"
    assert cx.fits(edited(fixed={name: "all"})) == "call fixed"
    assert cx.fits(edited(query={**ev["query"], name: "all"})) == "call query"
    watch = copy.deepcopy(LIVE)
    watch["calls"]["calendar.watch"]["body"][name] = "all"
    assert cx.fits(watch) == "call body"
    assert cx.fits(LIVE) == ""                                     # the live node names none of them


@pytest.mark.parametrize("path", ["/gmail/v1/users/me/drafts", "/v1.0/me/messages/m1/createReply", "/v1/sender",
                                  "/v1/resend-later", "/v1.0/me/chats", "/v1/batches", "/v1/forwarded", "/v1.0/me/messages",
                                  "/v1.0/me/calendarView", "/v1/accepted", "/v1/cancellations"])
def test_a_path_that_only_looks_like_sending_is_kept(path):
    assert declared_call.fill(path, {}, set()) == path


# ---- dot segments (G45 re-review 1): the path sent is the path checked -----------------------------------------------------------
CLIMB = "/calendar/v3/../../gmail/v1/users/me/messages"


@pytest.mark.parametrize("path", [CLIMB, "/calendar/v3/./users/me/calendarList", "/calendar/v3/users/me/calendarList/..", "/../gmail/v1",
                                  "/calendar/v3/users/me/calendarList/."])
def test_a_declared_dot_segment_never_runs(path):
    b = copy.deepcopy(CALENDAR)
    b["calls"]["extra"] = {"method": "GET", "path": path, "args": [], "money": False}
    assert cx.fits(b) == "call path"


def test_the_per_name_paths_are_held_on_the_path_as_it_is_sent():
    """had a dot segment got past fits, the per-name check still judges the resolved path: Calendar climbing to Gmail is refused"""
    b = copy.deepcopy(CALENDAR)
    b["calls"]["extra"] = {"method": "GET", "path": CLIMB, "args": [], "money": False}
    assert cx.held(b, CLIENTS) == "oauth2 path not allowed"
    assert not cx.under(CLIMB, ["/calendar/v3/"]) and cx.under("/calendar/v3/x/../y", ["/calendar/v3/"])


@pytest.mark.parametrize("path", [CLIMB, "/a/./b", "/a/b/..", "/a/b/.", "/a/b/", "/..", "/a/../../b", "/a//b", "/a/.../b", "/a/b%2e%2e/c"])
def test_resolved_is_what_the_client_sends(path):
    import httpx
    assert cx.resolved(path) == httpx.URL("https://h.test" + path).raw_path.decode()


@pytest.mark.parametrize("value", [".", "..", "%2e", "%2E", "%2e%2e", "%2E%2e", "%252e%252e", "a..b", "a/b", "a%2fb", "a%2Fb", "a\\b",
                                   "a%5cb", " x", "x ", "\tx", "%20x", "x%20", ""])
def test_a_filled_value_that_is_or_holds_a_dot_segment_slash_or_edge_space_is_refused(value):
    with pytest.raises(Refused):
        declared_call.fill("/calendar/v3/calendars/{resource}/events", {"resource": value}, set())


@pytest.mark.parametrize("value", ["primary", "a.b", "a@b.com", "x~y", "a b", "c_1-2"])
def test_an_ordinary_value_is_kept(value):
    path = declared_call.fill("/calendar/v3/calendars/{resource}/events", {"resource": value}, set())
    assert declared_call.sent_url("www.googleapis.com", path) == "https://www.googleapis.com" + path


def test_the_client_never_sends_another_path_than_the_checked_one():
    for path in (CLIMB, "/a/./b", "/a/b/.."):
        with pytest.raises(Refused):
            declared_call.sent_url("www.googleapis.com", path)


def test_the_url_httpx_sends_is_the_checked_path(mail):
    """end to end: a Gmail read by id goes out on exactly the path the broker filled and checked; a dot value sends nothing"""
    b = copy.deepcopy(GMAIL)
    b["calls"]["gmail.messages.get"] = {"method": "GET", "path": "/gmail/v1/users/me/messages/{id}", "args": ["id"], "money": False,
                                        "keep": ["id"]}
    assert cx.fits(b) == "" and cx.held(b, CLIENTS) == ""
    mail.door.connections = Conns(b)
    checked = declared_call.fill(b["calls"]["gmail.messages.get"]["path"], {"id": "m.1@x"}, set())
    mail.up.answers[checked.replace("%40", "@")] = (200, {"id": "m.1@x"})
    drafted(mail, call="gmail.messages.get", account=mail.cid, id="m.1@x")
    req = mail.up.requests[-1]
    assert req.url.raw_path.decode() == checked == "/gmail/v1/users/me/messages/m.1%40x"
    n = len(mail.up.requests)
    for bad in (".", "..", "%2e%2e"):
        refused(drafted, "bad_argument", mail, call="gmail.messages.get", account=mail.cid, id=bad)
    assert len(mail.up.requests) == n


# ---- Microsoft (slice c): the same block shape on another client -----------------------------------------------------------------
OUTLOOK = golden("accept-19")
OUTLOOK_CALENDAR = golden("accept-20")
MICROSOFT = {"authorize": ["https://login.microsoftonline.com/common/oauth2/v2.0/authorize"],
             "exchange": ["https://login.microsoftonline.com/common/oauth2/v2.0/token"],
             "scopes": ["https://graph.microsoft.com/Mail.ReadWrite", "https://graph.microsoft.com/Calendars.Read",
                        "https://graph.microsoft.com/User.Read", "offline_access"],
             "params": {"prompt": ["select_account"]},
             "connections": {"outlook-mail": {"scopes": ["https://graph.microsoft.com/Mail.ReadWrite", "https://graph.microsoft.com/User.Read",
                                                         "offline_access"], "paths": ["/v1.0/me", "/v1.0/me/messages/"]},
                             "outlook-calendar": {"scopes": ["https://graph.microsoft.com/Calendars.Read", "https://graph.microsoft.com/User.Read",
                                                             "offline_access"], "paths": ["/v1.0/me", "/v1.0/me/calendarView/"]}},
             "unechoed": ["offline_access"]}


def test_outlook_mail_and_calendar_run_on_one_microsoft_client_in_googles_block_shape(tmp_path, monkeypatch):
    f = tmp_path / "clients.json"
    f.write_text(json.dumps({"contract": "oauth_clients.v1", "clients": {"google": CLIENTS["google"], "microsoft": MICROSOFT}}))
    clients = cx.load_oauth_clients(str(f))
    monkeypatch.setattr(cx, "PINS", {**cx.PINS, "outlook-mail": {"host": "graph.microsoft.com", "key_header": None},
                                     "outlook-calendar": {"host": "graph.microsoft.com", "key_header": None}})
    for body in (OUTLOOK, OUTLOOK_CALENDAR):
        assert cx.fits(body) == "" and cx.pinned(body) == "" and cx.held(body, clients) == "", body["name"]
    assert set(OUTLOOK["credential"]["oauth2"]) == set(GMAIL["credential"]["oauth2"])          # the shape did not change
    assert cx.held(GMAIL, clients) == "" and cx.held(LIVE, clients) == ""                        # Google's still run beside it
    cal = copy.deepcopy(OUTLOOK_CALENDAR)
    cal["calls"]["mail"] = {"method": "GET", "path": "/v1.0/me/messages", "args": [], "money": False}
    assert cx.held(cal, clients) == "oauth2 path not allowed"                                   # the mail API is outlook-mail's


@pytest.mark.parametrize("change,why", [
    ({"scopes": ["https://graph.microsoft.com/Mail.Send"]}, "oauth2 scopes"),
    ({"scopes": ["https://graph.microsoft.com/Mail.Send.Shared"]}, "oauth2 scopes"),
    ({"authorize": "https://login.example.com/common/oauth2/v2.0/authorize"}, "oauth2 authorize"),
    ({"token": "https://oauth2.googleapis.com/token"}, "oauth2 token"),
    ({"authorize": "https://accounts.google.com/o/oauth2/v2/auth"}, "oauth2 authorize"),
])
def test_a_microsoft_block_outside_the_allow_list_never_runs(change, why):
    b = copy.deepcopy(OUTLOOK)
    b["credential"]["oauth2"].update(change)
    assert cx.fits(b) == why


def test_a_microsoft_client_file_wider_than_broker_v1_stops_the_boot(tmp_path):
    f = tmp_path / "clients.json"
    for bad in ({**MICROSOFT, "authorize": ["https://login.microsoftonline.com/contoso/oauth2/v2.0/authorize"]},
                {**MICROSOFT, "scopes": ["https://graph.microsoft.com/Mail.Send"]},
                {**MICROSOFT, "unechoed": ["offline_access", "openid"]}):                      # G45 review 6: unechoed within the ceiling
        f.write_text(json.dumps({"contract": "oauth_clients.v1", "clients": {"microsoft": bad}}))
        with pytest.raises(ValueError):
            cx.load_oauth_clients(str(f))


def test_a_microsoft_consent_that_does_not_echo_offline_access_is_kept(monkeypatch):
    """Microsoft's token answer names the Graph scopes and leaves out offline_access (and openid, profile, email): those are the
    client's `unechoed`, so they are not required back; anything granted still has to lie within the ceiling"""
    import httpx
    from credential_broker import providers
    o = OUTLOOK["credential"]["oauth2"]
    answer = {"access_token": "a", "refresh_token": "r", "token_type": "Bearer", "expires_in": 3600,
              "scope": "https://graph.microsoft.com/Mail.ReadWrite https://graph.microsoft.com/User.Read"}
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=answer)))
    pair = {"client_id": "fixture-microsoft-client", "client_secret": "fixture-microsoft-secret"}
    kept = providers.tokens(o, pair, ceiling=MICROSOFT["scopes"], unechoed=MICROSOFT["unechoed"], code="c", verifier="v",
                            redirect="https://r.test/cb", http=http)
    assert kept["access_token"] == "a"
    with pytest.raises(providers.ProviderError):          # without `unechoed`, the missing offline_access refuses it
        providers.tokens(o, pair, ceiling=MICROSOFT["scopes"], code="c", verifier="v", redirect="https://r.test/cb", http=http)
