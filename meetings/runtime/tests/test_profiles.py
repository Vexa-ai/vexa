"""Profiles eval — the real registry resolves the control-plane workload kinds, and the
env each one carries conforms to the sealed contracts (by path):

  • meeting-bot — its constructor is one env var VEXA_BOT_CONFIG, a JSON-encoded Invocation that must
                 validate against meetings/shared/contracts/invocation.v1.

The kernel never sees these images/commands (a profile is opaque); this test exercises the
config that maps profile → Runnable and proves the env shapes are contract-faithful."""
import json
import os
from pathlib import Path

import jsonschema
from referencing import Registry, Resource

import pytest
from vexa_runtime import default_registry
from vexa_runtime.profiles.runnable import Runnable
from vexa_runtime.profiles.deployment import apply_command_overrides

MEETINGS = Path(__file__).resolve().parents[2]
INVOCATION_SCHEMA = json.loads(
    (MEETINGS / "shared" / "contracts" / "invocation.v1" / "invocation.schema.json").read_text()
)

_INV_REGISTRY = Registry().with_resource(
    INVOCATION_SCHEMA["$id"], Resource.from_contents(INVOCATION_SCHEMA)
)


def _conforms_invocation(obj: dict) -> None:
    jsonschema.Draft202012Validator(
        {"$ref": f"{INVOCATION_SCHEMA['$id']}#/$defs/Invocation"}, registry=_INV_REGISTRY
    ).validate(obj)


def test_registry_resolves_the_meeting_bot():
    reg = default_registry()
    assert set(reg.names()) == {"meeting-bot", "nextcloud-talk-bot", "discord-bot"}
    for name in ("meeting-bot", "discord-bot"):
        assert isinstance(reg.resolve(name), Runnable)
    # The meeting-bot deliberately carries NO command so
    # every container backend execs the shipped bot image's own ENTRYPOINT (#675).
    assert reg.resolve("meeting-bot").command is None
    # discord-bot (#875) is a plain Python entrypoint — no externally-built image
    # ENTRYPOINT to lean on — so it carries an explicit launch argv too.
    assert reg.resolve("discord-bot").command == ["python", "-m", "discord_bot"]
    assert reg.resolve("does-not-exist") is None


def test_every_bot_profile_is_swept_when_it_has_ended(monkeypatch):
    monkeypatch.setenv("SIGNED_IN_BROWSER_IMAGE", "signed-in:1")
    from vexa_runtime.profiles.deployment import MEETING_BOT_PROFILES
    assert set(MEETING_BOT_PROFILES) == set(default_registry().names())


def test_meeting_bot_uses_browser_image_from_env(monkeypatch):
    monkeypatch.setenv("BROWSER_IMAGE", "registry.example.com/vexa-bot:0.12")
    reg = default_registry()
    assert reg.resolve("meeting-bot").image == "registry.example.com/vexa-bot:0.12"
    # Lifetime is managed externally (idle_timeout 0 ⇒ enforcement skips it).
    assert reg.get("meeting-bot").idle_timeout_sec == 0


def test_meeting_bot_forwards_the_transcription_hints_only_when_set(monkeypatch):
    names = ("BOT_STT_HOTWORDS", "BOT_STT_PROMPT")
    for name in names:
        monkeypatch.delenv(name, raising=False)
    assert not set(names) & set(default_registry().get("meeting-bot").base_env)
    monkeypatch.setenv("BOT_STT_HOTWORDS", "Robin, review queue")
    monkeypatch.setenv("BOT_STT_PROMPT", "A meeting about the project.")
    base_env = default_registry().get("meeting-bot").base_env
    assert [base_env[name] for name in names] == ["Robin, review queue", "A meeting about the project."]


def test_meeting_bot_is_given_the_stop_grace_the_runtime_kills_it_after(monkeypatch):
    monkeypatch.delenv("RUNTIME_STOP_GRACE_SEC", raising=False)
    assert "RUNTIME_STOP_GRACE_SEC" not in default_registry().get("meeting-bot").base_env
    monkeypatch.setenv("RUNTIME_STOP_GRACE_SEC", "20")
    assert default_registry().get("meeting-bot").base_env["RUNTIME_STOP_GRACE_SEC"] == "20"


