"""What stops a start, what only lowers a capability, and what a live check says."""
import io
import json
import urllib.parse
import urllib.request
import urllib.response
from email.message import Message
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import pytest

from vexa_shared.settings_check import (CONFIG_FAULT_KINDS, CONFIGURED, MISCONFIGURED, NOT_CONFIGURED, ConfigError,
                                        SettingsCheck, probe_url)
from vexa_shared.settings_check import probes
from vexa_shared.settings_check.probes import _place, _Redirected, _SameHost, _shown

DECLARATION = {
    "service": "example",
    "keys": [
        {"key": "TOKEN", "class": "required-explicit", "description": "signs", "forbidden_values": ["changeme"]},
        {"key": "OTHER", "class": "required-explicit", "description": "opens"},
        {"key": "LEVEL", "class": "defaulted", "default": "info"},
        {"key": "STT_URL", "class": "capability", "capability": "stt"},
        {"key": "STT_KEY", "class": "capability", "capability": "stt"},
    ],
    "capabilities": {"stt": {"mode": "all", "probe": {"kind": "http", "http": {
        "url_key": "STT_URL", "auth_key": "STT_KEY", "path": "/v1/audio/transcriptions",
        "exhausted_statuses": [402], "invalid_statuses": [404], "payload": "audio"}}}},
}
SET = {"TOKEN": "a-real-one", "OTHER": "another"}


def check(tmp_path, declaration=DECLARATION):
    path = tmp_path / "config.v1.json"
    path.write_text(json.dumps(declaration))
    return SettingsCheck(path)


@pytest.fixture
def endpoint():
    """A speech-to-text endpoint that answers the status set on it and keeps what it was asked."""
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            size = int(self.headers["Content-Length"])
            server.asked.append((self.path, dict(self.headers), self.rfile.read(size)))
            moved = server.location and self.path != server.location
            self.send_response(server.status if moved or not server.settles else 200)
            if server.location:
                self.send_header("Location", server.location)
            self.end_headers()

        def do_GET(self):
            server.asked.append((self.path, dict(self.headers), b""))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    server.status, server.asked, server.location, server.settles = 200, [], None, False
    server.url = f"http://127.0.0.1:{server.server_port}"
    Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def test_every_missing_setting_is_named_at_once(tmp_path):
    with pytest.raises(ConfigError, match=r"TOKEN \(signs\); OTHER \(opens\)"):
        check(tmp_path).preflight({"TOKEN": "  "})


def test_a_published_placeholder_stops_the_start_and_is_not_repeated(tmp_path):
    with pytest.raises(ConfigError) as refusal:
        check(tmp_path).preflight({**SET, "TOKEN": " changeme "})
    assert "TOKEN" in str(refusal.value) and "changeme" not in str(refusal.value)


def test_a_capability_never_stops_the_start(tmp_path):
    settings = check(tmp_path)
    assert settings.preflight(SET)["capabilities"] == {"stt": {"state": NOT_CONFIGURED}}
    half = {**SET, "STT_URL": "http://stt"}
    assert settings.preflight(half)["capabilities"] == {"stt": {"state": MISCONFIGURED}}
    assert settings.missing_capability_keys("stt", half) == ["STT_KEY"]


def test_a_capability_the_declaration_lacks_is_a_bug(tmp_path):
    with pytest.raises(ConfigError):
        check(tmp_path).capability_state("video", {})
    with pytest.raises(ConfigError):
        check(tmp_path, {"keys": [{"key": "A", "class": "capability", "capability": "none"}]})


@pytest.mark.parametrize("status, kind", [(401, "unauthorized"), (402, "exhausted"), (404, "invalid_endpoint"),
                                          (500, "unreachable"), (503, "unreachable")])
def test_a_refused_live_check_lowers_the_capability(tmp_path, endpoint, status, kind):
    endpoint.status = status
    settings = check(tmp_path)
    env = {**SET, "STT_URL": endpoint.url, "STT_KEY": "k"}
    row = settings.preflight(env)["capabilities"]["stt"]
    assert (row["state"], row["probe"]["kind"]) == (MISCONFIGURED, kind)
    assert settings.capability_state("stt", env) == CONFIGURED
    assert settings.cached_probe_verdict("stt")["kind"] == kind


def _with_ttl(ttl_s):
    stt = DECLARATION["capabilities"]["stt"]
    return {**DECLARATION, "capabilities": {"stt": {**stt, "probe": {**stt["probe"], "ttl_s": ttl_s}}}}


