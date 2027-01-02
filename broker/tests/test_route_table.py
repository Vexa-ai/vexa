"""THE ROUTE TABLE BUILD CHECK (delete every send or hand-out
route nothing owns). Each test fails the build:

1. the app serves exactly the routes `broker-routes.v1.json` lists for its deployment, each classed and owned, and a send or
   credential-handout route names the ruling that allows it;
2. a send route without an owner, an unlisted route (a HEAD-only one too), or a listed route nobody
   serves stops the app, and so does a deployment name not in the file;
3. every deleted route answers as missing, signed (GET and POST, the only methods an assertion
   signs) as every role the broker still holds, with and without a trailing slash (404, the
   framework's own); every other method, and unsigned calls or a role it no longer holds, 401;
4. no source file names the deleted senders (SMTP, Telegram, custom-service calls, calendar invites
   to guests, Git and model-key hand-outs), but for the folder and the rows of the deployment `own`; and no file at all names
   an address by which Gmail sends;
5. `brain` and `bots` serve the routes named here and no other, and `own` is never mounted with a brain.
"""
from __future__ import annotations

import copy
import json
import re
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi import FastAPI

from vexa_broker import routes as route_table
from vexa_broker.app import create_app
from vexa_broker.door.refusals import OWN_ROUTE
from vexa_broker.broker import Broker

SRC = Path(route_table.__file__).parent
CID = "0123456789abcdef0123456789abcdef"

#: Every deleted route, and what owned it in the brain: nothing.
DELETED = [
    ("POST", "/api/internal/mail/smtp-credential"),       # SMTP password hand-out (sensors role)
    ("POST", "/api/connections/{cid}/call"),              # custom-service POST: Telegram sendMessage, any HTTPS
    ("POST", "/api/connections/{cid}/custom-secret"),     # stores the secret /call used
    ("POST", "/api/connections/{cid}/oauth-application"), # a custom service's OAuth application
    ("POST", "/api/connections/{cid}/prepare"),           # a custom service's prepared setup
    ("POST", "/api/connections/{cid}/request"),           # re-ask a setup (terminal)
    ("POST", "/api/connections/{cid}/read"),              # Gmail/Calendar account reads (terminal)
    ("POST", "/api/connections/{cid}/draft"),             # Gmail draft outside the reviewed Grants
    ("POST", "/api/connections/{cid}/draft-update"),      # replace a Gmail draft
    ("POST", "/api/connections/{cid}/calendar-event"),    # calendar write that can mail the guests
    ("GET", "/api/preferences"),                          # the policy the deleted writes read
    ("POST", "/api/preferences"),
    ("POST", "/api/internal/git-secret"),                 # Git token / deploy-key hand-out
    ("POST", "/api/internal/signals/model-key"),          # model key hand-out
]


@pytest.fixture
def spec():
    return route_table.load()


# --- 1 ------------------------------------------------------------------------------------------
def test_the_app_serves_exactly_the_owned_list(broker, spec):
    assert route_table.problems(spec) == []
    assert route_table.table(create_app(broker, routes="brain")) == route_table.pairs(route_table.served(spec, "brain"))


def test_every_send_or_handout_route_names_owner_and_ruling(spec):
    for r in spec["routes"]:
        assert r["class"] in route_table.CLASSES and r["owner"].strip()
        if r["class"] in route_table.OWNED:
            assert r["ruling"].strip(), r


def test_no_deleted_route_is_listed(spec):
    """in no deployment but `own`, whose own service signs the calls (own_caller/)"""
    for r in spec["routes"]:
        assert (r["method"], r["path"]) not in DELETED or r["deployments"] == ["own"], r


# --- 2 ------------------------------------------------------------------------------------------
@pytest.mark.parametrize("change,needle", [
    (lambda r: r.update(owner=None), "no owner"),
    (lambda r: r.update(owner="  "), "no owner"),
    (lambda r: r.pop("ruling"), "names the ruling"),
    (lambda r: r.update({"class": "maybe"}), "class must be"),
])
def test_an_unowned_send_route_stops_the_app(broker, spec, monkeypatch, change, needle):
    bad = copy.deepcopy(spec)
    change(next(r for r in bad["routes"] if r["path"] == "/request"))
    assert any(needle in p for p in route_table.problems(bad))
    monkeypatch.setattr(route_table, "load", lambda path=route_table.FILE: bad)
    with pytest.raises(ValueError, match=re.escape(needle)):
        create_app(broker, routes="brain")


def test_an_unlisted_send_route_in_code_stops_the_app(broker, spec):
    app = create_app(broker, routes="brain")

    @app.post("/api/connections/{cid}/call")
    def sneaked_in():                                  # pragma: no cover - never served
        return {}
    with pytest.raises(ValueError, match="served but not in broker-routes.v1.json"):
        route_table.check_app(app, route_table.served(spec, "brain"))


