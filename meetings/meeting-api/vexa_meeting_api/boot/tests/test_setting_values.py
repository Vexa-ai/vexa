"""A setting's value: one that cannot be read stops the start, and the words of an earlier release keep
the meaning they had there. The code that reads a switch and the check at the start agree on every word."""
from __future__ import annotations

import pytest

from vexa_meeting_api.bots import transcription_language
from vexa_meeting_api.bots.spawn import admission, booking, room_memory
from vexa_meeting_api.bots.spawn.invocation import resource_class
from vexa_meeting_api.bots.voice import bots_have_a_voice
from vexa_meeting_api.boot.settings import check_max_active, check_respawn_delays
from vexa_meeting_api.machinery.infra.declared_settings import ConfigError, declaration, preflight, settings
from vexa_meeting_api.machinery.infra.env_flags import env_flag
from vexa_meeting_api.meeting.calls.limits import CallLimits
from vexa_meeting_api.outputs.recordings.storage_choice import _minio_endpoint_url

REQUIRED = {k["key"]: f"a-value-of-its-own-for-{k['key'].lower()}-0123456789"
            for k in declaration["keys"] if k["class"] == "required-explicit"}
TYPED = {k["key"]: k for k in declaration["keys"] if "type" in k}
SWITCHES = sorted(k for k, entry in TYPED.items() if entry["type"] == "boolean")

ON, OFF = True, False
#: Every spelling of yes, as each switch read it before the settings were checked at the start.
LOWER_CASE_TRUE_ONLY = {"true": ON, "True": ON, "TRUE": ON, "1": OFF, "yes": OFF, "YES": OFF, "y": OFF,
                        "on": OFF, "ON": OFF, "false": OFF, "0": OFF, "no": OFF, "n": OFF, "off": OFF}
TRUE_OR_1 = {**LOWER_CASE_TRUE_ONLY, "1": ON}
ON_TRUE_OR_1 = {**TRUE_OR_1, "on": ON, "ON": ON}
ALL_BUT_Y = {**ON_TRUE_OR_1, "yes": ON, "YES": ON}
FORMER = {
    "MINIO_SECURE": LOWER_CASE_TRUE_ONLY,
    "VEXA_BOT_RESOURCES_BY_PLATFORM": TRUE_OR_1,
    "VEXA_BOT_LIMITS_REQUIRED": ON_TRUE_OR_1,
    "VEXA_BOT_BOOKING": ON_TRUE_OR_1,
    "VEXA_SYSTEM_WEBHOOK_ALLOW_PRIVATE_HTTP": ALL_BUT_Y,
    "AUTO_JOIN_ALLOW_UNCAPPED": ALL_BUT_Y,
    "BOT_AUTHENTICATED": ALL_BUT_Y,
    "RECONCILE_END_OLD_UNSTARTED": ALL_BUT_Y,
    "VEXA_LANGUAGE_HISTORY_TIER": ALL_BUT_Y,
    "VEXA_MEET_ROOM_ROUTING": ALL_BUT_Y,
    "CALL_TRANSCRIPTION_SWITCHABLE": ALL_BUT_Y,
    "CALL_TRANSCRIBE_SHARED_SCREEN": ALL_BUT_Y,
    # on by default, and an unknown word kept the default
    "TRANSCRIBE_ENABLED": {**ALL_BUT_Y, "y": ON, "n": ON},
    "RECORDING_ENABLED": {**ALL_BUT_Y, "y": ON, "n": ON},
    "MEETING_API_FTS_BOOT_INDEX": {**ALL_BUT_Y, "y": ON, "n": ON},
}
#: The switches whose reader has words of its own, as the code reads each.
READERS = {
    "MINIO_SECURE": lambda: _minio_endpoint_url().startswith("https://"),
    "VEXA_BOT_RESOURCES_BY_PLATFORM": lambda: resource_class("zoom") == "zoom",
    "VEXA_BOT_LIMITS_REQUIRED": admission.limits_required,
    "VEXA_BOT_BOOKING": booking.enabled,
    "VEXA_LANGUAGE_HISTORY_TIER": transcription_language.history_tier_enabled,
    "VEXA_MEET_ROOM_ROUTING": room_memory.routing_on,
    "CALL_TRANSCRIPTION_SWITCHABLE": lambda: CallLimits.from_env().transcription_switchable,
    "CALL_TRANSCRIBE_SHARED_SCREEN": lambda: CallLimits.from_env().screen_share_audio,
    "CALL_OWN_SERVERS": lambda: CallLimits.from_env().own_servers,
}
ON_BY_DEFAULT = {"TRANSCRIBE_ENABLED", "RECORDING_ENABLED", "MEETING_API_FTS_BOOT_INDEX",
                 "CALL_TRANSCRIBE_SHARED_SCREEN"}