def test_a_config_fault_stands_for_its_probe_life_and_an_ok_only_for_max_age(tmp_path, endpoint):
    endpoint.status = 402
    settings = check(tmp_path, _with_ttl(900))
    env = {**SET, "STT_URL": endpoint.url, "STT_KEY": "k"}
    settings.preflight(env)
    settings._probes["stt"]["at"] -= 120
    assert settings.cached_probe_verdict("stt", max_age_s=60)["kind"] == "exhausted"
    settings._probes["stt"]["at"] -= 900
    assert settings.cached_probe_verdict("stt", max_age_s=60) is None

    endpoint.status = 200
    settings.forget_probes()
    settings.preflight(env)
    assert settings.cached_probe_verdict("stt", max_age_s=60)["ok"] is True
    settings._probes["stt"]["at"] -= 120
    assert settings.cached_probe_verdict("stt", max_age_s=60) is None


def test_a_fault_that_is_over_is_cleared_by_the_next_health_check_within_three_minutes(tmp_path, endpoint):
    endpoint.status = 402
    settings = check(tmp_path, _with_ttl(900))
    env = {**SET, "STT_URL": endpoint.url, "STT_KEY": "k"}
    settings.preflight(env)
    endpoint.status = 200
    settings._probes["stt"]["at"] -= 170
    settings.capability_health(env)
    assert settings.cached_probe_verdict("stt", max_age_s=60)["kind"] == "exhausted"
    assert len(endpoint.asked) == 1
    settings._probes["stt"]["at"] -= 11
    assert settings.capability_health(env)["stt"]["state"] == CONFIGURED
    assert settings.cached_probe_verdict("stt", max_age_s=60)["ok"] is True


def test_the_live_check_sends_real_audio_once_and_remembers_the_answer(tmp_path, endpoint):
    settings = check(tmp_path)
    env = {**SET, "STT_URL": endpoint.url, "STT_KEY": "k"}
    assert settings.cached_probe_verdict("stt") is None
    settings.preflight(env)
    settings.capability_health(env)
    (path, headers, body), = endpoint.asked
    assert path == "/v1/audio/transcriptions" and headers["Authorization"] == "Bearer k"
    assert headers["Idempotency-Key"] and b"RIFF" in body
    settings.forget_probes()
    assert settings.cached_probe_verdict("stt") is None


@pytest.mark.parametrize("base", ["https://a.example", "https://a.example/v1", "https://a.example/v1/audio/transcriptions/"])
def test_a_base_and_a_full_address_give_the_same_endpoint(base):
    assert probe_url(base, "/v1/audio/transcriptions") == "https://a.example/v1/audio/transcriptions"


TYPED = {
    "service": "example",
    "keys": [
        {"key": "TOKEN", "class": "required-explicit", "description": "signs", "forbidden_values": ["changeme"]},
        {"key": "POOL_SIZE", "class": "defaulted", "default": "5", "type": "integer", "minimum": 1, "maximum": 50},
        {"key": "WAIT_S", "class": "defaulted", "default": "2.5", "type": "number", "minimum": 0,
         "former_values": ["2m"]},
        {"key": "WARM_UP", "class": "defaulted", "default": "false", "type": "boolean"},
        {"key": "HOOK_URL", "class": "defaulted", "default": "", "type": "address"},
    ],
}


def test_every_mistake_of_a_start_is_named_at_once_and_no_value(tmp_path):
    env = {"TOKEN": "", "POOL_SIZE": "ten-secret", "WAIT_S": "-1", "WARM_UP": "maybe-secret",
           "HOOK_URL": "someone:secret@host"}
    with pytest.raises(ConfigError) as refusal:
        check(tmp_path, TYPED).preflight(env)
    text = str(refusal.value)
    for reason in ("TOKEN (signs)", "POOL_SIZE must be a whole number", "WAIT_S must be 0 or more",
                   "WARM_UP must be true or false", "HOOK_URL must be an address"):
        assert reason in text
    assert "secret" not in text


@pytest.mark.parametrize("key, value", [
    ("POOL_SIZE", "0"), ("POOL_SIZE", "51"), ("POOL_SIZE", "5.0"), ("WAIT_S", "nan"), ("WAIT_S", "inf"),
    ("HOOK_URL", "ftp://host"), ("HOOK_URL", "https://"), ("HOOK_URL", "https://host:port"), ("HOOK_URL", "https://a b"),
])
def test_a_value_of_another_kind_or_out_of_range_stops_the_start(tmp_path, key, value):
    with pytest.raises(ConfigError, match=key):
        check(tmp_path, TYPED).preflight({"TOKEN": "t", key: value})


