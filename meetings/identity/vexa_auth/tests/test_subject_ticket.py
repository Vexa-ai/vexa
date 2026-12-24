"""subject-ticket.v1 against the contract's own vectors, and what an issuer may not issue."""
import json
import pathlib

import pytest
from cryptography.exceptions import InvalidSignature

from rfc8032 import rfc8032_test1_signing_key
from vexa_auth import subject_ticket as st
from vexa_auth.subject_ticket import ticket

GOLDEN = pathlib.Path(__file__).resolve().parents[3] / "shared" / "contracts" / "subject-ticket.v1" / "golden"
KEY = rfc8032_test1_signing_key()


def _check(message: bytes, signature: bytes) -> bool:
    try:
        KEY.public_key().verify(signature, message)
        return True
    except InvalidSignature:
        return False


CHECKS = {issuer: _check for issuer in st.ISSUERS}


@pytest.mark.parametrize("path", sorted(GOLDEN.glob("vector-*.json")), ids=lambda p: p.stem)
def test_a_vector_reads_to_its_claims_and_is_minted_byte_for_byte(path, monkeypatch):
    v = json.loads(path.read_text())
    c = v["claims"]
    assert st.read(v["token"], CHECKS, now=v["now"]) == c
    monkeypatch.setattr(ticket.secrets, "token_hex", lambda n: c["jti"])
    assert st.mint(KEY.sign, iss=c["iss"], kind=c["kind"], sub=c["sub"], cls=c["cls"], evt=c["evt"],
                   ttl=v["ttl_sec"], now=v["now"], mid=c.get("mid"), native=c.get("native", ""),
                   addr=c.get("addr", ""), peers=c.get("peers"), once=c.get("once")) == v["token"]


@pytest.mark.parametrize("path", sorted(GOLDEN.glob("refused-*.json")), ids=lambda p: p.stem)
def test_a_refused_vector_is_refused_for_its_reason(path):
    v = json.loads(path.read_text())
    with pytest.raises(st.TicketError) as e:
        st.read(v["token"], CHECKS, now=v["now"])
    assert e.value.reason == v["reason"]


@pytest.mark.parametrize("change", [
    {"iss": "crm"}, {"cls": [st.TRANSCRIPT_READ]}, {"cls": []}, {"ttl": 86401}, {"ttl": 0}, {"sub": ""},
    {"kind": "other"}])
def test_a_ticket_its_issuer_may_not_issue_is_not_minted(change):
    good = dict(iss=st.AGENT, sub="42", cls=[st.ROUTINE_TURN], evt="e", ttl=60)
    assert st.mint(KEY.sign, **good)
    with pytest.raises(ValueError):
        st.mint(KEY.sign, **{**good, **change})


def test_tickets_travel_in_one_header_and_in_refs():
    assert st.join(["a", "", "b", "a", "c,d"]) == "a,b"
    assert st.split(" a, b,,") == ["a", "b"]
    assert st.tickets_of({st.REFS_KEY: ["a", " b ", 3, ""]}) == ["a", "b"]
    assert st.merged(["a", "b"], ["b", "c"]) == ["a", "b", "c"]
    assert st.native_of("zoom", "123") == "zoom/123" and st.native_of("zoom", None) == ""
