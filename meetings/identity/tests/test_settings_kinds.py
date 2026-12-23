"""What each setting may hold: a wrong value stops the start and is named, never printed; and a word that
an earlier release did not read as "yes" switches nothing on."""
from __future__ import annotations

import logging

import pytest

from vexa_identity.bot_limits import limits
from vexa_identity.bot_limits.capture_signal import capture_signal_default
from vexa_identity.declared_settings import settings
from vexa_identity.person.photo import doors as photo_doors
from vexa_identity.person.photo import storage
from vexa_identity.signin import admission
from vexa_identity.validation.doors import bot_limits_off
from vexa_shared.settings_check import ConfigError
from vexa_shared.settings_check.values import BOOLEANS

REQUIRED = {"INTERNAL_API_SECRET": "a-real-secret", "DB_PASSWORD": "a-real-db-password"}
ENTRIES = {entry["key"]: entry for entry in settings.declaration["keys"]}
TYPED = {key: entry["type"] for key, entry in ENTRIES.items() if "type" in entry}
WORDS = sorted({form for word in BOOLEANS for form in (word, word.capitalize(), word.upper(), word[:1] + word[1:].upper())})


@pytest.mark.parametrize("key", sorted(TYPED))
def test_a_value_of_the_wrong_kind_stops_the_start_by_name_and_is_not_printed(key, caplog):
    wrong = "zz-not-a-value-zz"
    with caplog.at_level(logging.DEBUG), pytest.raises(ConfigError) as refused:
        settings.preflight({**REQUIRED, key: wrong})
    assert key in str(refused.value)
    assert wrong not in str(refused.value) and wrong not in caplog.text


def test_every_mistake_is_named_at_once():
    with pytest.raises(ConfigError) as refused:
        settings.preflight({**REQUIRED, "PORT": "eighty", "DB_PORT": "70000", "MEETING_API_URL": "meeting-api:8080"})
    for key in ("PORT", "DB_PORT", "MEETING_API_URL"):
        assert key in str(refused.value)
    assert "70000" not in str(refused.value) and "meeting-api:8080" not in str(refused.value)


def test_a_wrong_number_is_named_by_the_service_itself(monkeypatch):
    """The settings are checked before any of them is read, also those of the first database connect."""
    from vexa_identity.__main__ import build_production_app

    for key, value in REQUIRED.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("DB_CONNECT_MAX_ATTEMPTS", "zz-many")
    with pytest.raises(ConfigError) as refused:
        build_production_app()
    assert "DB_CONNECT_MAX_ATTEMPTS" in str(refused.value) and "zz-many" not in str(refused.value)


def test_the_capture_default_is_refused_without_its_value():
    with pytest.raises(ValueError) as refused:
        capture_signal_default("zz-perhaps")
    assert "VEXA_CAPTURE_SIGNAL_DEFAULT" in str(refused.value) and "zz-perhaps" not in str(refused.value)


@pytest.mark.parametrize("word", WORDS)
def test_each_switch_means_what_it_meant_in_the_earlier_releases(word, monkeypatch):
    """One line per switch: how it is read, and what the declaration makes of the same word."""
    low = word.lower()
    settings.preflight({**REQUIRED, "MINIO_SECURE": word, "VEXA_BOT_LIMITS": word, "VEXA_PERSON_GRAVATAR": word,
                        "VEXA_SIGNIN_INVITES_ADMIT": word, "VEXA_BOT_ADMISSION_QUEUE": word})

    monkeypatch.delenv("S3_ENDPOINT", raising=False)
    monkeypatch.setenv("MINIO_ENDPOINT", "storage:9000")
    monkeypatch.setenv("MINIO_SECURE", word)
    assert storage._endpoint().startswith("https://") is (low == "true") is settings.boolean("MINIO_SECURE", False)

    monkeypatch.setenv("VEXA_BOT_LIMITS", word)
    assert bot_limits_off() is (word == "off")
    if low != "off":        # "OFF" is no "off" to the service, and the limits stay on
        assert settings.boolean("VEXA_BOT_LIMITS", False) is True

    on = low not in ("0", "false", "off", "no")
    monkeypatch.setenv("VEXA_SIGNIN_INVITES_ADMIT", word)
    assert admission.invites_admit() is on is settings.boolean("VEXA_SIGNIN_INVITES_ADMIT", True)
    monkeypatch.setenv("VEXA_PERSON_GRAVATAR", word)
    assert photo_doors.gravatar_enabled() is on is settings.boolean("VEXA_PERSON_GRAVATAR", True)

    monkeypatch.setenv("VEXA_BOT_ADMISSION_QUEUE", word)
    assert (limits.env_half()[0].get("queue") == "on") is (low == "on") is settings.boolean(
        "VEXA_BOT_ADMISSION_QUEUE", False)


@pytest.mark.parametrize("key, word", [
    ("MINIO_SECURE", "1"), ("MINIO_SECURE", "yes"), ("MINIO_SECURE", "On"), ("VEXA_BOT_ADMISSION_QUEUE", "true"),
    ("VEXA_BOT_LIMITS", "FALSE"), ("VEXA_SIGNIN_INVITES_ADMIT", "N")])
def test_a_word_that_keeps_its_old_meaning_is_named_in_the_log(key, word, caplog):
    settings.preflight({**REQUIRED, key: word})
    assert f"{key} holds a value only earlier releases accepted" in caplog.text


@pytest.mark.parametrize("key, word", [("MINIO_SECURE", "true"), ("VEXA_BOT_LIMITS", "off"), ("VEXA_BOT_LIMITS", "on"),
                                       ("VEXA_BOT_ADMISSION_QUEUE", "on"), ("VEXA_SIGNIN_INVITES_ADMIT", "0")])
def test_the_documented_words_warn_of_nothing(key, word, caplog):
    settings.preflight({**REQUIRED, key: word})
    assert "earlier releases" not in caplog.text


@pytest.mark.parametrize("field", sorted(limits._NUMBERS))
def test_the_declared_range_is_the_one_the_admission_settings_are_read_with(field):
    _, low, high = limits._NUMBERS[field]
    entry = ENTRIES[limits.ENV_PREFIX + field.upper()]
    assert (entry["minimum"], entry["maximum"]) == (low, high)


def test_a_zero_for_an_admission_number_leaves_it_unset_as_before(monkeypatch):
    monkeypatch.setenv("VEXA_BOT_ADMISSION_FLOOR", "0")
    settings.preflight({**REQUIRED, "VEXA_BOT_ADMISSION_FLOOR": "0"})
    assert "floor" not in limits.env_half()[0]
