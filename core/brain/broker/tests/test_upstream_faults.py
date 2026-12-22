"""An upstream that is down is not a refusal the person can act on.

A provider (Google) that cannot be reached, or that answers with something
unusable, is an `UpstreamFault` with a `kind`: `unreachable` and `rate_limited` answer 503,
`bad_answer` answers 502, and each is logged as a `broker_fault` line naming its source and kind.
A true refusal — authorization rejected, a permission not granted, bad arguments — stays a 409 and
is logged as a refusal, never as a fault. No response body, token or secret reaches either line.

The account-read, draft and custom-service fault tests went with those routes (deleted on R21); the
calendar sensor's faults are tests/test_sensor_calendar.py.
"""
import json
from unittest.mock import patch
from urllib.parse import urlencode

import httpx
import pytest

from conftest import ACME_OAUTH2
from credential_broker import providers
from credential_broker.faults import UpstreamFault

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
    assert r.json() == {"connection_id": cid, "status": "refused"}
    out = capsys.readouterr().out
    assert '"source":"provider","kind":"unreachable"' in out
