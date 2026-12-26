"""What a setting may hold: a wrong value stops the start and is not repeated; one that 0.14 read in its own way
still means what it meant there."""
import importlib

import pytest

from vexa_gateway import declared_settings
from vexa_gateway.admission.address_guard import _env_bool, build_guard_config
from vexa_gateway.admission.ratelimit import rate_limiter_from_env
from vexa_gateway.declared_settings import env_truthy
from vexa_gateway.service_door.app import door_port

REQUIRED = {"INTERNAL_API_SECRET": "a-real-secret",
            "VEXA_GATEWAY_IDENTITY_SIGNING_KEY_FILE": "/run/vexa-identity/signing/key.pem"}
KEYS = {entry["key"]: entry for entry in declared_settings.declaration["keys"]}
SWITCHES = sorted(key for key, entry in KEYS.items() if entry.get("type") == "boolean")

#: The settings in which "on" gives something up: a limit, a check on who is asking, or strictness.
OPENS_A_DOOR = ["GATEWAY_RATE_LIMIT_DISABLED", "GUARD_BLOCK_CLOUD_PROVIDERS_STRICT", "GUARD_TRUST_X_FORWARDED_PROTO"]


def start(**env):
    declared_settings.preflight({**REQUIRED, **env})


@pytest.mark.parametrize("key, wrong", [
    ("ADMIN_API_URL", "wrong-host-7:8001"), ("MEETING_API_URL", "ftp://wrong-host-7"), ("MCP_URL", "wrong-7"),
    ("ACCOUNT_API_URL", "wrong-7"), ("FLOWS_API_URL", "wrong-7"),
    ("PORT", "98765"), ("PORT", "wrong-7"), ("VEXA_GATEWAY_SERVICE_DOOR_PORT", "98765"),
    ("GUARD_RATE_LIMIT_RPM", "98765x"), ("GUARD_RATE_LIMIT_WINDOW", "-98765"),
    ("GUARD_AUTO_BAN_THRESHOLD", "-98765"), ("GUARD_AUTO_BAN_DURATION", "98.765"),
    ("GATEWAY_RATE_LIMIT_BURST", "-98765"), ("GATEWAY_RATE_LIMIT_RPS", "98765x"),
    ("WS_REAUTH_INTERVAL_SEC", "98765"), *((key, "wrong-7") for key in SWITCHES)])
def test_a_wrong_value_stops_the_start_and_is_named_without_being_shown(key, wrong):
    with pytest.raises(declared_settings.ConfigError) as error:
        start(**{key: wrong})
    assert key in str(error.value) and wrong not in str(error.value)


def test_every_number_switch_and_address_has_a_kind():
    """A setting whose default is a number, a yes or no, or an address is checked at the start."""
    untyped = [key for key, entry in KEYS.items() if not entry.get("type")
               and (entry.get("default", "").replace(".", "", 1).isdigit()
                    or entry.get("default") in ("true", "false") or entry.get("default", "").startswith("http"))]
    assert untyped == []


@pytest.mark.parametrize("key", SWITCHES)
def test_a_switch_means_what_it_meant_in_0_14(key, monkeypatch, caplog):
    """0.14 took 1, true, yes and on, in any case, as on, and every other word as off. The check at the start and
    the gateway agree on each word that a start allows, so no word switches a setting on that left it off."""
    on = ["1", "true", "TRUE", "True", "yes", "YES", "on", "On"]
    off = ["0", "false", "FALSE", "no", "NO", "off", "n"]
    former = [spelling for word in KEYS[key]["former_values"] for spelling in (word, word.upper())]
    assert {"y", "Y", "enabled", "T"} <= {*former}
    for word in on + off + former:
        caplog.clear()
        start(**{key: word})
        meant = declared_settings.boolean(key, False, {key: word})
        assert meant is env_truthy(word) is (word in on), word
        assert (key in caplog.text) is (word in former), word
        monkeypatch.setenv(key, word)
        assert _env_bool(key, True) is meant


