"""The ``bot_limits`` object on ``/internal/users/{id}/bot-context``.

With nothing set, ``bot_limits`` states the account's cap as it is today and admission ``off``, so a
meeting-api that reads it behaves exactly as one that reads ``max_concurrent``. Admission settings
come from the environment only; nothing stored is read and no settings door writes them.
"""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from vexa_identity.signin import admin_account
from vexa_identity.bot_limits import limits as bot_admission
from vexa_identity.deployment_settings.settings import SETTINGS

FIELDS = ("mode", "queue", "floor", "peak_factor", "peak_window_days", "booking_min_lead_s",
          "max_booked_per_slot", "bookings_per_hour")


def _user(cap=5, email="ada@example.com", data=None):
    return SimpleNamespace(max_concurrent_bots=cap, email=email, data=data or {})


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for field in FIELDS:
        monkeypatch.delenv(bot_admission.ENV_PREFIX + field.upper(), raising=False)


def _env(monkeypatch, **fields):
    for field, value in fields.items():
        monkeypatch.setenv(bot_admission.ENV_PREFIX + field.upper(), value)


def test_nothing_set_is_todays_cap_and_admission_off():
    assert bot_admission.resolve(_user(cap=5)) == {
        "version": 1, "max_concurrent_bots": 5, "admission": {"mode": "off"}}
    assert bot_admission.resolve(_user(cap=0)) == {
        "version": 1, "max_concurrent_bots": 0, "admission": {"mode": "off"}}


def test_the_admin_account_launches_no_bot(monkeypatch):
    monkeypatch.setattr(admin_account, "is_admin_account", lambda email, data: True)
    assert bot_admission.resolve(_user(cap=50))["max_concurrent_bots"] == admin_account.MAX_CONCURRENT_BOTS


def test_environment_settings_pass_through_typed(monkeypatch):
    _env(monkeypatch, mode="shadow", queue="on", floor="3", peak_factor="1.5", peak_window_days="30",
         booking_min_lead_s="600", max_booked_per_slot="20", bookings_per_hour="60")
    assert bot_admission.resolve(_user())["admission"] == {
        "mode": "shadow", "queue": "on", "floor": 3, "peak_factor": 1.5, "peak_window_days": 30,
        "booking_min_lead_s": 600, "max_booked_per_slot": 20, "bookings_per_hour": 60}


def test_mode_off_in_the_environment_is_off(monkeypatch):
    _env(monkeypatch, mode="off", queue="on", peak_factor="2")
    assert bot_admission.resolve(_user())["admission"]["mode"] == "off"


def test_unreadable_environment_values_are_left_out(monkeypatch):
    _env(monkeypatch, mode="maybe", queue="yes", floor="0", peak_factor="abc", peak_window_days="1.5",
         booking_min_lead_s="-1")
    assert bot_admission.resolve(_user())["admission"] == {"mode": "off"}
    valid, problems = bot_admission.env_half()
    assert valid == {} and len(problems) == 6


def test_only_a_mode_that_is_no_mode_is_a_problem_at_the_start(monkeypatch):
    for word in ("", "off", "shadow", "on", " ON "):
        _env(monkeypatch, mode=word)
        assert bot_admission.boot_problems() == []
    _env(monkeypatch, mode="zz-shadwo")
    (problem,) = bot_admission.boot_problems()
    assert problem == "VEXA_BOT_ADMISSION_MODE must be one of off, shadow, on"


def test_stored_user_data_is_never_read(monkeypatch):
    user = _user(data={"bot_admission": {"mode": "on"}, "bot_limits": {"admission": {"mode": "on"}}})
    assert bot_admission.resolve(user)["admission"] == {"mode": "off"}


def test_there_is_no_settings_door_for_admission():
    assert "bot_admission" not in SETTINGS


@pytest.mark.parametrize("field,raw,cleaned", [
    ("mode", " ON ", "on"),
    ("queue", "off", "off"),
    ("floor", "3", "3"),
    ("peak_factor", "1.50", "1.5"),
    ("booking_min_lead_s", "600", "600"),
])
def test_clean_accepts(field, raw, cleaned):
    assert bot_admission.clean_setting({field: raw}) == {field: cleaned}


@pytest.mark.parametrize("field,raw", [
    ("mode", "always"),
    ("queue", "maybe"),
    ("floor", "0"),
    ("floor", "2.5"),
    ("peak_factor", "0.5"),
    ("peak_factor", "nan"),
    ("peak_window_days", "1000"),
    ("booking_min_lead_s", "-5"),
])
def test_clean_refuses(field, raw):
    with pytest.raises(HTTPException):
        bot_admission.clean_setting({field: raw})