def test_an_empty_setting_means_the_default_and_a_good_one_is_read(tmp_path):
    settings = check(tmp_path, TYPED)
    empty = {"TOKEN": "t", "POOL_SIZE": "", "WAIT_S": " ", "WARM_UP": "", "HOOK_URL": ""}
    settings.preflight(empty)
    assert (settings.integer("POOL_SIZE", 5, empty), settings.number("WAIT_S", 2.5, empty),
            settings.boolean("WARM_UP", False, empty), settings.text("HOOK_URL", "none", empty)) == (5, 2.5, False, "none")
    given = {"TOKEN": "t", "POOL_SIZE": " 7 ", "WAIT_S": "0", "WARM_UP": "ON", "HOOK_URL": "https://a.example:8443/x"}
    settings.preflight(given)
    assert (settings.integer("POOL_SIZE", 5, given), settings.number("WAIT_S", 2.5, given),
            settings.boolean("WARM_UP", False, given)) == (7, 0.0, True)


def test_a_value_an_earlier_release_ran_with_only_warns_and_means_the_default(tmp_path, caplog):
    settings, env = check(tmp_path, TYPED), {"TOKEN": "t", "WAIT_S": "2m"}
    settings.preflight(env)
    assert settings.number("WAIT_S", 2.5, env) == 2.5
    assert "WAIT_S holds a value only earlier releases accepted" in caplog.text and "2m" not in caplog.text


def test_a_misspelt_name_only_warns_and_another_services_name_says_nothing(tmp_path, caplog):
    check(tmp_path, TYPED).preflight({"TOKEN": "t", "POOL_SZIE": "9", "PATH": "/bin", "OTHER_SERVICE_URL": "x"})
    assert "POOL_SZIE is not a setting of this service; did you mean POOL_SIZE?" in caplog.text
    assert "PATH" not in caplog.text and "OTHER_SERVICE_URL" not in caplog.text


def test_an_unknown_type_in_a_declaration_is_a_bug(tmp_path):
    with pytest.raises(ConfigError, match="unknown type"):
        check(tmp_path, {"keys": [{"key": "A", "class": "defaulted", "default": "", "type": "colour"}]})


def test_a_failed_live_check_shows_neither_the_key_nor_a_login(tmp_path, endpoint, caplog):
    settings = check(tmp_path)
    broken_key = {**SET, "STT_URL": endpoint.url, "STT_KEY": "dummy-one\ndummy-two"}
    row = settings.preflight(broken_key)["capabilities"]["stt"]
    assert row["probe"] == {"ok": False, "kind": "unreachable", "reason": "unreachable: ValueError"}
    settings.preflight({**SET, "STT_URL": "dummy-address", "STT_KEY": "k"})
    endpoint.status = 404
    row = settings.preflight({**SET, "STT_URL": endpoint.url + "/v1?key=dummy-key", "STT_KEY": "k"})["capabilities"]["stt"]
    assert endpoint.url in row["probe"]["reason"] and "dummy" not in row["probe"]["reason"]
    assert _shown("https://dummy-user:dummy-pass@a.example:8443/v1?k=dummy#dummy") == "https://a.example:8443/v1"
    assert "dummy" not in caplog.text


def test_the_live_check_says_which_client_it_is(tmp_path, endpoint):
    check(tmp_path).preflight({**SET, "STT_URL": endpoint.url, "STT_KEY": "k"})
    assert endpoint.asked[0][1]["User-Agent"] == "vexa-config-preflight/1"


def test_a_service_may_give_its_own_rows(tmp_path):
    rows = {"stt": {"state": CONFIGURED}}
    assert check(tmp_path).preflight(SET, rows_of=lambda env, force_probe: rows)["capabilities"] is rows


def test_a_redirect_to_another_host_is_named_and_gets_no_key(tmp_path, endpoint):
    env = {**SET, "STT_URL": endpoint.url, "STT_KEY": "k"}
    endpoint.status = 302
    endpoint.location = endpoint.url.replace("127.0.0.1", "localhost") + "/other"
    row = check(tmp_path).preflight(env)["capabilities"]["stt"]
    assert (row["state"], row["probe"]["kind"]) == (MISCONFIGURED, "redirected")
    assert "redirects" in row["probe"]["reason"] and len(endpoint.asked) == 1


