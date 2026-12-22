"""The agent role acts only for a person the gateway signed for (gateway-identity.v1).

agent-api holds the agent key, so the assertion alone would let agent-api — or anything that took its
key — name any actor it liked. Every agent-role call must therefore also carry the gateway's
X-Vexa-Identity, forwarded unchanged: the broker verifies it with the gateway's PUBLIC key and
requires its subject to be the assertion's actor. The git role, which agent-api also holds, is bound
the same way; the human role (the terminal, which resolves the person from the sign-in cookie
against identity) carries none.
"""
import json
import time

import pytest

from conftest import GATEWAY_KEY, PQ_KEY, PQ_NEXT, PQ_OTHER, VEXA, gateway_identity, gateway_identity_v2, pq_pem
from credential_broker import identity_token


def _events(capsys):
    return [json.loads(line) for line in capsys.readouterr().out.splitlines()
            if '"assertion_refused"' in line]


def test_the_valid_path_is_served(signed, connection):
    cid = connection(actor="u1")
    r = signed("agent", "GET", "/api/connections", actor="u1")
    assert r.status_code == 200
    assert [c["id"] for c in r.json()["connections"]] == [cid]


@pytest.mark.parametrize("identity,kind", [
    (None, "identity_missing"),
    ("", "identity_missing"),
    ("v1.not.a-token", "identity_invalid"),
])
def test_an_agent_call_without_a_valid_gateway_signature_is_refused(signed, capsys, identity, kind):
    capsys.readouterr()
    r = signed("agent", "GET", "/api/connections", actor="u1", identity=identity)
    assert r.status_code == 401
    assert r.json() == {"detail": "Product identity refused"}
    assert _events(capsys)[-1]["fields"]["kind"] == kind


def test_a_signature_by_any_key_but_the_gateways_is_refused(signed, capsys):
    capsys.readouterr()
    forged = gateway_identity("u1", key=identity_token.generate_signing_key())
    assert signed("agent", "GET", "/api/connections", actor="u1", identity=forged).status_code == 401
    assert _events(capsys)[-1]["fields"]["kind"] == "identity_invalid"


def test_an_expired_signature_is_refused(signed):
    stale = gateway_identity("u1", now=int(time.time()) - 600, ttl_sec=60)
    assert signed("agent", "GET", "/api/connections", actor="u1", identity=stale).status_code == 401


def test_a_signature_for_another_person_is_refused(signed, connection, capsys):
    """agent-api holding a real signature for u2 cannot use it to read u1's connections: the signed
    subject must be the assertion's actor."""
    connection(actor="u1")
    capsys.readouterr()
    r = signed("agent", "GET", "/api/connections", actor="u1", identity=gateway_identity("u2"))
    assert r.status_code == 401
    assert _events(capsys)[-1]["fields"]["kind"] == "identity_mismatch"


@pytest.mark.parametrize("method,path,body", [
    ("POST", "/api/setup", {"provider": "acme_cal", "label": "X"}),
    ("GET", "/api/connections", None),
    ("GET", "/api/sensor-grants", None),
    ("POST", "/api/hooks", {"label": "X", **VEXA}),
])
def test_every_agent_route_needs_the_signature(signed, method, path, body):
    assert signed("agent", method, path, body, actor="u1", identity=None).status_code == 401


def test_the_human_role_does_not_carry_a_gateway_signature(signed):
    """The terminal resolves the human role's person from the sign-in cookie. (The git role, also
    bound to the gateway's signature, was deleted with its route on R21.)"""
    assert signed("human", "GET", "/api/connections", actor="u1").status_code == 200


def test_an_unusable_identity_key_refuses_agent_calls(signed, broker, tmp_path):
    """A deployment whose key file was replaced by the private key (or anything else) refuses the
    agent role rather than trusting it; read per use, so this takes effect without a restart."""
    bad = tmp_path / "now-a-private-key.pem"
    bad.write_bytes(identity_token.private_key_pem(identity_token.generate_signing_key()))
    object.__setattr__(broker.settings, "identity_public_key_file", str(bad))
    assert signed("agent", "GET", "/api/connections", actor="u1").status_code == 401


def test_a_published_identity_key_refuses_agent_calls(signed, broker, capsys, tmp_path):
    """RFC 8032 TEST 1 (the gateway-identity.v1 goldens' key) swapped in after boot is refused per
    use as an unusable key, before any signature is checked against it."""
    published = tmp_path / "rfc8032-test1.pem"
    published.write_text(identity_token.PUBLISHED_TEST_KEYS["RFC 8032 section 7.1 TEST 1"])
    object.__setattr__(broker.settings, "identity_public_key_file", str(published))
    capsys.readouterr()
    assert signed("agent", "GET", "/api/connections", actor="u1").status_code == 401
    assert _events(capsys)[-1]["fields"]["kind"] == "identity_key"