def test_discord_bot_uses_discord_bot_image_from_env(monkeypatch):
    monkeypatch.setenv("DISCORD_BOT_IMAGE", "registry.example.com/vexa-discord-bot:0.12")
    reg = default_registry()
    assert reg.resolve("discord-bot").image == "registry.example.com/vexa-discord-bot:0.12"
    # Lifetime is managed externally by meeting-api (leave / stop), exactly like meeting-bot.
    assert reg.get("discord-bot").idle_timeout_sec == 0


def test_discord_bot_image_defaults_empty_when_env_unset(monkeypatch):
    monkeypatch.delenv("DISCORD_BOT_IMAGE", raising=False)
    reg = default_registry()
    # No `:latest` fallback — a missing image surfaces as "" the backend rejects (fail-visible).
    assert reg.resolve("discord-bot").image == ""


def test_discord_bot_forwards_token_into_base_env(monkeypatch):
    monkeypatch.setenv("DISCORD_TOKEN", "test-discord-token")
    reg = default_registry()
    assert reg.get("discord-bot").base_env == {"DISCORD_TOKEN": "test-discord-token"}


def test_discord_bot_is_given_the_speech_timeout(monkeypatch):
    monkeypatch.setenv("BOT_STT_TIMEOUT_SEC", "180")
    reg = default_registry()
    assert reg.get("discord-bot").base_env.get("BOT_STT_TIMEOUT_SEC") == "180"


def test_discord_bot_base_env_empty_when_token_unset(monkeypatch):
    monkeypatch.delenv("DISCORD_TOKEN", raising=False)
    reg = default_registry()
    assert reg.get("discord-bot").base_env == {}


def test_only_the_discord_bot_holds_the_discord_token(monkeypatch):
    """The token enters every server the bot was added to: no other workload may carry it."""
    monkeypatch.setenv("DISCORD_TOKEN", "test-discord-token")
    reg = default_registry()
    assert [n for n in reg.names() if "test-discord-token" in str(reg.get(n))] == ["discord-bot"]
    bot, discord = reg.resolve("meeting-bot"), reg.resolve("discord-bot")
    assert (discord.labels, discord.run_as_non_root) == (bot.labels, bot.run_as_non_root)
    assert not discord.user_namespaces


def test_meeting_bot_forwards_speaker_stream_tuning(monkeypatch):
    monkeypatch.setenv("BOT_ALONE_SILENCE_WINDOW_MS", "60000")
    monkeypatch.setenv("BOT_NEVER_HEARD_WINDOW_MS", "1200000")
    monkeypatch.setenv("BOT_PEOPLE_STILL_HERE_WINDOW_MS", "3600000")
    monkeypatch.setenv("BOT_MAX_ACTIVE_MS", "43200000")
    monkeypatch.setenv("BOT_LANGUAGE_RECHECK_SEC", "60")
    monkeypatch.setenv("VEXA_MISSED_OPEN_MS", "9000")
    monkeypatch.setenv("VEXA_CAPTURE_SIGNAL_MAX_BYTES", "1000000")
    monkeypatch.setenv("VEXA_CAPTURE_SIGNAL_PART_BYTES", "2000000")
    monkeypatch.setenv("VEXA_SCREENSHOT_DIR", "/data/pictures")
    monkeypatch.setenv("BOT_SPEAKER_MIN_AUDIO_SEC", "1")
    monkeypatch.setenv("BOT_SPEAKER_CONFIRM_THRESHOLD", "1")
    monkeypatch.setenv("VEXA_CSRC_INACTIVE_MS", "1200")
    monkeypatch.setenv("VEXA_TEAMS_SECOND_ENTRY", "off")
    monkeypatch.setenv("BOT_HIDE_AUTOMATION", "false")
    monkeypatch.setenv("RECORD_VIDEO", "true")
    monkeypatch.setenv("VIDEO_HWACCEL", "")
    monkeypatch.setenv("RETAIN_PARTICIPANTS", "true")
    monkeypatch.delenv("BOT_SPEAKER_SUBMIT_INTERVAL_SEC", raising=False)
    reg = default_registry()
    assert reg.get("meeting-bot").base_env == {
        "BOT_ALONE_SILENCE_WINDOW_MS": "60000",
        "BOT_NEVER_HEARD_WINDOW_MS": "1200000",
        "BOT_PEOPLE_STILL_HERE_WINDOW_MS": "3600000",
        "BOT_MAX_ACTIVE_MS": "43200000",
        "BOT_LANGUAGE_RECHECK_SEC": "60",
        "VEXA_MISSED_OPEN_MS": "9000",
        "VEXA_CAPTURE_SIGNAL_MAX_BYTES": "1000000",
        "VEXA_CAPTURE_SIGNAL_PART_BYTES": "2000000",
        "VEXA_SCREENSHOT_DIR": "/data/pictures",
        "BOT_SPEAKER_MIN_AUDIO_SEC": "1",
        "BOT_SPEAKER_CONFIRM_THRESHOLD": "1",
        # the CSRC window override must actually reach the spawned bot's process env —
        # capture-bridge guards the value; the kernel's job is only to carry it
        "VEXA_CSRC_INACTIVE_MS": "1200",
        "VEXA_TEAMS_SECOND_ENTRY": "off",
        "BOT_HIDE_AUTOMATION": "false",
        "RECORD_VIDEO": "true",
        "RETAIN_PARTICIPANTS": "true",
    }