def test_a_redirect_from_https_to_http_on_the_same_host_names_the_scheme():
    asked = urllib.request.Request("https://a.example/x", data=b"x", headers={"Authorization": "Bearer k"})
    with pytest.raises(_Redirected, match="host, port or scheme"):
        _SameHost().redirect_request(asked, None, 307, "", {}, "http://a.example/x")


def former(tmp_path, kind, listed, **more):
    return check(tmp_path, {"service": "example", "keys": [
        {"key": "A", "class": "defaulted", "default": "", "type": kind, "former_values": listed, **more}]})


def test_a_former_value_keeps_its_meaning_whatever_the_type_reads(tmp_path, caplog):
    for kind, listed, raw, method, default, meant in (
            ("boolean", {"1": "false"}, "1", "boolean", True, False),
            ("integer", {"0": None}, "0", "integer", 5, 5),
            ("integer", {"5.0": "5"}, "5.0", "integer", 1, 5),
            ("number", {"inf": "inf"}, "inf", "number", 1.0, float("inf"))):
        caplog.clear()
        settings = former(tmp_path, kind, listed)
        settings.preflight({"A": raw})
        assert getattr(settings, method)("A", default, {"A": raw}) == meant
        assert "A holds a value only earlier releases accepted" in caplog.text


def test_a_former_address_gives_the_default_or_itself(tmp_path):
    settings = former(tmp_path, "address", {"off": None, "host:80": "host:80"})
    settings.preflight({"A": "off"})
    assert settings.text("A", "http://default", {"A": "off"}) == "http://default"
    assert settings.text("A", "http://default", {"A": "host:80"}) == "host:80"


def test_a_former_value_whose_meaning_cannot_be_read_is_a_bug(tmp_path):
    with pytest.raises(ConfigError, match="former"):
        former(tmp_path, "integer", {"x": "many"})


@pytest.mark.parametrize("listed, raw, meant", [
    ({"yes": "false"}, "YES", False), ({"TRUE": "false"}, "True", False), ({"TRUE": "false"}, "true", True),
    ({"FALSE": "true"}, "false", False), ({"TRUE": "false", "True": "true"}, "True", True), (["on"], "On", False)])
def test_a_former_switch_is_matched_without_regard_to_case(tmp_path, caplog, listed, raw, meant):
    settings = former(tmp_path, "boolean", listed)
    settings.preflight({"A": raw})
    assert settings.boolean("A", False, {"A": raw}) is meant
    assert ("only earlier releases accepted" in caplog.text) == (raw not in ("true", "false"))


def test_former_values_without_a_type_are_a_bug_that_names_the_setting(tmp_path):
    for listed in (["old"], {"old": "new"}):
        with pytest.raises(ConfigError, match="'A' lists former values but has no type"):
            check(tmp_path, {"keys": [{"key": "A", "class": "defaulted", "default": "", "former_values": listed}]})


@pytest.mark.parametrize("limits, asked", [
    ({"minimum": 1, "maximum": 50}, "a whole number, from 1 to 50"), ({"minimum": 0}, "a whole number, 0 or more"),
    ({"maximum": 9}, "a whole number, 9 or less"), ({}, "a whole number:")])
def test_the_warning_for_a_former_value_names_the_range_and_not_the_value(tmp_path, caplog, limits, asked):
    former(tmp_path, "integer", ["7777"], **limits).preflight({"A": "7777"})
    assert asked in caplog.text and "7777" not in caplog.text


def capability_with_former_values():
    declaration = json.loads(json.dumps(DECLARATION))
    url = next(e for e in declaration["keys"] if e["key"] == "STT_URL")
    url.update(type="address", former_values={"off": None})
    return declaration, url["former_values"]


def test_a_capability_and_its_live_check_see_what_a_former_value_meant(tmp_path, endpoint):
    declaration, listed = capability_with_former_values()
    listed["old-name"] = endpoint.url
    settings = check(tmp_path, declaration)
    off = {**SET, "STT_URL": "off", "STT_KEY": "k"}
    assert settings.capability_state("stt", off) == MISCONFIGURED       # a key and no address
    assert settings.missing_capability_keys("stt", off) == ["STT_URL"]
    named = {**SET, "STT_URL": "old-name", "STT_KEY": "k"}
    assert settings.preflight(named)["capabilities"]["stt"]["state"] == CONFIGURED and len(endpoint.asked) == 1


