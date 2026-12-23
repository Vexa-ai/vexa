"""What stops a start, what only lowers a capability, and what a live check says."""
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import pytest

from vexa_shared.settings_check import (CONFIGURED, MISCONFIGURED, NOT_CONFIGURED, ConfigError, SettingsCheck,
                                        probe_url)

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
            self.send_response(server.status)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    server.status, server.asked = 200, []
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


@pytest.mark.parametrize("status, kind", [(401, "unauthorized"), (402, "exhausted"), (404, "invalid_endpoint")])
def test_a_refused_live_check_lowers_the_capability(tmp_path, endpoint, status, kind):
    endpoint.status = status
    settings = check(tmp_path)
    env = {**SET, "STT_URL": endpoint.url, "STT_KEY": "k"}
    row = settings.preflight(env)["capabilities"]["stt"]
    assert (row["state"], row["probe"]["kind"]) == (MISCONFIGURED, kind)
    assert settings.capability_state("stt", env) == CONFIGURED
    assert settings.cached_probe_verdict("stt")["kind"] == kind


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
