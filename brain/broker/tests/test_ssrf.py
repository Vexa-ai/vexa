"""ssrf.py: the outbound address check declared_call.py and feed.py use.

A host taken from a Connection node never reaches this deployment's own network, and the socket is dialled at the
address that was checked."""
import httpx
import pytest

from credential_broker import declared_call, feed, ssrf

PUBLIC = "93.184.216.34"


@pytest.mark.parametrize("addr", [
    "127.0.0.1", "10.1.2.3", "172.16.0.1", "192.168.1.1", "100.64.0.1", "169.254.169.254", "0.0.0.0",
    "224.0.0.1", "255.255.255.255", "::1", "::", "fe80::1", "fd00:ec2::254", "fc00::1",
    "::ffff:127.0.0.1", "::ffff:169.254.169.254", "64:ff9b::a9fe:a9fe", "2002:7f00:1::",
])
def test_an_inside_address_is_refused(addr):
    with pytest.raises(ssrf.SSRFError):
        ssrf.revalidate_at_connect(addr, lambda h: [PUBLIC])


@pytest.mark.parametrize("host", ["2130706433", "0x7f.1", "0177.0.0.1"])
def test_a_numeric_host_a_resolver_reads_as_loopback_is_refused(host):
    with pytest.raises(ssrf.SSRFError):
        ssrf.revalidate_at_connect(host, lambda h: [PUBLIC])


@pytest.mark.parametrize("host", ["localhost", "api.localhost", "metadata.google.internal", "redis", "admin-api"])
def test_a_name_that_can_only_be_this_deployment_is_refused_before_any_lookup(host):
    asked = []
    with pytest.raises(ssrf.SSRFError):
        ssrf.revalidate_at_connect(host, lambda h: asked.append(h) or [PUBLIC])
    assert asked == []


def test_a_name_with_any_inside_address_is_refused():
    with pytest.raises(ssrf.SSRFError):
        ssrf.revalidate_at_connect("api.example.com", lambda h: [PUBLIC, "10.0.0.5"])


def test_a_name_that_does_not_resolve_is_refused():
    with pytest.raises(ssrf.SSRFError):
        ssrf.revalidate_at_connect("api.example.com", lambda h: [])


def test_a_public_name_answers_its_checked_addresses():
    assert ssrf.revalidate_at_connect("API.example.com", lambda h: [PUBLIC]) == [PUBLIC]


def test_the_transport_dials_the_checked_address_with_the_original_host_and_sni():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={})
    t = ssrf.build_pinned_sync_transport(httpx.MockTransport(handler), lambda h: [PUBLIC])
    with httpx.Client(transport=t) as c:
        assert c.get("https://api.example.com/x").status_code == 200
    r = seen[0]
    assert r.url.host == PUBLIC and r.headers["host"] == "api.example.com"
    assert r.extensions["sni_hostname"] == "api.example.com"


def test_a_record_that_flips_to_an_inside_address_at_dial_time_reaches_nothing():
    answers = iter([[PUBLIC], ["127.0.0.1"]])
    seen = []
    t = ssrf.build_pinned_sync_transport(httpx.MockTransport(lambda r: seen.append(r) or httpx.Response(200)),
                                         lambda h: next(answers))
    with httpx.Client(transport=t) as c:
        c.get("https://api.example.com/a")
        with pytest.raises(ssrf.SSRFError):
            c.get("https://api.example.com/b")
    assert len(seen) == 1


def test_nothing_in_the_file_can_widen_the_check():
    for name in ("OperatorAllowance", "parse_allowance", "validate_url", "build_pinned_transport", "PinnedURL"):
        assert not hasattr(ssrf, name), name


def test_card_12s_code_uses_this_check():
    assert declared_call.ssrf is ssrf and feed.ssrf is ssrf


def test_a_feed_to_an_inside_address_opens_no_socket(monkeypatch):
    import socket as s
    monkeypatch.setattr(s, "create_connection", lambda *a, **k: pytest.fail("a socket was opened"))
    with pytest.raises(feed.WSError, match="private_address"):
        feed.Client.connect("api.example.com", "/ws", "X-API-Key", "k", resolver=lambda h: ["10.0.0.9"])
