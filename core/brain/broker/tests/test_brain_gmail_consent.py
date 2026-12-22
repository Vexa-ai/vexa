"""No reader can come out of a consent or a refresh holding gmail.compose."""
from __future__ import annotations

from urllib.parse import parse_qs

import httpx
import pytest

from conftest import ACME_OAUTH2
from credential_broker import brain_gmail as g, providers
from credential_broker.provider_base import DRAFT_SCOPE, READ_SCOPE

CLIENT = {"client_id": "fixture-client", "client_secret": "fixture-secret"}
BOX = g.Mailbox("gmail-info", "info@example.test", "support")
READS = ["gmail.history.list", "gmail.messages.get"]


class FakeGoogle:
    def __init__(self, scope=READ_SCOPE, account="info@example.test", refresh="fake-refresh", status=200):
        self.scope, self.account, self.refresh, self.status = scope, account, refresh, status
        self.log, self.revoked = [], []

    def token(self, request):
        self.log.append((request.method, request.url.host, request.url.path))
        form = parse_qs(request.content.decode())
        if request.url.path == "/revoke":
            self.revoked.append(form["token"][0])
            return httpx.Response(200)
        if self.status != 200:
            return httpx.Response(self.status, json={"error": "invalid_grant"})
        body = {"access_token": "fake-access", "token_type": "Bearer", "expires_in": 3600}
        if self.scope is not None:
            body["scope"] = self.scope
        if self.refresh and form["grant_type"][0] == "authorization_code":
            body["refresh_token"] = self.refresh
        return httpx.Response(200, json=body)

    def gmail(self, request):
        self.log.append((request.method, request.url.host, request.url.path))
        return httpx.Response(200, json={"emailAddress": self.account, "historyId": "1"})


def run(google, calls=READS):
    with g.token_client(httpx.MockTransport(google.token)) as t, g.gmail_client(httpx.MockTransport(google.gmail)) as m:
        return g.exchange_consent(code="c", verifier="v", redirect="https://r.example.test/cb", client=CLIENT,
                                  calls=calls, mailbox=BOX, token_http=t, gmail_http=m)


def test_exact_reader_consent_is_kept_with_the_grant_scope():
    google = FakeGoogle()
    value = run(google)
    assert value["scope"] == READ_SCOPE and value["refresh_token"] == "fake-refresh"
    assert google.revoked == []


@pytest.mark.parametrize("scope", [READ_SCOPE + " " + DRAFT_SCOPE, DRAFT_SCOPE, "", None,
                                   READ_SCOPE + " https://mail.google.com/"])
def test_a_reader_with_any_other_scope_is_revoked_and_refused(scope):
    google = FakeGoogle(scope=scope)
    with pytest.raises(g.Refused) as e:
        run(google)
    assert e.value.reason == "consent_scope_not_exact"
    assert set(google.revoked) == {"fake-refresh", "fake-access"}
    assert not any(h == "gmail.googleapis.com" for _, h, _ in google.log)   # token never used


def test_wrong_account_is_revoked_and_refused():
    google = FakeGoogle(account="someone@example.test")
    with pytest.raises(g.Refused) as e:
        run(google)
    assert e.value.reason == "account_mismatch" and google.revoked


def test_drafter_consent_needs_exactly_compose():
    assert run(FakeGoogle(scope=DRAFT_SCOPE), calls=["gmail.drafts.create"])["scope"] == DRAFT_SCOPE
    with pytest.raises(g.Refused):
        run(FakeGoogle(scope=DRAFT_SCOPE + " " + READ_SCOPE), calls=["gmail.drafts.create"])


def test_no_refresh_token_refused_and_revoked():
    google = FakeGoogle(refresh=None)
    with pytest.raises(g.Refused) as e:
        run(google)
    assert e.value.reason == "consent_no_refresh_token" and google.revoked == ["fake-access"]


def refresh(google, calls=READS):
    with g.token_client(httpx.MockTransport(google.token)) as t:
        return g.refresh_checked(value={"refresh_token": "fake-refresh", "scope": READ_SCOPE}, client=CLIENT,
                                 calls=calls, token_http=t)


