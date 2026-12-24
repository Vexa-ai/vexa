"""The state of release 0.15.0 opens as it is, and what is written here has the form that release reads.

`fixtures/state-0.15.0.json` holds the two databases that release's broker wrote (invented accounts and values) and its own
answers from them. The deployment `own` gives the same answers from the same state, and leaves records of the same paths, the same
fields and the same tables, so a volume can go to the other release and back.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import sqlite3
import time
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from vexa_broker import main
from vexa_broker.door import assertion, identity_token
from vexa_broker.own_caller import mail_secret, providers, secret_service, service_oauth
from vexa_broker.settings import load

from .conftest import GATEWAY_KEY, GOOGLE, REDIRECT

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "state-0.15.0.json").read_text())
SEEN = FIXTURE["seen"]
OWNER = "user-a"
ROLES = ("agent", "human", "git", "bots", "sensors")


class Deployment:
    """One broker of the deployment `own` over a state directory, called as its own service calls it."""

    def __init__(self, root: Path) -> None:
        self.keys = {name: hashlib.sha256(f"invented {name}".encode()).hexdigest() for name in (*ROLES, "store")}
        env = {"VEXA_CONNECTIONS_ROUTES": "own", "VEXA_CONNECTIONS_STATE_DIR": str(root / "state"),
               "VEXA_CONNECTIONS_GOOGLE_CLIENT_ID": GOOGLE["client_id"], "VEXA_CONNECTIONS_GOOGLE_CLIENT_SECRET": GOOGLE["client_secret"],
               "VEXA_CONNECTIONS_PRODUCT_REDIRECT": REDIRECT, "VEXA_GATEWAY_IDENTITY_PUBLIC_KEY_FILE": str(root / "identity.pem")}
        (root / "identity.pem").write_bytes(identity_token.public_key_pem(GATEWAY_KEY))
        for name, value in self.keys.items():
            (root / f"{name}.key").write_text(value)
            env[f"VEXA_CONNECTIONS_{name.upper()}_KEY_FILE"] = str(root / f"{name}.key")
        self.state = root / "state"
        self.client = TestClient(main.build_app(env))
        self.store = main.build_store(load(env))

    def call(self, role, method, path, body=None, actor=OWNER):
        raw = json.dumps(body).encode() if body is not None else b""
        headers = {"Content-Type": "application/json",
                   assertion.HEADER: assertion.sign(self.keys[role].encode(), role=role, actor=actor, session="s", method=method,
                                                    path=path, body=raw)}
        if role in ("agent", "git"):
            headers[identity_token.HEADER] = identity_token.sign(GATEWAY_KEY, {"sub": actor, "scopes": ["bot"]})
        response = self.client.request(method, path, content=raw, headers=headers)
        return [response.status_code, response.json()]

    def ok(self, *args, **kw):
        status, body = self.call(*args, **kw)
        assert status == 200, (args, body)
        return body

    def forms(self) -> set:
        """The fields of every record kept, by the shape of its path."""
        c = sqlite3.connect(self.state / "secrets.sqlite")
        paths = [r[0] for r in c.execute("SELECT DISTINCT path FROM secret_versions")]
        c.close()
        return {(re.sub(r"[0-9a-f]{32}", "ID", p).replace("smtp-two", "smtp-one"), json.dumps(_fields(self.store.get(p).data), sort_keys=True))
                for p in paths}

    def tables(self) -> set:
        c = sqlite3.connect(self.state / "metadata.sqlite")
        out = _tables(c)
        c.close()
        return out


_SEQUENCE = {("sqlite_sequence", (("name", "", 0), ("seq", "", 0)))}


def _tables(c) -> set:
    names = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    return {(n, tuple(r[1:4] for r in c.execute(f"PRAGMA table_info({n})"))) for n in names}


def _fields(value):
    if isinstance(value, dict):
        return {re.sub(r"[0-9a-f]{32}", "ID", k): _fields(v) for k, v in value.items()}
    return [_fields(v) for v in value] if isinstance(value, list) else type(value).__name__


def _resolves(host, port, *a, **k):
    return [(2, 1, 6, "", ("93.184.216.34", port or 443))]


@pytest.fixture
def then(monkeypatch):
    """The hour the state was written: grants and retention are judged as that release judged them."""
    monkeypatch.setattr(time, "time", lambda: float(FIXTURE["at"]))
    monkeypatch.setattr("socket.getaddrinfo", _resolves)


@pytest.fixture
def kept(tmp_path, then) -> Deployment:
    (tmp_path / "state").mkdir()
    for name in ("metadata", "secrets"):
        c = sqlite3.connect(tmp_path / "state" / f"{name}.sqlite")
        c.executescript("\n".join(FIXTURE[name]))
        c.close()
    (tmp_path / "state" / "state-hmac.key").write_bytes(bytes.fromhex(FIXTURE["state_key"]))
    return Deployment(tmp_path)


def test_the_same_answers_from_the_same_state(kept):
    seen = SEEN[OWNER]
    assert kept.ok("human", "GET", "/api/connections")["connections"] == seen["connections"]
    assert kept.call("git", "POST", "/api/internal/git-secret", {"name": "pat/user-a", "action": "get"}) == seen["git"]
    assert kept.call("git", "POST", "/api/internal/default-credential", {"action": "read", "owner": OWNER}) == seen["default"]
    assert kept.call("human", "GET", "/api/sensor-grants") == seen["grants"]
    assert kept.call("human", "GET", "/api/preferences") == seen["prefs"]
    assert kept.call("sensors", "POST", "/api/internal/mail/smtp-credential", {"name": "smtp-one"}, "mailer") == SEEN["mail-one"]
    assert kept.call("bots", "POST", "/api/internal/bot-account", {"action": "get", "id": "a" * 32}, "meetings") == SEEN["bots"][0]
    assert kept.client.get("/ready").json() == SEEN["ready"]


def test_every_kept_grant_and_secret_is_used_as_it_was(kept):
    used: list = []
    for row in SEEN[OWNER]["connections"]:
        cid, was = row["id"], SEEN[OWNER][row["id"]][1]
        if row["provider"] == "custom_secret":
            with patch.object(secret_service, "execute", side_effect=lambda config, *a: used.append(config) or {
                    "http_status": 200, "content": {}, "untrusted_content": True}):
                kept.ok("human", "POST", f"/api/connections/{cid}/call", {})
        else:
            body = {"action": "gmail.search"} if row["provider"] == "google_email" else {
                "action": "calendar.events", "time_min": "2026-01-01T00:00:00Z", "time_max": "2026-01-02T00:00:00Z"}
            with patch.object(providers, "read_account", side_effect=lambda p, value, **kw: used.append(value) or {"messages": []}):
                kept.ok("human", "POST", f"/api/connections/{cid}/read", body)
        assert used.pop() == was["used"]
        if "sensor" in was:
            with patch.object(providers, "calendar_changes", side_effect=lambda value, cursor: used.append(value) or {
                    "items": [], "cursor": None, "resync_required": False}):
                kept.ok("sensors", "POST", "/api/internal/sensor/calendar-changes", {"owner": OWNER, "connection_id": cid})
            assert used.pop() == was["sensor"]
        if "draft" in was:                      # the retry of a draft already made is answered from its row
            with patch.object(providers, "create_gmail_draft", side_effect=AssertionError("a second draft")):
                assert kept.call("agent", "POST", f"/api/connections/{cid}/draft", {
                    "request_id": "request-one-00000000", "recipient": "to@example.test", "subject": "s", "body": "b"}) == was["draft"]


def _write_all(d: Deployment) -> None:
    def new(provider, label):
        return d.ok("agent", "POST", "/api/setup", {"provider": provider, "label": label})["connection_id"]

    def consent(cid, scope):
        url = d.ok("human", "POST", f"/api/connections/{cid}/authorize")["authorize_url"]
        state = parse_qs(urlsplit(url).query)["state"][0]
        grant = {"access_token": "invented", "refresh_token": "invented", "expires_at": 4102444800, "scope": scope}
        with patch.object(providers, "tokens", return_value=grant), patch.object(service_oauth, "exchange", return_value=grant), \
                patch.object(providers, "account_email", return_value="two@example.test"):
            d.ok("human", "GET", f"/api/auth/callback/google?state={state}&code=c")

    consent(new("google_email", "Mail two"), " ".join(providers.CATALOG["google_email"]["scopes"]))
    calendar = new("google_calendar", "Calendar two")
    consent(calendar, providers.CATALOG["google_calendar"]["scopes"][0])
    d.ok("human", "POST", "/api/sensor-grants", {"connection_id": calendar, "days": 90})
    d.ok("human", "POST", f"/api/connections/{new('custom_secret', 'Service two')}/custom-secret",
         {"value": "invented", "endpoint": "https://api.example.test/two"})
    service = new("custom_secret", "OAuth two")
    d.ok("agent", "POST", f"/api/connections/{service}/prepare", {"setup": {"endpoint": "https://api.two.example.test/v1", "oauth": {
        "authorization_url": "https://login.example.test/a", "token_url": "https://login.example.test/t", "scopes": ["read"]}}})
    row = next(r for r in d.ok("human", "GET", "/api/connections")["connections"] if r["id"] == service)
    d.ok("human", "POST", f"/api/connections/{service}/oauth-application",
         {"client_id": "invented", "client_secret": "invented", "setup_request": row["setup_request"],
          "confirmed_hosts": ["login.example.test", "api.two.example.test"]})
    consent(service, "read")
    d.ok("human", "POST", "/api/preferences", {"connection_actions": ["gmail.search"]})
    d.ok("git", "POST", "/api/internal/git-secret", {"name": "pat/user-a", "action": "put", "value": "invented"})
    d.ok("git", "POST", "/api/internal/default-credential", {"action": "set", "owner": OWNER, "provider": "github", "id": "pat-two"})
    d.ok("bots", "POST", "/api/internal/bot-account", {
        "action": "put", "id": "b" * 32, "files": [{"path": "Local State", "data": "e30="}],
        "account": {"owner": "user:1", "platform": "google", "display_name": "Bot two", "created_by": "user:1"}}, "meetings")
    assert mail_secret.main(["put", "smtp-two"], stdin=io.StringIO("invented"), store=d.store) == 0


def test_what_is_written_here_has_the_paths_fields_and_tables_of_that_release(kept, tmp_path):
    (tmp_path / "fresh" / "state").mkdir(parents=True)
    fresh = Deployment(tmp_path / "fresh")
    _write_all(fresh)
    assert fresh.forms() == kept.forms()
    raw = sqlite3.connect(":memory:")
    raw.executescript("\n".join(FIXTURE["metadata"]))
    theirs = _tables(raw)
    # tables of its own are added beside them, which that release does not read
    assert theirs <= kept.tables() and theirs - _SEQUENCE <= fresh.tables()