def test_a_head_only_route_is_seen_by_the_check(broker, spec):
    app = create_app(broker, routes="brain")

    @app.head("/api/connections/{cid}/call")
    def head_only():                                   # pragma: no cover - never served
        return {}
    with pytest.raises(ValueError, match="HEAD /api/connections/{cid}/call: served but not"):
        route_table.check_app(app, route_table.served(spec, "brain"))


def test_a_route_with_no_method_is_seen_by_the_check():
    class Mount:
        path = "/x"
    assert route_table._pairs(Mount()) == {("*", "/x", "Mount")}


def test_a_listed_route_nobody_serves_stops_the_app(spec):
    with pytest.raises(ValueError, match="listed but not served"):
        route_table.check_app(FastAPI(), spec)


def test_the_check_reads_the_file_the_image_ships(spec):
    assert json.loads((SRC / "broker-routes.v1.json").read_text()) == spec
    assert spec["deployments"] == ["brain", "bots", "own"]


# --- 3 ------------------------------------------------------------------------------------------
def _own(spec, method, path) -> bool:
    """A route only the deployment `own` has: its call is told the setting, before a key is looked at (own_caller/test_access.py)."""
    return route_table.own_elsewhere(spec, "brain")(method, path)


def _spellings(path):
    p = path.replace("{cid}", CID)
    return [p, p + "/"]


@pytest.mark.parametrize("method,path", DELETED, ids=lambda x: x if isinstance(x, str) else None)
def test_every_deleted_route_answers_404_to_every_role_it_still_holds(signed, spec, method, path):
    # an assertion signs GET and POST only (credential-broker.v1); any other method is refused
    # unsigned below, before routing
    for role in ("agent", "human", "sensors"):
        for p in _spellings(path):
            for m in ("GET", "POST"):
                r = signed(role, m, p, {} if m == "POST" else None)
                told = OWN_ROUTE if _own(spec, m, p) else {"detail": "Not Found"}
                assert r.status_code == 404 and r.json() == told, (role, m, p, r.status_code)


@pytest.mark.parametrize("method,path", DELETED, ids=lambda x: x if isinstance(x, str) else None)
def test_every_deleted_route_refuses_unsigned_and_dropped_roles(client, signed, spec, method, path):
    p = path.replace("{cid}", CID)
    for spelled in _spellings(path):
        for m in ("GET", "POST", "PUT", "OPTIONS", "HEAD", "DELETE", "PATCH"):
            assert client.request(m, spelled).status_code == (404 if _own(spec, m, spelled) else 401), (m, spelled)
    for role in ("git", "bots", "signals"):           # roles whose keys the broker no longer loads
        assert signed(role, method, p, {} if method == "POST" else None).status_code == (404 if _own(spec, method, p) else 401)


# --- 4 ------------------------------------------------------------------------------------------
#: "tools/call" is MCP's method name for a tool of the brain itself, not the deleted route /api/connections/{cid}/call.
SENDERS = re.compile(r"(?i)(smtplib|smtp[-_]credential|sendMessage|api\.telegram\.org|sendUpdates|"
                     r"custom[-_]secret\b|(?<!\btools)/call\b|git[-_]secret|model[-_]key|"
                     r"secret_service|service_oauth|mail_secret|signals_key|write_calendar_event|"
                     r"create_gmail_draft|read_account)")
#: Lines that keep reading data the deleted routes left behind (the sealed metadata schema, the
#: contract's provider names).
ALLOWED = {
    # the start-up probe every service shares: the name of the setting that holds a model's name, not a sender's key
    "config_preflight.py": {'key = spec.get("payload_model_key")',
                            "The audio asks for the model the consumer will ask for: ``payload_model_key``'s value when set,",
                            'model = (env.get(refresh["model_key"]) or "").strip() or http.get("payload_model") or "whisper-1"'},
    "metadata.py": {"(\"provider\", \"TEXT NOT NULL DEFAULT 'custom_secret'\"),"},
}


def test_no_source_names_a_deleted_sender():
    hits = []
    for path in sorted(SRC.rglob("*")):
        if path.is_file() and path.suffix in (".py", ".json", ".txt", ".toml") and path.parent.name != "own_caller":
            for line in path.read_text(errors="replace").splitlines():
                if path.name == "broker-routes.v1.json" and '"deployments": ["own"]' in line:
                    continue
                if SENDERS.search(line) and line.strip() not in ALLOWED.get(path.name, set()):
                    hits.append(f"{path.name}: {line.strip()[:120]}")
    assert hits == []


#: A word split in two would pass. What holds is `catalog.SENDS`, by which a Connection with such a path is refused; this is the tripwire.
GMAIL_SENDS = re.compile(r"(?i)(/messages/send|/drafts/send|upload/gmail|messages\.send|drafts\.send|"
                         r"gmail[^\n\"']{0,80}[/.:]send\b|\bsendAs\b|forwardingAddresses|/settings/)")


