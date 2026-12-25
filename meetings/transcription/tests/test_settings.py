"""The start: what stops it, and the app it makes."""
from __future__ import annotations

import logging

import pytest
from fastapi.testclient import TestClient

from conftest import settings_of
from vexa_transcription import __main__ as start
from vexa_transcription import settings as settings_file
from vexa_transcription.settings import ConfigError, DecodingSettings, LoadSettings, ModelSettings, read_settings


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


def test_every_value_that_cannot_be_read_is_named_at_once():
    with pytest.raises(ConfigError) as refused:
        settings_of(BEAM_SIZE="five", VAD_FILTER="ja", TRANSCRIPTION_TIMEOUT_S="2m", CPU_THREADS="1.5",
                    REPETITION_PENALTY="nan")
    said = str(refused.value)
    assert said.startswith("transcription is misconfigured and refuses to boot — ")
    for fault in ("BEAM_SIZE must be a whole number", "VAD_FILTER must be true or false",
                  "TRANSCRIPTION_TIMEOUT_S must be a number", "CPU_THREADS must be a whole number",
                  "REPETITION_PENALTY must be a number"):
        assert fault in said
    for value in ("five", "ja", "2m", "1.5", "nan"):
        assert value not in said.replace("must be a number", "")


def test_every_number_and_switch_is_checked_at_the_start():
    """A setting without a declared type is not checked, so each one the service reads as a number or a
    switch has to have one."""
    typed = {key["key"] for key in settings_file.check.declaration["keys"] if "type" in key}
    for name in typed:
        with pytest.raises(ConfigError, match=name):
            settings_of(**{name: "no such value"})
    text = {key["key"] for key in settings_file.check.declaration["keys"]} - typed
    assert text == {"API_TOKEN", "MODEL_SIZE", "DEVICE", "COMPUTE_TYPE", "WORKER_ID", "LOG_LEVEL", "VEXA_ENV"}


def test_an_empty_setting_means_its_default():
    names = [key["key"] for key in settings_file.check.declaration["keys"] 
             if key["key"] != "API_TOKEN" and key.get("type") != "boolean"]
    assert settings_of(**dict.fromkeys(names, " ")) == settings_of()


SWITCHES = {"WARMUP": lambda s: s.model.warm_up, "VAD_FILTER": lambda s: s.decoding.vad_filter,
            "CONDITION_ON_PREVIOUS_TEXT": lambda s: s.decoding.condition_on_previous_text,
            "USE_TEMPERATURE_FALLBACK": lambda s: s.decoding.temperature_fallback,
            "FAIL_FAST_WHEN_BUSY": lambda s: s.load.fail_fast}


@pytest.mark.parametrize("name", SWITCHES)
@pytest.mark.parametrize("word,value", [("", False), (" ", False), ("0", False), ("false", False), ("no", False),
                                        ("1", True), ("true", True), ("YES", True), ("y", True), ("on", True)])
def test_a_switch_reads_each_word_as_the_release_before(name, word, value):
    assert SWITCHES[name](settings_of(**{name: word})) is value


def test_every_switch_is_in_the_comparison():
    assert set(SWITCHES) == {key["key"] for key in settings_file.check.declaration["keys"]
                             if key.get("type") == "boolean"}


def test_the_defaults_are_those_of_a_service_nobody_tuned():
    settings = settings_of()
    assert settings.model == ModelSettings()
    assert settings.decoding == DecodingSettings()
    assert settings.load == LoadSettings(max_active=20)
    assert settings.public_docs is True


@pytest.mark.parametrize("word,value", [("1", True), ("Yes", True), (" on ", True), ("0", False), ("off", False),
                                        ("FALSE", False)])
def test_the_words_for_true_and_false(word, value):
    assert settings_of(VAD_FILTER=word).decoding.vad_filter is value


def test_inf_still_means_no_limit():
    settings = settings_of(VAD_MAX_SPEECH_DURATION_S="inf", TRANSCRIPTION_TIMEOUT_S="inf")
    assert settings.decoding.vad_max_speech_s == settings.load.time_limit_s == float("inf")


@pytest.mark.parametrize("worker", ["2", "gpu-50%"])
def test_every_log_line_names_the_worker(worker):
    line = logging.Formatter(start.log_format(worker)).format(
        logging.LogRecord("vexa_transcription.app", logging.INFO, "", 0, "Received transcription request", (), None))
    assert line.endswith(f" - INFO - Worker {worker} - Received transcription request")


@pytest.mark.parametrize("name", ["MAX_ACTIVE_REQUESTS", "MAX_CONCURRENT_TRANSCRIPTIONS", "MAX_QUEUE_SIZE",
                                  "TRANSCRIPTION_TIMEOUT_S"])
def test_a_load_setting_of_zero_stops_the_start(name):
    """With any of them at 0 the worker refuses every request while its /health says it is well."""
    with pytest.raises(ConfigError, match=f"{name} must be 1 or more"):
        settings_of(**{name: "0"})
    settings_of(**{name: "1"})


@pytest.mark.parametrize("set_to,level,uvicorn_level", [
    ("debug", logging.DEBUG, "debug"), (" WARNING ", logging.WARNING, "warning"), ("trace", logging.DEBUG, "trace"),
    ("", logging.INFO, "info"), (None, logging.INFO, "info"),
])
def test_log_level_reaches_the_service_and_uvicorn(monkeypatch, set_to, level, uvicorn_level):
    import uvicorn

    seen = {}
    if set_to is None:
        monkeypatch.delenv("LOG_LEVEL", raising=False)
    else:
        monkeypatch.setenv("LOG_LEVEL", set_to)
    monkeypatch.setattr(start, "production_app", lambda: "app")
    monkeypatch.setattr(start.logging, "basicConfig", lambda **kw: seen.update(basic=kw["level"]))
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: seen.update(uvicorn=kw["log_level"]))
    start.main()
    basic = seen["basic"]
    assert (basic if isinstance(basic, int) else logging.getLevelName(basic)) == level
    assert seen["uvicorn"] == uvicorn_level


def test_a_log_level_it_does_not_know_is_named_at_the_start(monkeypatch):
    import uvicorn

    monkeypatch.setenv("LOG_LEVEL", "verbose")
    monkeypatch.setattr(start, "production_app", lambda: "app")
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: None)
    with pytest.raises(ConfigError, match="LOG_LEVEL must be one of critical, error, warning, info, debug, trace"):
        start.main()
