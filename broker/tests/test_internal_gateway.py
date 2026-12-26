"""The one address inside this deployment a person's own key may be sent to (internal_gateway.py): off unless the operator names it,
that exact name at that scheme and port, private addresses alone, never a redirect, and no other host any wider than before."""
from __future__ import annotations

from dataclasses import replace

import httpx
import pytest

from vexa_broker.calls import declared_call
from vexa_broker.outside import internal_gateway as ig, address as ssrf
from vexa_broker.connect import own_key as ok
from vexa_broker.connections.grants import Refused
from vexa_broker.settings import load
from vexa_broker.config_preflight import ConfigError
from test_own_keys import KEY, ME, body, spec

NAME = "gateway.vexa.svc.cluster.local"
GATEWAY = ig.parse("http://%s:8056" % NAME)


@pytest.fixture
def service(monkeypatch):
    class Service:
        seen, ips, answer = [], ["10.4.0.7"], staticmethod(lambda r: httpx.Response(200, json={"meetings": []}))

        def handler(self, request):
            self.seen.append(request)
            return self.answer(request)
    s = Service()
    s.seen = []
    monkeypatch.setattr(declared_call, "TRANSPORT", httpx.MockTransport(s.handler))
    monkeypatch.setattr(declared_call, "RESOLVER", lambda host: s.ips)
    return s


def own(broker, gateway=GATEWAY):
    broker.settings = replace(broker.settings, internal_gateway=gateway)
    return ok.OwnKeys(broker, None)


def send(keys, host=NAME):
    s = spec(host=host)
    return keys._send(s, *ok._url(s, "charts.list", {"limit": 1}), KEY, ME)


def test_the_named_gateway_is_called_at_its_scheme_and_port(broker, service):
    code, _, answer = send(own(broker))
    (r,) = service.seen
    assert (code, answer) == (200, {"meetings": []})
    assert str(r.url) == "http://10.4.0.7:8056/api/charts?limit=1" and r.method == "GET"
    assert r.headers["host"] == NAME + ":8056" and r.headers["authorization"] == "Bearer " + KEY


def test_unset_the_name_is_refused_and_reaches_nothing(broker, service):
    keys = own(broker, None)
    assert ok.fits(spec(host=NAME)) != "" and ok.fits(spec(host="gateway")) != ""
    assert keys.page("44444444-4444-4444-8444-444444444444", ME, {"body": body(host=NAME)})["status"] == "no"
    with pytest.raises(Refused):
        send(keys)
    assert service.seen == []


def test_set_only_that_exact_name_fits(broker):
    assert ok.fits(spec(host=NAME), (), GATEWAY) == ""
    for host in ("x." + NAME, "vexa.svc.cluster.local", "admin.vexa.svc.cluster.local", NAME + ":8056", NAME.upper(), "10.4.0.7", "localhost"):
        assert ok.fits(spec(host=host), (), GATEWAY) != "", host


def test_another_host_stays_on_public_addresses(broker, service):
    with pytest.raises(Refused):
        send(own(broker), "eu.acme.com")                 # it resolves to a private address here
    assert service.seen == []


@pytest.mark.parametrize("ips", [[], ["127.0.0.1"], ["::1"], ["169.254.169.254"], ["fe80::1"], ["fd00:ec2::254"], ["0.0.0.0"],
                                 ["100.100.100.200"], ["93.184.216.34"], ["10.4.0.7", "127.0.0.1"], ["10.4.0.7", "93.184.216.34"],
                                 ["::ffff:10.4.0.7"], ["fd12::5efe:7f00:1"], ["nonsense"]])
def test_the_name_must_resolve_to_private_addresses_alone(broker, service, ips):
    service.ips = ips
    with pytest.raises(Refused):
        send(own(broker))
    assert service.seen == []


@pytest.mark.parametrize("setting,host,address", [
    ("http://%s:8056" % NAME, NAME, "http://%s:8056" % NAME), ("http://%s:80" % NAME, NAME, "http://" + NAME),
    ("https://" + NAME, NAME, "https://" + NAME), ("https://%s:8443" % NAME, NAME, "https://%s:8443" % NAME),
    ("http://%s:8056" % NAME, "eu.acme.com", "https://eu.acme.com")])
def test_the_page_is_told_the_address_the_key_goes_to(broker, setting, host, address):
    shown = own(broker, ig.parse(setting)).page("44444444-4444-4444-8444-444444444444", ME, {"body": body(host=host)})
    assert (shown["status"], shown["host"], shown["address"]) == ("ok", host, address)


def test_a_redirect_is_not_followed(broker, service):
    service.answer = lambda r: httpx.Response(302, headers={"location": "http://10.4.0.8/"})
    assert send(own(broker))[0] == 302 and len(service.seen) == 1


def test_the_transport_refuses_another_host_port_or_scheme():
    t = ig.transport(GATEWAY, httpx.MockTransport(lambda r: httpx.Response(200)), lambda h: ["10.4.0.7"])
    for url in ("https://other.example.com/", "https://%s:9000/" % NAME, "http://%s/" % NAME):
        with pytest.raises(ssrf.SSRFError):
            t.handle_request(httpx.Request("GET", url))


def test_https_keeps_the_name_for_the_certificate(service):
    t = ig.transport(ig.parse("https://gateway"), httpx.MockTransport(service.handler), lambda h: ["192.168.1.5"])
    t.handle_request(httpx.Request("GET", "https://gateway/meetings"))
    assert str(service.seen[0].url) == "https://192.168.1.5/meetings" and service.seen[0].extensions["sni_hostname"] == "gateway"


@pytest.mark.parametrize("value", ["gateway:8056", "ftp://gateway", "http://gateway/", "http://gateway/x", "http://gateway?x=1", "http://u:p@gateway",
                                   "http://10.4.0.7:8056", "http://2130706433", "http://[fd12::1]", "http://localhost:8056",
                                   "http://a.localhost", "http://metadata.google.internal", "http://gate way", "http://Gateway",
                                   "http://gateway:0x", "http://gateway:99999", "http://gateway:0", "https://gateway:0", "http://"])
def test_a_setting_that_is_no_name_stops_the_boot(value):
    with pytest.raises(ValueError):
        ig.parse(value)
    with pytest.raises(ConfigError, match=ig.KEY):
        load({ig.KEY: value})
