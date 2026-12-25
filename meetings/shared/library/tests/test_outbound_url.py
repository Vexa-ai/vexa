"""The guard against the table of addresses, names and URLs it shares with the bot's own guard."""
import json
from pathlib import Path

import httpx
import pytest

from vexa_shared import outbound_url

CONTRACTS = Path(__file__).resolve().parents[2] / "contracts"
TABLE = json.loads((CONTRACTS / "outbound-url.v1/golden/outbound-url-vectors.json").read_text())


@pytest.mark.parametrize("row", TABLE["addresses"], ids=lambda r: r["addr"] or "<empty>")
def test_address(row):
    assert outbound_url.is_blocked_ip(row["addr"]) is row["blocked"]


@pytest.mark.parametrize("row", TABLE["hostnames"], ids=lambda r: r["host"] or "<empty>")
def test_hostname(row):
    assert outbound_url.is_blocked_hostname(row["host"]) is row["blocked"]


@pytest.mark.parametrize("row", TABLE["urls"], ids=lambda r: r["url"])
def test_url(row):
    def resolver(host):
        assert row["resolved"] is not None, f"{row['url']} is a literal address and needs no lookup"
        return list(row["resolved"])

    if row["refused"]:
        with pytest.raises(outbound_url.SSRFError):
            outbound_url.validate_url(row["url"], resolver=resolver)
    else:
        assert outbound_url.validate_url(row["url"], resolver=resolver).url == row["url"]


@pytest.mark.parametrize("resolve", [True, False])
def test_the_answer_is_the_address_that_was_checked(resolve):
    pinned = outbound_url.validate_url("  https://hooks.example.com/x \n", lambda host: ["93.184.216.34"],
                                       resolve=resolve)
    assert pinned.url == str(pinned) == "https://hooks.example.com/x"


def test_every_request_is_dialled_at_the_checked_address():
    dialled = []

    def answer(request):
        dialled.append((request.url.host, request.headers["host"], request.extensions["sni_hostname"]))
        return httpx.Response(200)

    transport = outbound_url.build_pinned_sync_transport(httpx.MockTransport(answer),
                                                         resolver=lambda host: ["93.184.216.34"])
    with httpx.Client(transport=transport) as client:
        client.get("https://hooks.example.com/x")
    assert dialled == [("93.184.216.34", "hooks.example.com", "hooks.example.com")]


def test_a_redirect_uses_the_new_hosts_tls_name_also_when_it_is_an_address():
    seen = []

    def answer(request):
        seen.append((request.url.host, request.headers["host"], request.extensions.get("sni_hostname")))
        return httpx.Response(302, headers={"location": "https://93.184.216.35/y"}) if len(seen) == 1 else httpx.Response(200)

    transport = outbound_url.build_pinned_sync_transport(httpx.MockTransport(answer),
                                                         resolver=lambda host: ["93.184.216.34"])
    with httpx.Client(transport=transport, follow_redirects=True) as client:
        assert str(client.get("https://hooks.example.com/x").url) == "https://93.184.216.35/y"
    assert seen == [("93.184.216.34", "hooks.example.com", "hooks.example.com"), ("93.184.216.35", "93.184.216.35", None)]


def test_a_redirect_to_an_internal_address_is_refused():
    names = {"hooks.example.com": ["93.184.216.34"], "inside.example.com": ["10.0.0.5"]}
    inner = httpx.MockTransport(lambda r: httpx.Response(302, headers={"location": "http://inside.example.com/"}))
    transport = outbound_url.build_pinned_sync_transport(inner, resolver=names.__getitem__)
    with httpx.Client(transport=transport, follow_redirects=True) as client:
        with pytest.raises(outbound_url.SSRFError):
            client.get("https://hooks.example.com/x")


def test_an_operator_may_name_an_internal_host_but_never_this_machine():
    allow = outbound_url.parse_allowance("cal.corp.example, 10.20.0.0/16")
    inside = outbound_url.validate_url("https://cal.corp.example/x.ics", lambda host: ["10.1.2.3"], allow=allow)
    assert inside.pinned_ips == ["10.1.2.3"]
    with pytest.raises(outbound_url.SSRFError):
        outbound_url.validate_url("https://cal.corp.example/x.ics", lambda host: ["169.254.169.254"], allow=allow)
    for refused in ("0.0.0.0/0", "127.0.0.0/8", "localhost", "*.corp.example", "http://cal.corp.example"):
        with pytest.raises(ValueError):
            outbound_url.parse_allowance(refused)
