"""An upstream that is down is not a refusal the person can act on.

A provider (Google) that cannot be reached, or that answers with something
unusable, is an `UpstreamFault` with a `kind`: `unreachable` and `rate_limited` answer 503,
`bad_answer` answers 502, and each is logged as a `broker_fault` line naming its source and kind.
A true refusal — authorization rejected, a permission not granted, bad arguments — stays a 409 and
is logged as a refusal, never as a fault. No response body, token or secret reaches either line.

The account-read, draft and custom-service fault tests went with those routes (deleted); the
calendar sensor's faults are tests/test_sensor_calendar.py.
"""
import json
from unittest.mock import patch
from urllib.parse import urlencode

import httpx
import pytest

from conftest import ACME_OAUTH2
from vexa_broker.google import providers
from vexa_broker.outside.faults import UpstreamFault

def lines(capsys, event):
    return [json.loads(line) for line in capsys.readouterr().out.splitlines() if f'"event":"{event}"' in line]


def raising(exc):
    def handler(req):
        raise exc
    return handler


# ── the adapters classify ─────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("handler,kind", [
    (raising(httpx.ConnectError("down")), "unreachable"),
    (lambda req: httpx.Response(500, text="PRIVATE"), "bad_answer"),
    (lambda req: httpx.Response(429, text="PRIVATE"), "rate_limited"),
    (lambda req: httpx.Response(200, json={"token_type": "bearer"}), "bad_answer"),
])
def test_token_exchange_faults_are_typed(handler, kind):
    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        with pytest.raises(UpstreamFault) as e:
            providers.tokens(ACME_OAUTH2, {"client_id": "i", "client_secret": "s"}, ceiling=ACME_OAUTH2["scopes"], refresh="r", http=c)
    assert (e.value.source, e.value.kind) == ("provider", kind)


def test_a_rejected_grant_is_still_a_reconnect():
    with httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(400, json={"error": "invalid_grant"}))) as c:
        with pytest.raises(providers.ProviderError) as e:
            providers.tokens(ACME_OAUTH2, {"client_id": "i", "client_secret": "s"}, ceiling=ACME_OAUTH2["scopes"], refresh="r", http=c)
    assert "reconnect" in str(e.value)


# ── the routes answer and log them distinctly ─────────────────────────────────────────────────
def test_a_consent_exchange_fault_is_logged_by_kind(signed, connection, capsys):
    from urllib.parse import parse_qs, urlsplit
    cid = connection("acme_cal")
    q = parse_qs(urlsplit(signed("human", "POST", f"/api/connections/{cid}/authorize").json()["authorize_url"]).query)
    capsys.readouterr()
    with patch.object(providers, "tokens", side_effect=UpstreamFault("provider", "unreachable", "Provider authorization is unavailable; try again later")):
        r = signed("human", "GET", "/api/auth/callback/google?" + urlencode({"state": q["state"][0], "code": "c"}))
    assert r.status_code == 503 and r.json()["reason"] == "provider_error"
    out = capsys.readouterr().out
    assert '"source":"provider","kind":"unreachable"' in out
    assert '"outcome":"failed"' in out and '"outcome":"refused"' not in out


def test_a_consent_whose_store_is_down_is_503_not_refused(signed, connection, store, capsys):
    from urllib.parse import parse_qs, urlsplit
    cid = connection("acme_cal")
    q = parse_qs(urlsplit(signed("human", "POST", f"/api/connections/{cid}/authorize").json()["authorize_url"]).query)
    token = {"access_token": "fixture-user-secret", "expires_at": 99999999999, "scope": ""}
    capsys.readouterr()
    with patch.object(providers, "tokens", return_value=token):
        store.fail = "unreachable"
        r = signed("human", "GET", "/api/auth/callback/google?" + urlencode({"state": q["state"][0], "code": "c"}))
        store.fail = None
    assert r.status_code == 503 and r.json()["reason"] == "store_unavailable"
    out = capsys.readouterr().out
    assert '"outcome":"failed"' in out and '"outcome":"refused"' not in out
    assert signed("human", "GET", "/api/connections").json()["connections"][0]["status"] == "awaiting_user"
