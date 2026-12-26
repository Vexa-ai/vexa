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


@pytest.mark.parametrize("addresses,error", [([], outbound_url.HostUnresolvedError),
                                             (["10.0.0.5"], outbound_url.SSRFError)])
def test_a_host_with_no_address_is_told_from_an_address_that_is_refused(addresses, error):
    with pytest.raises(outbound_url.SSRFError) as refused:
        outbound_url.validate_url("https://hooks.example.com/x", lambda host: addresses)
    assert refused.type is error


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


def _first_address_unreachable(dialled):
    def answer(request):
        dialled.append(request.url.host)
        if request.url.host == "2606:2800:220:1:248:1893:25c8:1946":
            raise httpx.ConnectError("unreachable", request=request)
        return httpx.Response(200)
    return answer


def test_a_host_whose_first_address_cannot_be_reached_is_reached_at_the_next():
    dialled = []
    transport = outbound_url.build_pinned_sync_transport(
        httpx.MockTransport(_first_address_unreachable(dialled)),
        resolver=lambda host: ["2606:2800:220:1:248:1893:25c8:1946", "93.184.216.34"])
    with httpx.Client(transport=transport) as client:
        assert client.get("https://hooks.example.com/x").status_code == 200
    assert dialled == ["2606:2800:220:1:248:1893:25c8:1946", "93.184.216.34"]


def test_the_async_transport_also_tries_the_next_address():
    import asyncio
    dialled = []

    async def send():
        transport = outbound_url.build_pinned_transport(
            httpx.MockTransport(_first_address_unreachable(dialled)),
            resolver=lambda host: ["2606:2800:220:1:248:1893:25c8:1946", "93.184.216.34"])
        async with httpx.AsyncClient(transport=transport) as client:
            return (await client.post("https://hooks.example.com/x", content=b"{}")).status_code

    assert asyncio.run(send()) == 200
    assert dialled == ["2606:2800:220:1:248:1893:25c8:1946", "93.184.216.34"]


def test_an_address_that_does_not_answer_in_time_moves_on_to_the_next():
    dialled = []

    def answer(request):
        dialled.append(request.url.host)
        if request.url.host == "2606:2800:220:1:248:1893:25c8:1946":
            raise httpx.ConnectTimeout("no answer", request=request)
        return httpx.Response(200)

    transport = outbound_url.build_pinned_sync_transport(
        httpx.MockTransport(answer), resolver=lambda host: ["2606:2800:220:1:248:1893:25c8:1946", "93.184.216.34"])
    with httpx.Client(transport=transport) as client:
        assert client.get("https://hooks.example.com/x").status_code == 200
    assert dialled == ["2606:2800:220:1:248:1893:25c8:1946", "93.184.216.34"]


def test_an_error_after_connecting_does_not_move_on():
    dialled = []

    def answer(request):
        dialled.append(request.url.host)
        raise httpx.ReadTimeout("slow answer", request=request)

    transport = outbound_url.build_pinned_sync_transport(
        httpx.MockTransport(answer), resolver=lambda host: ["93.184.216.34", "93.184.216.35"])
    with httpx.Client(transport=transport) as client:
        with pytest.raises(httpx.ReadTimeout):
            client.get("https://hooks.example.com/x")
    assert dialled == ["93.184.216.34"]


def test_a_host_none_of_whose_addresses_connects_fails_to_connect():
    def answer(request):
        raise httpx.ConnectError("unreachable", request=request)

    transport = outbound_url.build_pinned_sync_transport(
        httpx.MockTransport(answer), resolver=lambda host: ["93.184.216.34", "93.184.216.35"])
    with httpx.Client(transport=transport) as client:
        with pytest.raises(httpx.ConnectError):
            client.get("https://hooks.example.com/x")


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
