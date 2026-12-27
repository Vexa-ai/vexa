"""The name of a bot whose owner chose none: the deployment's, and a chosen one always wins."""
import pytest

from vexa_identity.person import settings
from vexa_identity.person.calendars import connections_from_data
from vexa_identity.person.default_bot_name import DEFAULT_BOT_NAME_ENV, default_bot_name

NAME = "Notetaker, please admit"


@pytest.mark.parametrize("value, name", [(None, "Vexa"), ("", "Vexa"), ("  ", "Vexa"), (NAME, NAME), ("x" * 120, "x" * 100)])
def test_the_deployments_name(monkeypatch, value, name):
    if value is None:
        monkeypatch.delenv(DEFAULT_BOT_NAME_ENV, raising=False)
    else:
        monkeypatch.setenv(DEFAULT_BOT_NAME_ENV, value)
    assert default_bot_name() == name


def test_it_reaches_the_settings_and_the_calendars_and_never_replaces_a_choice(monkeypatch):
    monkeypatch.setenv(DEFAULT_BOT_NAME_ENV, NAME)
    chosen = {"calendar_bot_name": "Ada's notes", "calendar_ics_url": "https://calendar.example/a.ics"}
    unchosen = {"calendar_ics_url": "https://calendar.example/a.ics"}
    assert settings.read(unchosen)["bot_name"] == NAME
    assert settings.read(chosen)["bot_name"] == "Ada's notes"
    assert connections_from_data(unchosen, 1)[0]["bot_name"] == NAME
    assert connections_from_data(chosen, 1)[0]["bot_name"] == "Ada's notes"
