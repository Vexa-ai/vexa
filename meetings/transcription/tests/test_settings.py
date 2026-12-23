"""The start: what stops it, and the app it makes."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from vexa_transcription import __main__ as start
from vexa_transcription.settings import ConfigError, read_settings


@pytest.mark.parametrize("env", [{}, {"API_TOKEN": ""}, {"API_TOKEN": "  "}])
def test_without_a_token_the_service_does_not_start(env):
    with pytest.raises(ConfigError, match=r"^transcription is misconfigured and refuses to boot .* API_TOKEN "):
        start.production_app(env)


def test_a_placeholder_is_no_token_and_is_not_repeated():
    with pytest.raises(ConfigError, match="API_TOKEN") as refused:
        read_settings({"API_TOKEN": "changeme"})
    assert "changeme" not in str(refused.value)


def test_the_served_app_asks_for_the_token_of_its_environment():
    client = TestClient(start.production_app({"API_TOKEN": " example-token ", "DEVICE": "cpu"}))
    ask = {"files": {"file": ("a.wav", b"", "audio/wav")}, "data": {"model": "m"}}
    assert client.post("/v1/audio/transcriptions", **ask).status_code == 401
    # Let in, and then refused for the empty file.
    assert client.post("/v1/audio/transcriptions", headers={"X-API-Key": "example-token"}, **ask).status_code == 400
    assert client.get("/health").status_code == 503