def test_only_the_talk_bot_carries_the_nextcloud_login(monkeypatch):
    monkeypatch.setenv("BOT_ALONE_SILENCE_WINDOW_MS", "30000")
    monkeypatch.setenv("NEXTCLOUD_BOT_USER", "note-taker")
    monkeypatch.setenv("NEXTCLOUD_BOT_PASSWORD", "app-password")
    monkeypatch.setenv("VEXA_NEXTCLOUD_HOSTS", "cloud.example.org")
    reg = default_registry()
    talk = reg.get("nextcloud-talk-bot")
    assert talk.locked_env["NEXTCLOUD_BOT_PASSWORD"] == "app-password"
    assert talk.base_env["BOT_ALONE_SILENCE_WINDOW_MS"] == "30000"
    assert talk.runnable == reg.get("meeting-bot").runnable
    assert not any(k.startswith("NEXTCLOUD_") for k in reg.get("meeting-bot").base_env)


def test_meeting_bot_forwards_the_tts_settings_so_a_voice_bot_can_speak(monkeypatch):
    """#1866 C6: an armed bot synthesises speech with the deployment's OpenAI-compatible TTS. The
    three settings reach every spawned bot when set, and are absent (not empty) when not."""
    for key in ("BOT_ALONE_SILENCE_WINDOW_MS", "BOT_SPEAKER_MIN_AUDIO_SEC", "BOT_SPEAKER_CONFIRM_THRESHOLD"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("TTS_SERVICE_URL", "http://tts:8880")
    monkeypatch.setenv("TTS_API_TOKEN", "tts-token-0123")
    monkeypatch.setenv("TTS_VOICE", "af_bella")
    reg = default_registry()
    assert reg.get("meeting-bot").base_env == {
        "TTS_SERVICE_URL": "http://tts:8880",
        "TTS_API_TOKEN": "tts-token-0123",
        "TTS_VOICE": "af_bella",
    }


def test_meeting_bot_without_tts_settings_carries_none(monkeypatch):
    for key in ("TTS_SERVICE_URL", "TTS_API_TOKEN", "TTS_VOICE"):
        monkeypatch.setenv(key, "  ")
    reg = default_registry()
    assert not {"TTS_SERVICE_URL", "TTS_API_TOKEN", "TTS_VOICE"} & set(reg.get("meeting-bot").base_env)


def test_meeting_bot_env_is_a_valid_invocation():
    """The bot's whole config is delivered as VEXA_BOT_CONFIG — a JSON-encoded Invocation. Build the
    env the control plane would hand the profile and prove the payload conforms to invocation.v1."""
    invocation = {
        "platform": "google_meet",
        "meetingUrl": "https://meet.google.com/xxx-xxxx-xxx",
        "botName": "Vexa",
        "redisUrl": "redis://redis:6379",
        "connectionId": "sess-uid",
        "meetingApiCallbackUrl": "http://meeting-api:8080/runtime/callback",
    }
    env = {"VEXA_BOT_CONFIG": json.dumps(invocation)}

    # The contract-faithful check: the VEXA_BOT_CONFIG payload is a valid Invocation.
    assert "VEXA_BOT_CONFIG" in env
    _conforms_invocation(json.loads(env["VEXA_BOT_CONFIG"]))


def test_meeting_bot_env_rejects_a_bad_invocation():
    bad = {"platform": "skype", "botName": "Vexa"}  # invalid platform, missing required fields
    try:
        _conforms_invocation(bad)
        assert False, "expected invocation.v1 to reject a malformed config"
    except jsonschema.ValidationError:
        pass


# ── command overrides (process-backend / lite) ────────────────────────────────────────────────────
def test_command_overrides_noop_without_env(monkeypatch):
    """No BOT_COMMAND / DISCORD_BOT_COMMAND set ⇒ the image entrypoint (or explicit launch argv) is
    untouched (docker/k8s)."""
    monkeypatch.delenv("BOT_COMMAND", raising=False)
    monkeypatch.delenv("DISCORD_BOT_COMMAND", raising=False)
    reg = apply_command_overrides(default_registry())
    assert reg.resolve("meeting-bot").command is None  # image ENTRYPOINT is authoritative (#675)
    assert reg.resolve("discord-bot").command == ["python", "-m", "discord_bot"]


def test_command_overrides_replace_commands(monkeypatch):
    """A process-backend deployment points the commands at in-container launchers (shlex-parsed);
    images + timeouts are preserved (only the command is replaced)."""
    monkeypatch.setenv("BOT_COMMAND", "/usr/local/bin/vexa-bot-launch --flag")
    monkeypatch.setenv("DISCORD_BOT_COMMAND", "/usr/local/bin/vexa-discord-bot-launch")
    reg = apply_command_overrides(default_registry())
    assert reg.resolve("meeting-bot").command == ["/usr/local/bin/vexa-bot-launch", "--flag"]
    assert reg.resolve("discord-bot").command == ["/usr/local/bin/vexa-discord-bot-launch"]
    assert reg.get("meeting-bot").idle_timeout_sec == 0  # untouched
    assert reg.get("discord-bot").idle_timeout_sec == 0  # untouched


def test_command_overrides_ignore_blank_env(monkeypatch):
    """A SET-but-blank override (an env surface that defaults vars to "" — e.g. an image ENV list)
    must behave like an unset one: never replace a profile command with an empty argv."""
    monkeypatch.setenv("BOT_COMMAND", "")
    monkeypatch.setenv("DISCORD_BOT_COMMAND", "")
    reg = apply_command_overrides(default_registry())
    assert reg.resolve("meeting-bot").command is None  # image ENTRYPOINT is authoritative (#675)
    assert reg.resolve("discord-bot").command == ["python", "-m", "discord_bot"]


@pytest.mark.parametrize("invocation, given", [
    ('{"voiceAgentEnabled": true}', True), ('{"voiceAgentEnabled": false}', False), ("{}", False), ("not json", False), ("[]", False)])
def test_only_a_bot_that_speaks_is_given_the_speech_credential(invocation, given):
    from vexa_runtime.spec.env import StoreConfig, workload_env

    env = workload_env({"VEXA_BOT_CONFIG": invocation, "TTS_API_TOKEN": "tts-token-0123", "TTS_VOICE": "alloy"}, StoreConfig())
    assert ("TTS_API_TOKEN" in env) is given and env["TTS_VOICE"] == "alloy"


def test_meeting_bot_is_given_the_runtimes_stop_grace(monkeypatch):
    """The bot leaves 2 s under the runtime's grace only when it is given it; otherwise it waits 28 s
    while a shorter grace kills it first."""
    monkeypatch.setenv("RUNTIME_STOP_GRACE_SEC", "20")
    assert default_registry().get("meeting-bot").base_env["RUNTIME_STOP_GRACE_SEC"] == "20"