def test_no_source_names_an_address_by_which_gmail_sends():
    texts = [p for p in sorted(SRC.rglob("*")) if p.is_file() and p.suffix in (".py", ".json", ".txt", ".toml", ".yaml", ".yml", ".md")]
    assert [f"{p.name}: {m.group(0)}" for p in texts for m in GMAIL_SENDS.finditer(p.read_text(errors="replace"))] == []
    for bad in ("/gmail/v1/users/me/messages/send", "/upload/gmail/v1/users/me/messages", "client.drafts.send(", "gmail.users.messages.send"):
        assert GMAIL_SENDS.search(bad), bad


# --- 5 ------------------------------------------------------------------------------------------
BOTS_KEY = "VEXA_CONNECTIONS_BOTS_KEY_FILE"
EVERY_KEY = (BOTS_KEY, "VEXA_CONNECTIONS_GIT_KEY_FILE", "VEXA_CONNECTIONS_SENSORS_KEY_FILE")
PROBES = {("GET", "/health"), ("GET", "/ready")}
BOT_ACCOUNTS = {("POST", "/api/internal/bot-account"), ("POST", "/api/internal/default-credential"),
                ("POST", "/api/internal/livekit-server")}
BRAIN = {
    ("GET", "/health"),
    ("GET", "/ready"),
    ("GET", "/api/connections"),
    ("POST", "/api/setup"),
    ("POST", "/api/connections/{cid}/authorize"),
    ("GET", "/api/auth/callback"),
    ("POST", "/api/connections/{cid}/disconnect"),
    ("POST", "/api/connections/{cid}/delete"),
    ("POST", "/api/connections/erase"),
    ("GET", "/api/sensor-grants"),
    ("POST", "/api/sensor-grants"),
    ("POST", "/api/sensor-grants/{grant_id}/revoke"),
    ("POST", "/api/internal/sensor/calendar-changes"),
    ("POST", "/api/hooks"),
    ("POST", "/api/hooks/{hook_id}/revoke"),
    ("POST", "/hooks/{hook_id}"),
    ("POST", "/api/internal/sensor/hook-events"),
    ("POST", "/api/internal/sensor/hook-list"),
    ("POST", "/request"),
    ("POST", "/bytes"),
    ("POST", "/stream"),
    ("POST", "/held/list"),
    ("POST", "/held/secret"),
    ("POST", "/held/ticket"),
    ("POST", "/held/redeem"),
    ("POST", "/held/state"),
    ("POST", "/api/broker-grants/{gid}/authorize"),
    ("POST", "/api/broker-grants/{gid}/key"),
    ("POST", "/api/broker-grants/{gid}/e2e"),
    ("POST", "/api/connections/{account}/grant"),
    ("POST", "/api/own/{rid}/view"),
    ("POST", "/api/own/{rid}/connect"),
    ("POST", "/api/own/callback"),
    ("POST", "/api/own/{rid}/disconnect"),
    ("POST", "/own"),
}


def test_the_brain_serves_these_routes_and_no_other(broker, settings, store, keys, spec):
    assert route_table.pairs(route_table.served(spec, "brain")) == BRAIN
    assert route_table.pairs(route_table.served(spec, "brain", EVERY_KEY)) == BRAIN | BOT_ACCOUNTS
    assert route_table.table(create_app(broker, routes="brain")) == BRAIN
    full = Broker(replace(settings, bots_key_file=keys["bots"], git_key_file=keys["agent"]), store)
    assert route_table.table(create_app(full, routes="brain")) == BRAIN | BOT_ACCOUNTS


def test_a_broker_of_bot_accounts_serves_these_routes_and_no_other(settings, store, keys, spec):
    assert route_table.pairs(route_table.served(spec, "bots", EVERY_KEY)) == PROBES | BOT_ACCOUNTS
    full = Broker(replace(settings, bots_key_file=keys["bots"], git_key_file=keys["agent"]), store)
    assert route_table.table(create_app(full, routes="bots")) == PROBES | BOT_ACCOUNTS


def test_own_is_never_mounted_with_a_brain(broker, spec):
    """one name selects one route table: no value names two, and nothing only a brain calls is in `own`"""
    for both in ("brain,own", "own,brain", "brain own", "own+brain"):
        with pytest.raises(ValueError, match="must name a deployment"):
            create_app(broker, routes=both)
    own = route_table.pairs(route_table.served(spec, "own", EVERY_KEY))
    only_brain = {(r["method"], r["path"]) for r in spec["routes"] if "own" not in r.get("deployments", ("brain",))}
    assert not own & only_brain and only_brain == BRAIN - own