def test_refresh_keeps_the_grant_scope_and_refuses_a_widened_token():
    assert refresh(FakeGoogle(scope=READ_SCOPE))["scope"] == READ_SCOPE
    google = FakeGoogle(scope=None)                     # fail closed on a missing scope
    with pytest.raises(g.Refused):
        refresh(google)
    assert google.revoked
    google = FakeGoogle(scope=READ_SCOPE + " " + DRAFT_SCOPE)
    with pytest.raises(g.Refused) as e:
        refresh(google)
    assert e.value.reason == "grant_expired" and set(google.revoked) == {"fake-access", "fake-refresh"}


def test_refresh_invalid_grant_ends_the_grant():
    with pytest.raises(g.Refused) as e:
        refresh(FakeGoogle(status=400))
    assert e.value.reason == "grant_expired"


@pytest.mark.parametrize("method,url", [
    ("GET", "https://oauth2.googleapis.com/token"),
    ("POST", "https://oauth2.googleapis.com/tokeninfo"),
    ("POST", "https://oauth2.googleapis.com/token?x=1"),
    ("POST", "https://evil.example/token"),
    ("POST", "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"),
])
def test_token_guard(method, url):
    seen = []
    with g.token_client(httpx.MockTransport(lambda r: seen.append(r) or httpx.Response(200))) as t:
        with pytest.raises(g.Refused):
            t.request(method, url)
    assert seen == []


def test_unguarded_clients_refused():
    with httpx.Client() as raw, g.gmail_client(httpx.MockTransport(lambda r: httpx.Response(200))) as m:
        with pytest.raises(g.Refused):
            g.exchange_consent(code="c", verifier="v", redirect="r", client=CLIENT, calls=READS, mailbox=BOX,
                               token_http=raw, gmail_http=m)


def test_the_engine_never_folds_grants_and_no_provider_catalog_is_left():
    # R21: the terminal's readonly+compose Gmail provider and its extra grants were deleted; the only
    # Gmail consent is a Grant's exact-scope one (exchange_consent above). R2: no catalog at all; a
    # Connection's `credential.oauth2` asks for exactly its scopes.
    assert not hasattr(providers, "CATALOG")
    url = providers.authorize(ACME_OAUTH2, {"client_id": "c"}, "https://r.example.test", "s", "x")
    assert "include_granted_scopes" not in url and "gmail" not in url


def test_widened_refresh_revokes_a_rotated_token_too():
    class Rotating(FakeGoogle):
        def token(self, request):
            r = super().token(request)
            if request.url.path == "/token":
                body = r.json()
                body["refresh_token"] = "fake-rotated"
                return httpx.Response(200, json=body)
            return r
    google = Rotating(scope=READ_SCOPE + " " + DRAFT_SCOPE)
    with pytest.raises(g.Refused):
        refresh(google)
    assert set(google.revoked) == {"fake-access", "fake-refresh", "fake-rotated"}


def test_list_body_and_profile_failure_are_refusals():
    with g.token_client(httpx.MockTransport(lambda r: httpx.Response(200, json=[1]))) as t, \
            g.gmail_client(httpx.MockTransport(lambda r: httpx.Response(200, json={}))) as m:
        with pytest.raises(g.Refused) as e:
            g.exchange_consent(code="c", verifier="v", redirect="r", client=CLIENT, calls=READS, mailbox=BOX,
                               token_http=t, gmail_http=m)
    assert e.value.reason == "consent_failed"
    google = FakeGoogle()
    with g.token_client(httpx.MockTransport(google.token)) as t, \
            g.gmail_client(httpx.MockTransport(lambda r: httpx.Response(503))) as m:
        with pytest.raises(g.Refused) as e:
            g.exchange_consent(code="c", verifier="v", redirect="r", client=CLIENT, calls=READS, mailbox=BOX,
                               token_http=t, gmail_http=m)
    assert e.value.reason == "consent_failed" and google.revoked


def test_bool_expiry_is_not_seconds():
    assert g._seconds(True) == 0 and g._seconds(3600) == 3600 and g._seconds("3600") == 0


def test_brain_gmail_never_uses_the_terminal_token_paths():
    """The brain's Gmail consent/refresh never go through
    providers.tokens (accepts a superset) or providers.refresh (keeps an unchecked scope). The
    wiring slice adds the door test; until then the brain profile offers no Gmail setup at all."""
    from pathlib import Path
    src = (Path(g.__file__)).read_text()
    assert "providers.tokens" not in src and "providers.refresh" not in src and "import tokens" not in src
