"""VEXA_BOT_FAILURE_LOGS reaches every meeting bot from the runtime environment, and only when set."""
from vexa_runtime.profiles.deployment import default_registry


def test_forwarded_to_meeting_bots_when_set(monkeypatch):
    monkeypatch.setenv("VEXA_BOT_FAILURE_LOGS", "true")
    assert default_registry().get("meeting-bot").base_env["VEXA_BOT_FAILURE_LOGS"] == "true"


def test_absent_when_unset(monkeypatch):
    monkeypatch.delenv("VEXA_BOT_FAILURE_LOGS", raising=False)
    assert "VEXA_BOT_FAILURE_LOGS" not in default_registry().get("meeting-bot").base_env
