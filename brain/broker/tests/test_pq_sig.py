"""pq_sig.py: the ML-DSA-65 key loader and the Brain-Signature-PQ check, apart from any door (the doors' own wiring is tested with
the doors: test_brain_gmail_request.py, test_held.py, test_bytes.py, test_stream.py)."""
from __future__ import annotations

import pytest
from conftest import GATEWAY_KEY, PQ_KEY, PQ_OTHER, pq_header, pq_pem

from credential_broker import identity_token, pq_sig

BODY = b'{"sent_at":"x"}'


@pytest.mark.parametrize("bad", [
    "", "nonsense", "-----BEGIN PRIVATE KEY-----\nAA==\n-----END PRIVATE KEY-----\n",
    identity_token.public_key_pem(GATEWAY_KEY).decode(),            # an Ed25519 key is not an ML-DSA-65 key
    pq_pem(PQ_KEY) + "-----BEGIN PUBLIC KEY-----\nAAAA\n-----END PUBLIC KEY-----\n",
])
def test_the_loader_takes_ml_dsa_65_public_keys_only(bad):
    with pytest.raises(ValueError):
        pq_sig.load_keys(bad)


def test_the_loader_reads_one_or_more_keys_from_a_file(tmp_path):
    p = tmp_path / "k.pem"
    p.write_text(pq_pem(PQ_KEY, PQ_OTHER))
    assert len(pq_sig.read_keys(str(p))) == 2
    with pytest.raises(ValueError):
        pq_sig.read_keys(str(tmp_path / "missing.pem"))


@pytest.mark.parametrize("value,mode", [("", "off"), (None, "off"), (" accept ", "accept"), ("require\n", "require")])
def test_the_mode_defaults_to_off(value, mode):
    assert pq_sig.mode_of(value) == mode
    with pytest.raises(ValueError):
        pq_sig.mode_of("on")


def test_the_signature_is_over_the_exact_bytes_and_the_domain_tag():
    keys = [PQ_KEY.public_key()]
    pq_sig.check("require", BODY, pq_header(BODY), keys)
    for bad in (pq_header(BODY + b" "), pq_header(BODY, context=b"gateway-identity/v2"), pq_header(BODY, key=PQ_OTHER), ""):
        with pytest.raises(PermissionError):
            pq_sig.check("require", BODY, bad, keys)
    with pytest.raises(PermissionError):
        pq_sig.check("accept", BODY, pq_header(BODY), [])            # a header, and no key to check it with
    pq_sig.check("accept", BODY, "", [])                              # accept, no key listed: Ed25519 alone is fine
    with pytest.raises(PermissionError):
        pq_sig.check("accept", BODY, "", keys)                        # accept, a key listed: the header is required
    pq_sig.check("off", BODY, "", keys)                               # off: the header is ignored, key or not