def test_the_broker_holds_a_key_that_cannot_sign(keys):
    key = identity_token.read_verify_key(keys["identity"])
    with pytest.raises(TypeError):
        identity_token.sign(key, {"sub": "u1"})


# gateway-identity v2: Ed25519 and ML-DSA-65 over the same prefix, read only when VEXA_PQ_MODE is not `off`
OTHER_ED = identity_token.generate_signing_key()
V2 = {
    "v1": lambda: gateway_identity("u1"),
    "good": lambda: gateway_identity_v2("u1"),
    "ed_half_forged": lambda: gateway_identity_v2("u1", ed=OTHER_ED),
    "pq_half_forged": lambda: gateway_identity_v2("u1", pq=PQ_OTHER, kid=identity_token.pq_kid(PQ_KEY.public_key())),
    "pq_wrong_context": lambda: gateway_identity_v2("u1", context=b"brain/request/v2"),
    "unknown_kid": lambda: gateway_identity_v2("u1", kid="0" * 16),
    "unlisted_pq_key": lambda: gateway_identity_v2("u1", pq=PQ_OTHER),
    "pq_half_of_another_token": lambda: gateway_identity_v2("u1", swap=gateway_identity_v2("u2")),
    "expired": lambda: gateway_identity_v2("u1", now=int(time.time()) - 600),
}
V2_OK = {"off": {"v1"}, "accept": {"v1", "good"}, "require": {"good"}}


@pytest.mark.parametrize("mode", ["off", "accept", "require"])
@pytest.mark.parametrize("case", list(V2))
def test_the_hybrid_identity_by_mode(signed, broker, keys, mode, case):
    object.__setattr__(broker.settings, "pq_mode", mode)
    object.__setattr__(broker.settings, "identity_pq_public_key_file", keys["identity_pq"])
    r = signed("agent", "GET", "/api/connections", actor="u1", identity=V2[case]())
    assert (r.status_code == 200) == (case in V2_OK[mode])


def test_a_listed_next_key_and_a_pq_key_file_fault(signed, broker, keys, tmp_path):
    pem = tmp_path / "pq.pem"
    pem.write_text(pq_pem(PQ_OTHER, PQ_NEXT))
    object.__setattr__(broker.settings, "pq_mode", "accept")
    object.__setattr__(broker.settings, "identity_pq_public_key_file", str(pem))
    assert signed("agent", "GET", "/api/connections", actor="u1", identity=gateway_identity_v2("u1", pq=PQ_NEXT)).status_code == 200
    assert signed("agent", "GET", "/api/connections", actor="u1", identity=gateway_identity_v2("u1")).status_code == 401
    pem.write_text("not a key")                       # a fault in the PQ key file is refused like one in the Ed25519 file
    assert signed("agent", "GET", "/api/connections", actor="u1", identity=gateway_identity("u1")).status_code == 401


def _parts(token):
    return token.split(".")


def _b64u(raw):
    return identity_token._b64u(raw)


@pytest.mark.parametrize("edit,reason", [
    (lambda p: [p[0], p[1], _b64u(b"x" * 63), p[3]], "bad_signature"),
    (lambda p: [p[0], p[1], _b64u(b"x" * 65), p[3]], "bad_signature"),
    (lambda p: [p[0], p[1], _b64u(b"x" * 3309), p[3]], "bad_signature"),          # the ML-DSA length in the Ed25519 slot
    (lambda p: [p[0], p[1], p[2], _b64u(b"x" * 64)], "bad_signature"),            # the Ed25519 length in the ML-DSA slot
    (lambda p: [p[0], p[1], p[2], _b64u(b"x" * 3308)], "bad_signature"),
    (lambda p: p[:3], "malformed"),                                                # v2 with one signature
    (lambda p: ["v1"] + p[1:], "malformed"),                                       # v1 with two
    (lambda p: p + ["AAAA"], "malformed"),
])
def test_each_signature_has_its_own_length(edit, reason):
    good = gateway_identity_v2("u1")
    kw = {"pq_keys": [PQ_KEY.public_key()], "pq_mode": "accept"}
    assert identity_token.verify(GATEWAY_KEY.public_key(), good, **kw)["kid"] == identity_token.pq_kid(PQ_KEY.public_key())
    with pytest.raises(identity_token.IdentityError) as e:
        identity_token.verify(GATEWAY_KEY.public_key(), ".".join(edit(_parts(good))), **kw)
    assert e.value.reason == reason


def test_an_unknown_pq_mode_is_a_programming_error():
    with pytest.raises(TypeError):
        identity_token.verify(GATEWAY_KEY.public_key(), "v1.a.b", pq_mode="maybe")