@pytest.mark.parametrize("status", [307, 308])
def test_a_same_host_redirect_that_keeps_the_request_is_followed_with_its_body(tmp_path, endpoint, status):
    endpoint.status, endpoint.location, endpoint.settles = status, "/moved", True
    env = {**SET, "STT_URL": endpoint.url, "STT_KEY": "k"}
    assert check(tmp_path).preflight(env)["capabilities"]["stt"]["probe"] == {"ok": True, "status": 200}
    first, second = endpoint.asked
    assert second[0] == "/moved" and second[2] == first[2] and second[1]["Authorization"] == "Bearer k"


@pytest.mark.parametrize("status, location", [
    (307, "/loop"), (308, "/loop"), (301, "/same"), (302, "/same"), (303, "/same"),
    (302, "file:///etc/hosts"), (307, "file:///etc/hosts"), (302, None)])
def test_a_redirect_that_leads_to_no_answer_does_not_pass(tmp_path, endpoint, status, location):
    endpoint.status, endpoint.location = status, location
    row = check(tmp_path).preflight({**SET, "STT_URL": endpoint.url, "STT_KEY": "k"})["capabilities"]["stt"]
    assert (row["state"], row["probe"]["kind"]) == (MISCONFIGURED, "redirected")
    assert row["probe"]["kind"] not in CONFIG_FAULT_KINDS       # shown, and no bot's start is refused for it


class TwoHosts(_SameHost):
    """http://a.example redirects with `code` to `location`; what stands there answers `there`. No network."""
    handler_order = 100     # before urllib's own handlers
    code, location, there = 307, "/moved", 200

    def http_open(self, req):
        first = req.full_url.startswith("http://a.example/v1")
        message = Message()
        message["Location"] = self.location
        response = urllib.response.addinfourl(io.BytesIO(b""), message, req.full_url, self.code if first else self.there)
        response.msg = ""
        return response


@pytest.mark.parametrize("code", [301, 302, 303, 307, 308])
@pytest.mark.parametrize("location, there", [("/moved", 200), ("/moved", 401), ("/moved", 404), ("http://b.example/x", 200)])
def test_no_redirect_refuses_a_bots_start(tmp_path, monkeypatch, code, location, there):
    """Release 0.14 took every one of these addresses for reachable and started the bot, which records even
    when no words come. The address is shown as misconfigured, but where the audio passes."""
    web = type("Web", (TwoHosts,), {"code": code, "location": location, "there": there})
    monkeypatch.setattr(probes, "_opener", urllib.request.build_opener(web))
    row = check(tmp_path).preflight({**SET, "STT_URL": "http://a.example", "STT_KEY": "k"})["capabilities"]["stt"]
    assert row["probe"].get("kind") not in CONFIG_FAULT_KINDS
    passes = code in (307, 308) and location == "/moved" and there == 200
    assert row["state"] == (CONFIGURED if passes else MISCONFIGURED)
    assert passes or (row["probe"]["kind"] == "redirected" and row["probe"]["reason"])


@pytest.mark.parametrize("answer", [401, 402, 403, 404])
def test_a_refusal_where_a_redirect_led_to_refuses_no_start(tmp_path, monkeypatch, answer):
    web = type("Web", (TwoHosts,), {"there": answer})
    monkeypatch.setattr(probes, "_opener", urllib.request.build_opener(web))
    row = check(tmp_path).preflight({**SET, "STT_URL": "http://a.example", "STT_KEY": "k"})["capabilities"]["stt"]
    assert row["state"] == MISCONFIGURED and row["probe"]["status"] == answer
    assert row["probe"]["kind"] == "redirected" and row["probe"]["kind"] not in CONFIG_FAULT_KINDS


def test_the_usual_port_is_the_same_host_as_none():
    def place(url):
        return _place(urllib.parse.urlsplit(url))
    assert place("https://a.example") == place("https://A.example:443") != place("https://a.example:8443")
    assert place("http://a.example") == place("http://a.example:80") != place("https://a.example")


def test_a_redirect_that_drops_the_audio_is_not_followed(tmp_path, endpoint):
    endpoint.status, endpoint.location, endpoint.settles = 302, "/same", True
    row = check(tmp_path).preflight({**SET, "STT_URL": endpoint.url, "STT_KEY": "k"})["capabilities"]["stt"]
    assert "drops the audio" in row["probe"]["reason"] and len(endpoint.asked) == 1


@pytest.mark.parametrize("answer, kind", [(401, "redirected"), (400, "redirected"), (402, "redirected"),
                                          (404, "redirected"), (500, "redirected"), (200, None), (204, None)])
