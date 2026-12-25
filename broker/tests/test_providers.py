"""The OAuth engine and the consent routes, from a Connection's `credential.oauth2` alone (a made-up service): PKCE, the
block's scopes and parameters, session-bound single-use state, and no credential in any response. Offline: every provider call
is a MockTransport or a patch."""
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import pytest

from vexa_broker.google import providers
from vexa_broker.outside.faults import UpstreamFault
from conftest import ACME_CLIENT, ACME_OAUTH2, ACME_PROVIDER, OWNER


def authorize(signed, cid, session="browser-session"):
    r = signed("human", "POST", f"/api/connections/{cid}/authorize", session=session)
    assert r.status_code == 200, r.text
    return parse_qs(urlsplit(r.json()["authorize_url"]).query)


def test_oauth_start_uses_pkce_the_blocks_scopes_and_no_secret(signed, connection, broker):
    cid = connection(ACME_PROVIDER)
    r = signed("human", "POST", f"/api/connections/{cid}/authorize")
    assert r.json()["authorize_url"].startswith(ACME_OAUTH2["authorize"] + "?")
    q = authorize(signed, cid)
    assert q["code_challenge_method"] == ["S256"] and q["response_type"] == ["code"]
    assert q["redirect_uri"] == ["https://app.example.test/api/auth/callback/google"]
    assert q["scope"] == [" ".join(ACME_OAUTH2["scopes"])]
    assert q["access_type"] == ["offline"] and q["prompt"] == ["consent"]          # the block's own parameters
    assert q["client_id"] == [ACME_CLIENT["client_id"]]
    assert "client_secret" not in q and "code_verifier" not in q
    assert q["code_challenge"] == [broker.pkce(q["state"][0])[1]]


def test_missing_application_refuses_to_start(signed, connection, broker):
    object.__setattr__(broker.settings, "oauth_clients", {})
    cid = connection(ACME_PROVIDER)
    r = signed("human", "POST", f"/api/connections/{cid}/authorize")
    assert r.status_code == 409 and "authorize_url" not in r.text
    assert r.json()["detail"] == "Provider application is not configured on this deployment"


def test_missing_redirect_is_a_typed_503(signed, connection, broker, capsys):
    object.__setattr__(broker.settings, "product_redirect", "")
    cid = connection(ACME_PROVIDER)
    assert signed("human", "POST", f"/api/connections/{cid}/authorize").status_code == 503
    assert '"kind":"oauth_redirect_unset"' in capsys.readouterr().out


def test_the_application_comes_from_configuration_only(signed, connection, broker, store):
    """VEXA_OAUTH_CLIENT_<NAME>_ID/_SECRET_FILE are the one declared source. A store record a
    development harness once wrote is not a second, undeclared one: it is never read, whether or
    not the deployment configured an application."""
    store.put("operator-acme", {"client_id": "harness-client", "client_secret": "harness-secret"})
    q = authorize(signed, connection(ACME_PROVIDER))
    assert q["client_id"] == [ACME_CLIENT["client_id"]]
    object.__setattr__(broker.settings, "oauth_clients", {})
    r = signed("human", "POST", f"/api/connections/{connection(ACME_PROVIDER)}/authorize")
    assert r.status_code == 409
    assert r.json()["detail"] == "Provider application is not configured on this deployment"
    assert not [c for c in store.calls if c[0] == "get" and c[1] == "operator-acme"]


def test_callback_stores_tokens_and_returns_status_only(signed, connection, store):
    cid = connection(ACME_PROVIDER)
    q = authorize(signed, cid)
    path = "/api/auth/callback/google?" + urlencode({"state": q["state"][0], "code": "fixture-code"})
    token = {"access_token": "fixture-user-secret", "refresh_token": "fixture-refresh-secret",
             "expires_at": 99999999999, "scope": " ".join(ACME_OAUTH2["scopes"])}
    with patch.object(providers, "tokens", return_value=token) as exchange:
        r = signed("human", "GET", path)
    assert r.json() == {"connection_id": cid, "status": "connected", "provider": ACME_PROVIDER}
    assert exchange.call_args.kwargs["redirect"] == "https://app.example.test/api/auth/callback/google"
    assert exchange.call_args.args == (ACME_OAUTH2, ACME_CLIENT)
    assert store.rows[cid][-1] == {"value": token, "owner": OWNER}
    listed = signed("human", "GET", "/api/connections").text
    assert "fixture-user-secret" not in listed and "fixture-refresh-secret" not in listed