#: Switches no earlier release had.
NEW = {"VEXA_TRANSCRIPTION_OUTCOME_PARTIAL", "VEXA_RETRY_UNASKED_STOP", "VEXA_LIVE_FULL_DRAFTS",
       "VEXA_CHECK_SAVED_STT", "VEXA_PARTICIPANT_AUDIO", "VEXA_BOT_VOICE", "CALL_OWN_SERVERS", "VEXA_ZOOM_LEAVE_OUT",
       "READ_LOG_ENABLED", "READ_LOG_STRICT", "WEBHOOK_WAITING_BY_DEFAULT"}
WRONG = {"boolean": "perhaps-planted", "integer": "planted-3.5", "number": "planted-2m",
         "word": "planted", "address": "planted.example.test:8080"}


@pytest.mark.parametrize("key", sorted(TYPED))
def test_a_value_that_cannot_be_read_stops_the_start(key):
    with pytest.raises(ConfigError) as refused:
        preflight({**REQUIRED, key: WRONG[TYPED[key]["type"]]})
    assert key in str(refused.value) and "planted" not in str(refused.value)


def test_every_wrong_value_is_named_at_once():
    with pytest.raises(ConfigError) as refused:
        preflight({**REQUIRED, **{key: WRONG[entry["type"]] for key, entry in TYPED.items()}})
    assert not [key for key in TYPED if key not in str(refused.value)]


@pytest.mark.parametrize("key", sorted(TYPED))
def test_an_empty_value_is_the_default(key):
    preflight({**REQUIRED, key: ""})


def test_every_switch_says_what_its_words_meant():
    assert set(SWITCHES) == set(FORMER) | NEW


@pytest.mark.parametrize("key,word,meant", [(k, w, m) for k, words in FORMER.items() for w, m in words.items()])
def test_a_switch_keeps_the_meaning_each_word_had(key, word, meant, monkeypatch):
    preflight({**REQUIRED, key: word})
    monkeypatch.setenv(key, word)
    assert settings.boolean(key, key in ON_BY_DEFAULT) is meant
    read = READERS.get(key, lambda: env_flag(key, key in ON_BY_DEFAULT))
    assert read() is meant


@pytest.mark.parametrize("word,meant", [("y", ON), ("yes", ON), ("True", ON), ("n", OFF), ("off", OFF), ("", OFF)])
def test_the_voice_is_on_for_every_word_the_start_accepts_as_yes(word, meant, monkeypatch):
    preflight({**REQUIRED, "VEXA_BOT_VOICE": word})
    monkeypatch.setenv("VEXA_BOT_VOICE", word)
    assert bots_have_a_voice() is meant


@pytest.mark.parametrize("key", ["VEXA_LOBBY_BUDGET_S", "VEXA_MEET_RESPAWN_PODS", "STOP_RECONCILE_MAX_S",
                                 "VEXA_BOT_ADMISSION_QUEUE_MAX_PER_ACCOUNT", "CALENDAR_MAX_ICS_BYTES",
                                 "BOT_MAX_ACTIVE_MS", "VEXA_BOT_ACCOUNT_MAX_MEETINGS"])
def test_a_zero_that_meant_the_default_still_does(key):
    env = {**REQUIRED, key: "0"}
    preflight(env)
    read = settings.number if TYPED[key]["type"] == "number" else settings.integer
    assert read(key, 77, env) == 77


def test_a_pool_without_a_limit_is_still_accepted():
    preflight({**REQUIRED, "DB_POOL_SIZE": "0", "DB_MAX_OVERFLOW": "-1"})


def test_a_required_key_has_no_word_for_its_default():
    assert not [k["key"] for k in declaration["keys"] if k["class"] == "required-explicit" and "former_values" in k]


@pytest.mark.parametrize("value", ["2h", "planted", "-5", "2147483647"])
def test_a_longest_time_no_bot_can_keep_stops_the_start(value):
    with pytest.raises(ConfigError, match="BOT_MAX_ACTIVE_MS must be"):
        preflight({**REQUIRED, "BOT_MAX_ACTIVE_MS": value})


def test_a_longest_time_the_bot_cannot_read_stops_the_start():
    check_max_active({"BOT_MAX_ACTIVE_MS": "14400000"})
    with pytest.raises(ConfigError, match="BOT_MAX_ACTIVE_MS must be a number, without underscores"):
        check_max_active({"BOT_MAX_ACTIVE_MS": "14_400_000"})


@pytest.mark.parametrize("value", ["10,x", "inf", "30;60", "30,301", "-1", "30,"])
def test_waits_between_joins_that_cannot_be_read_stop_the_start(value):
    with pytest.raises(ConfigError, match="VEXA_MEET_RESPAWN_DELAYS_S must be") as refused:
        check_respawn_delays({"VEXA_MEET_RESPAWN_DELAYS_S": value})
    assert value not in str(refused.value).replace("from 0 to 300", "")


@pytest.mark.parametrize("value", ["", " ", "30,60", "0", "7.5, 300"])
def test_waits_between_joins_that_can_be_read_start(value):
    check_respawn_delays({"VEXA_MEET_RESPAWN_DELAYS_S": value})