def test_from_http_to_https_the_key_is_not_carried_along(tmp_path, monkeypatch, answer, kind):
    seen = []

    class Web(_SameHost):
        """Both hosts of the redirect, with no network: http answers 308 to https, https answers `answer`."""
        handler_order = 100     # before urllib's own handlers

        def http_open(self, req):
            seen.append(req)
            return self.answer(req, 308, {"Location": "https://a.example/v1/audio/transcriptions"})

        def https_open(self, req):
            seen.append(req)
            return self.answer(req, answer, {})

        @staticmethod
        def answer(req, code, headers):
            message = Message()
            for name, value in headers.items():
                message[name] = value
            response = urllib.response.addinfourl(io.BytesIO(b""), message, req.full_url, code)
            response.msg = ""
            return response

    monkeypatch.setattr(probes, "_opener", urllib.request.build_opener(Web))
    row = check(tmp_path).preflight({**SET, "STT_URL": "http://a.example", "STT_KEY": "k"})["capabilities"]["stt"]
    first, second = seen
    assert first.get_header("Authorization") == "Bearer k" and second.get_header("Authorization") is None
    assert second.data == first.data and row["probe"].get("kind") == kind
    assert kind is None or "the key is not carried along" in row["probe"]["reason"]


@pytest.mark.parametrize("url, target", [("http://a.example/x", "http://a.example/y"),
                                         ("http://a.example/x", "https://a.example/x")])
def test_a_redirect_never_repeats_the_key_of_a_proxy(url, target):
    asked = urllib.request.Request(url, data=b"x", headers={"Authorization": "Bearer k", "Proxy-Authorization": "Basic p"})
    again = _SameHost().redirect_request(asked, None, 307, "", {}, target)
    assert again.get_header("Proxy-authorization") is None
    assert again.get_header("Authorization") == (None if target.startswith("https") else "Bearer k")


def test_a_refresh_by_the_model_list_does_not_lift_a_redirect_that_loses_the_audio(tmp_path, endpoint, monkeypatch):
    declaration = json.loads(json.dumps(DECLARATION))
    http = declaration["capabilities"]["stt"]["probe"]["http"]
    http["model_refresh"] = {"mode_key": "MODE", "model_key": "MODEL"}
    settings = check(tmp_path, declaration)
    env = {**SET, "STT_URL": endpoint.url, "STT_KEY": "k", "MODE": "models"}
    now = [1000.0]
    monkeypatch.setattr("vexa_shared.settings_check.check.time.monotonic", lambda: now[0])
    endpoint.status, endpoint.location = 302, "/same"
    assert settings.preflight(env)["capabilities"]["stt"]["probe"]["kind"] == "redirected"
    now[0] += 61
    row = settings.capability_health(env)["stt"]
    assert (row["state"], row["probe"]["kind"]) == (MISCONFIGURED, "redirected")
    endpoint.status, endpoint.location = 200, None          # the address is right again: the audio itself proves it
    now[0] += 61
    assert settings.capability_health(env)["stt"]["state"] == CONFIGURED and b"RIFF" in endpoint.asked[-1][2]
    now[0] += 61
    assert settings.capability_health(env)["stt"]["probe"]["check"] == "models"


@pytest.mark.parametrize("hops, passes", [(20, True), (21, False)])
def test_a_request_is_repeated_as_often_as_the_bot_repeats_it(hops, passes):
    class Hops(urllib.request.HTTPHandler):
        asked = 0

        def http_open(self, req):
            Hops.asked += 1
            body, headers = io.BytesIO(b""), Message()
            if Hops.asked <= hops:
                headers["Location"] = f"/{Hops.asked % 2}"      # two addresses in turn: each hop counts, not each address
            answer = urllib.response.addinfourl(body, headers, req.full_url, 307 if Hops.asked <= hops else 200)
            answer.msg = ""
            return answer

    asked = urllib.request.Request("http://a.example/x", data=b"audio", headers={"Authorization": "Bearer k"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), Hops, _SameHost)
    if passes:
        assert opener.open(asked).status == 200
    else:
        with pytest.raises(_Redirected, match="more than 20 times"):
            opener.open(asked)
    assert Hops.asked == 21