def test_denied_consent_never_connects(signed, connection, store):
    cid = connection(ACME_PROVIDER)
    q = authorize(signed, cid)
    r = signed("human", "GET", "/api/auth/callback/google?" + urlencode({"state": q["state"][0], "error": "access_denied"}))
    assert r.json() == {"connection_id": cid, "status": "refused"}
    assert not store.puts(cid)
    assert signed("human", "GET", "/api/connections").json()["connections"][0]["status"] == "awaiting_user"


def test_failed_exchange_is_refused_not_raised(signed, connection, capsys):
    cid = connection(ACME_PROVIDER)
    q = authorize(signed, cid)
    with patch.object(providers, "tokens", side_effect=providers.ProviderError("Authorization failed; reconnect this account")):
        r = signed("human", "GET", "/api/auth/callback/google?" + urlencode({"state": q["state"][0], "code": "c"}))
    assert r.json()["status"] == "refused"
    assert '"kind":"exchange_refused"' in capsys.readouterr().out


def test_tokens_sanitized_and_scopes_checked():
    # A grant without the requested scopes is the person's to fix (a refusal); a 200 without a
    # usable token is the provider answering badly (a fault). Neither echoes the body.
    for data, raised in [({"access_token": "secret", "token_type": "Bearer", "scope": "wrong", "expires_in": 3600},
                          providers.ProviderError),
                         ({"error": "secret-echo"}, UpstreamFault)]:
        http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=data)))
        with pytest.raises(raised) as err:
            providers.tokens(ACME_OAUTH2, ACME_CLIENT, ceiling=ACME_OAUTH2["scopes"], code="fixture-code", http=http)
        assert "secret" not in str(err.value)


@pytest.mark.parametrize("refresh_token", [7, ["r"], {"r": 1}])
def test_a_refresh_token_that_is_not_text_is_an_unusable_answer(refresh_token):
    data = {"access_token": "a", "refresh_token": refresh_token, "token_type": "Bearer", "expires_in": 3600,
            "scope": " ".join(ACME_OAUTH2["scopes"])}
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=data)))
    with pytest.raises(UpstreamFault) as err:
        providers.tokens(ACME_OAUTH2, ACME_CLIENT, ceiling=ACME_OAUTH2["scopes"], code="fixture-code", http=http)
    assert err.value.kind == "bad_answer"


def test_refresh_rotation():
    seen = []

    def wire(r):
        seen.append(parse_qs(r.content.decode()))
        return httpx.Response(200, json={"access_token": "new-access", "refresh_token": "new-refresh",
                                         "token_type": "Bearer", "expires_in": 3600})
    value = providers.tokens(ACME_OAUTH2, ACME_CLIENT, ceiling=ACME_OAUTH2["scopes"], refresh="old-refresh",
                             http=httpx.Client(transport=httpx.MockTransport(wire)))
    assert value["refresh_token"] == "new-refresh"
    assert seen[0]["grant_type"] == ["refresh_token"] and seen[0]["refresh_token"] == ["old-refresh"]


def test_disconnect_blocks_use(signed, connection, ready):
    cid = connection(ACME_PROVIDER)
    ready(cid)
    assert signed("human", "POST", f"/api/connections/{cid}/disconnect").json()["status"] == "disconnected"
    # no use route remains for a disconnected connection but a new consent, which starts over
    assert signed("human", "GET", "/api/connections").json()["connections"][0]["status"] == "disconnected"


@pytest.mark.parametrize("provider", ["custom_secret", "google_email", "nobody_runs_this"])
def test_only_a_running_connections_store_name_can_be_set_up(signed, provider):
    """Custom services and the terminal's readonly+compose Gmail are deleted; the brain's Gmail
    is a Grant's own exact-scope consent (brain_gmail.py). A store name no running Connection carries
    is refused."""
    r = signed("human", "POST", "/api/setup", {"provider": provider, "label": "x"})
    assert r.status_code == 409


def test_no_extra_permission_can_be_asked(signed, connection):
    cid = connection(ACME_PROVIDER)
    r = signed("human", "POST", f"/api/connections/{cid}/authorize", {"grant": "calendar_write"})
    assert r.status_code == 409 and "authorize_url" not in r.text