@pytest.mark.parametrize("key", ["GUARD_ENABLED", "GUARD_ENABLE_REDIS"])
def test_an_empty_switch_that_is_on_by_default_stays_off(key, monkeypatch):
    monkeypatch.setenv(key, "")
    assert _env_bool(key, True) is False


@pytest.mark.parametrize("word", ["y", "Y", "t", "enabled", "Enable", "disabled", "none"])
@pytest.mark.parametrize("key", OPENS_A_DOOR)
def test_a_word_that_was_off_opens_no_door(key, word, monkeypatch):
    assert declared_settings.boolean(key, False, {key: word}) is False
    monkeypatch.setenv(key, word)
    assert rate_limiter_from_env() is not None
    assert build_guard_config().trust_x_forwarded_proto is False
    assert _env_bool("GUARD_BLOCK_CLOUD_PROVIDERS_STRICT", False) is False


@pytest.mark.parametrize("key, field, word, meant", [
    ("GUARD_RATE_LIMIT_RPM", "rate_limit", "unlimited", 600), ("GUARD_RATE_LIMIT_RPM", "rate_limit", "off", 600),
    ("GUARD_RATE_LIMIT_WINDOW", "rate_limit_window", "none", 60), ("GUARD_RATE_LIMIT_WINDOW", "rate_limit_window", "0", 0),
    ("GUARD_AUTO_BAN_THRESHOLD", "auto_ban_threshold", "off", 10), ("GUARD_AUTO_BAN_THRESHOLD", "auto_ban_threshold", "0", 10),
    ("GUARD_AUTO_BAN_DURATION", "auto_ban_duration", "no", 3600), ("GUARD_AUTO_BAN_DURATION", "auto_ban_duration", "0", 3600)])
def test_a_former_number_of_the_guard_keeps_its_meaning_and_warns(key, field, word, meant, monkeypatch, caplog):
    start(**{key: word})
    assert key in caplog.text
    monkeypatch.setenv(key, word)
    assert getattr(build_guard_config(), field) == meant


@pytest.mark.parametrize("rpm", ["0", "-5"])
def test_zero_or_less_still_turns_the_per_address_limit_off(rpm, monkeypatch):
    start(GUARD_RATE_LIMIT_RPM=rpm)
    monkeypatch.setenv("GUARD_RATE_LIMIT_RPM", rpm)
    assert build_guard_config().enable_rate_limiting is False


def test_the_door_keeps_its_own_port_for_a_word_and_for_nothing():
    for env in ({}, {"VEXA_GATEWAY_SERVICE_DOOR_PORT": ""}, {"VEXA_GATEWAY_SERVICE_DOOR_PORT": "off"}):
        start(**env)
        assert door_port(env) == 8002
    assert door_port({"VEXA_GATEWAY_SERVICE_DOOR_PORT": "9100"}) == 9100


def test_an_unlimited_budget_for_one_user_is_still_accepted():
    env = {"GATEWAY_RATE_LIMIT_BURST": "inf", "GATEWAY_RATE_LIMIT_RPS": "0"}
    start(**env)
    limiter = rate_limiter_from_env(lambda key, default="": env.get(key, default))
    assert all(limiter.allow("7") for _ in range(1000))


def test_an_unreadable_interval_is_named_without_being_shown(monkeypatch):
    import vexa_gateway.forward.multiplex as multiplex
    monkeypatch.setenv("WS_REAUTH_INTERVAL_SEC", "wrong-7")
    try:
        with pytest.raises(ValueError, match="WS_REAUTH_INTERVAL_SEC") as error:
            importlib.reload(multiplex)
        assert "wrong-7" not in str(error.value)
    finally:
        monkeypatch.delenv("WS_REAUTH_INTERVAL_SEC")
        importlib.reload(multiplex)