def redirected_probe(tmp_path, monkeypatch, *answers, mode="models", ttl=600):
    """The service's rows after a check at the start and one 61 s after each other, with these answers of the probe."""
    declaration = json.loads(json.dumps(DECLARATION))
    probe = declaration["capabilities"]["stt"]["probe"]
    probe["ttl_s"] = ttl
    probe["http"]["model_refresh"] = {"mode_key": "MODE", "model_key": "MODEL"}
    settings = check(tmp_path, declaration)
    env = {**SET, "STT_URL": "http://a.example", "STT_KEY": "k", "MODE": mode}
    now, asked, left = [1000.0], [], list(answers)
    monkeypatch.setattr("vexa_shared.settings_check.check.time.monotonic", lambda: now[0])

    def answer(spec, _env):
        asked.append("models" if "discover_model" in spec["http"] else "audio")
        return dict(left.pop(0))

    monkeypatch.setattr("vexa_shared.settings_check.check.run_probe", answer)
    rows = [settings.preflight(env)["capabilities"]["stt"]]
    for _ in answers[1:]:
        now[0] += 61
        rows.append(settings.capability_health(env)["stt"])
    return rows, asked


REDIRECT = {"ok": False, "kind": "redirected", "reason": "the address redirects"}
NO_ANSWER = {"ok": False, "kind": "unreachable", "reason": "timed out"}
REFUSED = {"ok": False, "kind": "unauthorized", "reason": "the key was refused"}
PASSED = {"ok": True}


def test_a_dropped_connection_does_not_lift_a_redirect(tmp_path, monkeypatch):
    rows, asked = redirected_probe(tmp_path, monkeypatch, REDIRECT, NO_ANSWER, NO_ANSWER, PASSED, PASSED)
    assert [r["state"] for r in rows] == [MISCONFIGURED] * 3 + [CONFIGURED] * 2
    assert [r["probe"].get("kind") for r in rows] == ["redirected"] * 3 + [None] * 2
    assert asked == ["audio"] * 4 + ["models"]


def test_another_fault_after_a_redirect_is_named_and_audio_still_has_to_pass(tmp_path, monkeypatch):
    rows, asked = redirected_probe(tmp_path, monkeypatch, REDIRECT, REFUSED, NO_ANSWER, PASSED)
    assert [r["probe"].get("kind") for r in rows] == ["redirected", "unauthorized", "redirected", None]
    assert asked == ["audio"] * 4


@pytest.mark.parametrize("mode", ["models", ""])
def test_a_redirect_is_checked_again_within_a_minute_whatever_the_declared_interval(tmp_path, monkeypatch, mode):
    rows, asked = redirected_probe(tmp_path, monkeypatch, REDIRECT, PASSED, mode=mode, ttl=3600)
    assert rows[-1]["state"] == CONFIGURED and len(asked) == 2


def test_a_required_setting_whose_former_value_meant_the_default_is_missing(tmp_path, caplog):
    settings = check(tmp_path, {"service": "example", "keys": [
        {"key": "A", "class": "required-explicit", "description": "opens", "type": "address", "former_values": ["off"]}]})
    with pytest.raises(ConfigError, match=r"took for a default there no longer is: A \(opens\)") as refused:
        settings.preflight({"A": "off"})
    assert "not set" not in str(refused.value) and "'off'" not in str(refused.value)
    assert "still means" not in caplog.text
    with pytest.raises(ConfigError, match=r"not set: A \(opens\)"):
        settings.preflight({})


@pytest.mark.parametrize("listed", [[""], {"": "true"}, {" ": None}])
def test_an_empty_former_value_is_a_bug_since_empty_is_unset(tmp_path, listed):
    with pytest.raises(ConfigError, match="'A' lists an empty former value"):
        former(tmp_path, "boolean", listed)


@pytest.mark.parametrize("listed", [[1], "off", {"1": False}, {"1": 5}, 7])
def test_a_former_value_that_is_not_text_is_a_bug_that_names_the_setting(tmp_path, listed):
    with pytest.raises(ConfigError, match="'A' .*former value"):
        former(tmp_path, "boolean", listed)


def worded(tmp_path, words=("keep", "drop"), **more):
    path = tmp_path / "config.v1.json"
    path.write_text(json.dumps({"service": "example", "keys": [
        {"key": "MODE", "class": "defaulted", "default": "keep", "description": "x", **more}]}))
    return SettingsCheck(path, words={"MODE": words})


@pytest.mark.parametrize("value", ["keep", "DROP", " Drop ", ""])
def test_a_setting_with_a_list_of_words_takes_them_in_any_letter_case(tmp_path, value):
    worded(tmp_path).preflight({"MODE": value})


def test_another_word_stops_the_start_and_the_message_names_the_words_and_not_the_value(tmp_path):
    with pytest.raises(ConfigError, match="MODE must be one of keep, drop") as refused:
        worded(tmp_path).preflight({"MODE": "forget"})
    assert "forget" not in str(refused.value)


