"""The Runtime's event signature: the vector every earlier release signed and checked, unchanged."""
from vexa_auth import runtime_signature as rs

SECRET = "runtime-caller-token-for-tests-0123456789abcdef"
EVENT = {"workloadId": "mtg-1-abcdef12", "state": "stopped", "at": "2026-10-09T00:00:00+00:00",
         "exitCode": 0, "stopReason": "completed"}
URL = "http://meeting-api:8080/runtime/callback"
AT = 1791504000
SIGNATURE = "t=1791504000,v2=f1ed1283cda387b2dbe249719eb9546925955eba96f7829baee866ab264c41c0"


def test_the_secret_of_an_earlier_release_gives_the_same_signature():
    assert rs.sign(SECRET, EVENT, URL, AT) == SIGNATURE
    assert rs.verify(SECRET, EVENT, SIGNATURE, URL, now=AT)
    assert rs.verify(SECRET, EVENT, f" {SIGNATURE} ", URL, now=AT)


def test_another_event_address_or_secret_is_unsigned():
    for secret, event, signature, url in (
            (SECRET, {**EVENT, "workloadId": "mtg-2-abcdef12"}, SIGNATURE, URL),
            (SECRET, EVENT, SIGNATURE, "http://elsewhere/runtime/callback"),
            ("another-secret-of-similar-length-0123456789ab", EVENT, SIGNATURE, URL),
            ("", EVENT, SIGNATURE, URL), (SECRET, EVENT, "", URL), (SECRET, None, SIGNATURE, URL),
            (SECRET, EVENT, "v1=" + "0" * 64, URL)):
        assert rs.check(secret, event, signature, url, now=AT) == rs.UNSIGNED


def test_a_signature_outside_the_window_is_stale():
    for off in (rs.SKEW_SEC, -rs.SKEW_SEC):
        assert rs.check(SECRET, EVENT, SIGNATURE, URL, now=AT + off) is None
    for off in (rs.SKEW_SEC + 1, -rs.SKEW_SEC - 1):
        assert rs.check(SECRET, EVENT, SIGNATURE, URL, now=AT + off) == rs.STALE
