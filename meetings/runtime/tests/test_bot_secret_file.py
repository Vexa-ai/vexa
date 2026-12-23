"""RUNTIME_BOT_SECRET_FILE: one operator file, read-only, in a meeting bot's container and no other."""
import pytest

import _profiles
from vexa_runtime.profiles import deployment as profiles
from test_docker_create import TARGET, FakeResp, _backend, _create_payload

MOUNT = {"Type": "bind", "Source": "/etc/vexa/bot-secret", "Target": "/run/secrets/vexa-bot", "ReadOnly": True}

ZOOM = {"VEXA_BOT_CONFIG": '{"platform": "zoom"}'}


def test_a_missing_file_is_named_by_its_setting_not_its_path(monkeypatch):
    monkeypatch.setenv("BROWSER_IMAGE", "bot:1")
    monkeypatch.setenv("RUNTIME_BOT_SECRET_FILE", MOUNT["Source"])
    backend, _ = _backend({("GET", "/images/"): FakeResp(200), ("DELETE", "/containers/"): FakeResp(404),
                           ("POST", "/containers/create"): FakeResp(
        400, text=f"invalid mount config: bind source path does not exist: {MOUNT['Source']}")})
    with pytest.raises(RuntimeError) as failed:
        backend.start("mtg-1-abcdef12", profiles.default_registry().get("meeting-bot").runnable, ZOOM)
    assert MOUNT["Source"] not in str(failed.value) and "<RUNTIME_BOT_SECRET_FILE>" in str(failed.value)


def test_unset_leaves_the_bot_container_as_it_is(monkeypatch):
    monkeypatch.delenv("RUNTIME_BOT_SECRET_FILE", raising=False)
    bot = _create_payload(monkeypatch, _profiles.bot("bot:1"), "mtg-1-abcdef12")
    assert "Mounts" not in bot["HostConfig"] and "Binds" not in bot["HostConfig"]


def test_the_file_reaches_the_meeting_bot_only(monkeypatch):
    monkeypatch.setenv("BROWSER_IMAGE", "bot:1")
    monkeypatch.setenv("SIGNED_IN_BROWSER_IMAGE", "bot:2")
    monkeypatch.setenv("RUNTIME_BOT_SECRET_FILE", MOUNT["Source"])
    reg = profiles.default_registry()
    bot = _create_payload(monkeypatch, reg.get("meeting-bot").runnable, "mtg-1-abcdef12", ZOOM)
    assert bot["HostConfig"]["Mounts"] == [MOUNT]
    # The path is the container's business; neither it nor a value rides the environment.
    assert not any("secret" in item.lower() for item in bot["Env"])
    for other in ({"VEXA_BOT_CONFIG": '{"platform": "teams"}'}, {"VEXA_BOT_CONFIG": "not json"}, {}):
        assert "Mounts" not in _create_payload(monkeypatch, reg.get("meeting-bot").runnable, "mtg-2-abcdef12", other)["HostConfig"]
    signed = _create_payload(monkeypatch, reg.get(profiles.SIGNED_IN_PROFILE).runnable, "mtg-1-abcdef13", ZOOM)
    assert "Mounts" not in signed["HostConfig"]
    worker = _create_payload(monkeypatch, _profiles.worker(TARGET), "agent-foo-chat")
    assert MOUNT not in worker["HostConfig"].get("Mounts", [])


@pytest.mark.parametrize("path", ["bot-secret", "/etc/a:/etc/b"])
def test_a_path_the_daemon_could_not_bind_is_refused_at_boot(monkeypatch, path):
    monkeypatch.setenv("RUNTIME_BOT_SECRET_FILE", path)
    with pytest.raises(ValueError, match="RUNTIME_BOT_SECRET_FILE"):
        profiles.default_registry()