@pytest.mark.parametrize("words", [[], ["Keep"], [""]])
def test_words_that_no_value_can_be_are_a_bug(tmp_path, words):
    with pytest.raises(ConfigError, match="'MODE' .*words"):
        worded(tmp_path, words=words)


def test_words_for_a_setting_that_is_not_declared_are_a_bug(tmp_path):
    with pytest.raises(ConfigError, match="'MODEL' is not declared"):
        SettingsCheck(_empty(tmp_path), words={"MODEL": ["keep"]})


def _empty(tmp_path):
    path = tmp_path / "config.v1.json"
    path.write_text(json.dumps({"service": "example", "keys": []}))
    return path


def test_a_model_list_refresh_does_not_lift_a_fault_that_audio_found(tmp_path, monkeypatch):
    declaration = json.loads(json.dumps(DECLARATION))
    probe = declaration["capabilities"]["stt"]["probe"]
    probe["ttl_s"] = 900
    probe["http"]["model_refresh"] = {"mode_key": "MODE", "model_key": "MODEL"}
    settings = check(tmp_path, declaration)
    env = {**SET, "STT_URL": "http://a.example", "STT_KEY": "k", "MODE": "models"}
    now, asked = [1000.0], []
    monkeypatch.setattr("vexa_shared.settings_check.check.time.monotonic", lambda: now[0])

    def answer(spec, _env):          # the token reads the model list but cannot pay for audio
        models = "discover_model" in spec["http"]
        asked.append("models" if models else "audio")
        return dict(PASSED) if models else {"ok": False, "kind": "exhausted", "reason": "cannot pay"}
    monkeypatch.setattr("vexa_shared.settings_check.check.run_probe", answer)
    rows = [settings.preflight(env)["capabilities"]["stt"]]
    for _ in range(3):
        now[0] += 61
        rows.append(settings.capability_health(env)["stt"])
    assert [r["state"] for r in rows] == [MISCONFIGURED] * 4
    assert "models" not in asked



def model_list_service(tmp_path, monkeypatch, answers):
    """A service in model-list mode whose list and audio answer ``answers["models"]`` and ``answers["audio"]``,
    and a function that moves its clock by ``seconds`` and gives the row."""
    declaration = json.loads(json.dumps(DECLARATION))
    probe = declaration["capabilities"]["stt"]["probe"]
    probe["ttl_s"] = 900
    probe["http"]["model_refresh"] = {"mode_key": "MODE", "model_key": "MODEL"}
    settings = check(tmp_path, declaration)
    env = {**SET, "STT_URL": "http://a.example", "STT_KEY": "k", "MODE": "models"}
    now, asked = [1000.0], []
    monkeypatch.setattr("vexa_shared.settings_check.check.time.monotonic", lambda: now[0])

    def answer(spec, _env):
        kind = "models" if "discover_model" in spec["http"] else "audio"
        asked.append(kind)
        return dict(answers[kind])
    monkeypatch.setattr("vexa_shared.settings_check.check.run_probe", answer)
    first = settings.preflight(env)["capabilities"]["stt"]

    def later(seconds):
        now[0] += seconds
        return settings.capability_health(env)["stt"]
    return first, later, asked


def test_a_model_list_that_refuses_a_key_that_transcribes_refuses_nothing(tmp_path, monkeypatch):
    first, later, asked = model_list_service(tmp_path, monkeypatch, {"models": REFUSED, "audio": PASSED})
    rows = [first] + [later(61) for _ in range(3)]
    assert [r["state"] for r in rows] == [CONFIGURED] * 4
    # the list's refusal is settled by audio once; audio at the declared interval stands for the list after it
    assert asked == ["audio", "models", "audio"]
    assert later(900)["state"] == CONFIGURED and asked[-1] == "audio"


def test_a_key_revoked_after_the_start_refuses_starts_when_the_model_list_refuses_it(tmp_path, monkeypatch):
    answers = {"models": PASSED, "audio": PASSED}
    first, later, asked = model_list_service(tmp_path, monkeypatch, answers)
    assert first["state"] == CONFIGURED and later(61)["state"] == CONFIGURED
    answers.update(models=REFUSED, audio=REFUSED)           # the key is revoked
    row = later(61)
    assert (row["state"], row["probe"]["kind"]) == (MISCONFIGURED, "unauthorized")
    assert asked[-2:] == ["models", "audio"]
