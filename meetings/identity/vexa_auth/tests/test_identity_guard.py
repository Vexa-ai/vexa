"""IdentityGuard: which `x-user-*` headers reach a route behind it."""
import asyncio

import pytest

from vexa_auth import gateway_identity as gi

KEY = gi.generate_signing_key()
INTERNAL = "test-internal-secret"


def _through(headers: dict, *, kind: str = "http", secret: str = INTERNAL):
    """What the guard sends back, and the headers the route saw (None when it was not reached)."""
    seen, sent = [], []

    async def route(scope, receive, send):
        seen.append({k.decode(): v.decode() for k, v in scope.get("headers") or []})

    async def receive():
        return {"type": "websocket.connect"}

    async def send(message):
        sent.append(message)

    guard = gi.IdentityGuard(route, verify_key=KEY.public_key(), internal_secret=secret, service="test")
    scope = {"type": kind, "method": "GET", "path": "/x",
             "headers": [(k.encode(), v.encode()) for k, v in headers.items()]}
    asyncio.run(guard(scope, receive, send))
    return sent, (seen[0] if seen else None)


def test_signed_claims_replace_every_plain_header_the_caller_sent():
    token = gi.sign(KEY, {"sub": "7", "limits": 1})
    sent, seen = _through({"x-vexa-identity": token, "x-user-id": "8", "X-User-Limits": "999",
                           "x-user-webhook-url": "https://attacker.example"})
    assert not sent
    assert seen["x-user-id"] == "7" and seen["x-user-limits"] == "1"
    assert "x-user-webhook-url" not in seen and "X-User-Limits" not in seen
    assert seen["x-vexa-identity"] == token


@pytest.mark.parametrize("headers", [
    {"x-user-id": "7"},
    {"x-user-limits": "999"},
    {"x-user-id": "7", "x-internal-secret": "wrong"},
])
def test_an_unsigned_identity_is_refused(headers):
    sent, seen = _through(headers)
    assert seen is None and sent[0]["status"] == 401
    assert sent[1]["body"] == b'{"detail": "identity refused: unsigned_identity"}'


def test_no_configured_internal_secret_admits_nobody():
    sent, seen = _through({"x-user-id": "7", "x-internal-secret": ""}, secret="")
    assert seen is None and sent[0]["status"] == 401


def test_a_forged_token_is_refused_even_with_the_internal_secret():
    forged = gi.sign(gi.generate_signing_key(), {"sub": "7"})
    sent, seen = _through({"x-vexa-identity": forged, "x-internal-secret": INTERNAL})
    assert seen is None and sent[0]["status"] == 401
    assert b"invalid_identity:bad_signature" in sent[1]["body"]


def test_the_internal_secret_may_name_a_person_and_nobody_at_all_passes():
    assert _through({"x-user-id": "7", "x-internal-secret": INTERNAL})[1]["x-user-id"] == "7"
    assert _through({"accept": "*/*"})[1] == {"accept": "*/*"}


def test_a_refused_socket_is_closed():
    sent, seen = _through({"x-user-id": "7"}, kind="websocket")
    assert seen is None and sent == [{"type": "websocket.close", "code": 4401}]
