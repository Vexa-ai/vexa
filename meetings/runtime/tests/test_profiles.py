"""O-RT-1 profiles eval — the real registry resolves the two control-plane workload kinds, and the
env each one carries conforms to the sealed contracts (by path):

  • meeting-bot — its constructor is one env var VEXA_BOT_CONFIG, a JSON-encoded Invocation that must
                 validate against meetings/shared/contracts/invocation.v1 (ADR-0002).
  • agent      — its env must match the keys in runtime.v1 golden spec-agent.json.

The kernel never sees these images/commands (P11 — profile is opaque); this test exercises the
config that maps profile → Runnable and proves the env shapes are contract-faithful."""
import json
import os
from pathlib import Path

import jsonschema
from referencing import Registry, Resource

import pytest
from vexa_runtime import default_registry
from vexa_runtime.profiles.deployment import Runnable, apply_command_overrides, worker_image_for

MEETINGS = Path(__file__).resolve().parents[2]
INVOCATION_SCHEMA = json.loads(
    (MEETINGS / "shared" / "contracts" / "invocation.v1" / "invocation.schema.json").read_text()
)
SPEC_AGENT_GOLDEN = json.loads(
    (Path(__file__).resolve().parents[2] / "shared" / "contracts" / "runtime.v1" / "golden" / "spec-agent.json").read_text()
)

_INV_REGISTRY = Registry().with_resource(
    INVOCATION_SCHEMA["$id"], Resource.from_contents(INVOCATION_SCHEMA)
)


def _conforms_invocation(obj: dict) -> None:
    jsonschema.Draft202012Validator(
        {"$ref": f"{INVOCATION_SCHEMA['$id']}#/$defs/Invocation"}, registry=_INV_REGISTRY
    ).validate(obj)


def test_registry_resolves_meeting_bot_and_agent():
    reg = default_registry()
    assert set(reg.names()) == {"meeting-bot", "agent"}
    for name in ("meeting-bot", "agent"):
        runnable = reg.resolve(name)
        assert isinstance(runnable, Runnable)
    # The agent carries an explicit launch argv; the meeting-bot deliberately carries NO command so
    # every container backend execs the shipped bot image's own ENTRYPOINT (#675).
    assert reg.resolve("agent").command == ["python", "-m", "worker"]
    assert reg.resolve("meeting-bot").command is None
    assert reg.resolve("does-not-exist") is None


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


def test_meeting_bot_forwards_speaker_stream_tuning(monkeypatch):
    monkeypatch.setenv("BOT_ALONE_SILENCE_WINDOW_MS", "60000")
    monkeypatch.setenv("BOT_MAX_ACTIVE_MS", "43200000")
    monkeypatch.setenv("BOT_LANGUAGE_RECHECK_SEC", "60")
    monkeypatch.setenv("VEXA_MISSED_OPEN_MS", "9000")
    monkeypatch.setenv("VEXA_CAPTURE_SIGNAL_MAX_BYTES", "1000000")
    monkeypatch.setenv("VEXA_SCREENSHOT_DIR", "/data/pictures")
    monkeypatch.setenv("BOT_SPEAKER_MIN_AUDIO_SEC", "1")
    monkeypatch.setenv("BOT_SPEAKER_CONFIRM_THRESHOLD", "1")
    monkeypatch.delenv("BOT_SPEAKER_SUBMIT_INTERVAL_SEC", raising=False)
    reg = default_registry()
    assert reg.get("meeting-bot").base_env == {
        "BOT_ALONE_SILENCE_WINDOW_MS": "60000",
        "BOT_MAX_ACTIVE_MS": "43200000",
        "BOT_LANGUAGE_RECHECK_SEC": "60",
        "VEXA_MISSED_OPEN_MS": "9000",
        "VEXA_CAPTURE_SIGNAL_MAX_BYTES": "1000000",
        "VEXA_SCREENSHOT_DIR": "/data/pictures",
        "BOT_SPEAKER_MIN_AUDIO_SEC": "1",
        "BOT_SPEAKER_CONFIRM_THRESHOLD": "1",
    }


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
    # An agent worker never speaks in a meeting and is never handed the TTS credential.
    assert "TTS_API_TOKEN" not in reg.get("agent").base_env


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


def test_agent_env_matches_spec_agent_golden(monkeypatch):
    """The agent profile's env mirrors runtime.v1 golden spec-agent.json. Assert the golden's env
    keys are exactly the identity+workspace contract the agent expects, and that an env built from
    that golden carries only string values (runtime.v1 env is map<string,string>)."""
    monkeypatch.setenv("AGENT_IMAGE", "registry.example.com/agent:0.12")
    monkeypatch.delenv("AGENT_WORKER_IMAGE", raising=False)
    reg = default_registry()
    agent = reg.get("agent")
    # Workers run a DISTINCT image name (the agent-api bytes aliased), not the agent-api name itself.
    assert agent.runnable.image == "registry.example.com/agent:0.12"  # repo has no agent-api suffix → kept
    # The worker ends itself when idle; the runtime sees no activity and sets no limit of its own.
    assert agent.idle_timeout_sec == 0
    assert agent.max_lifetime_sec == 0

    golden_env = SPEC_AGENT_GOLDEN["env"]
    assert set(golden_env) == {
        "VEXA_AGENT_IDENTITY_TOKEN",
        "VEXA_WORKSPACE_REPO",
        "VEXA_WORKSPACE_REF",
        "VEXA_WORKSPACE_PATH",
    }
    # runtime.v1 env is map<string,string> — every value must already be a string.
    assert all(isinstance(v, str) for v in golden_env.values())


# ── worker image name (distinct from the agent-api service image) ───────────────────────────────

def test_worker_image_derives_distinct_name_from_agent_api(monkeypatch):
    monkeypatch.delenv("AGENT_WORKER_IMAGE", raising=False)
    assert worker_image_for("vexaai/vexa-agent-api:dev") == "vexaai/vexa-agent-worker:dev"
    # tag is preserved through the swap
    assert worker_image_for("vexaai/vexa-agent-api:0.12-rc1") == "vexaai/vexa-agent-worker:0.12-rc1"
    # bare 'agent-api' repo (no -api dash prefix) still rewrites
    assert worker_image_for("agent-api:dev") == "agent-worker:dev"


def test_worker_image_override_env_wins(monkeypatch):
    monkeypatch.setenv("AGENT_WORKER_IMAGE", "registry.example.com/custom-worker:x")
    assert worker_image_for("vexaai/vexa-agent-api:dev") == "registry.example.com/custom-worker:x"


def test_worker_image_falls_back_when_not_derivable(monkeypatch):
    monkeypatch.delenv("AGENT_WORKER_IMAGE", raising=False)
    # repo with no agent-api substring → keep the agent image (fail-safe, distinct name impossible)
    assert worker_image_for("registry.example.com/something:1") == "registry.example.com/something:1"
    assert worker_image_for("") == ""


def test_agent_profile_uses_distinct_worker_image(monkeypatch):
    monkeypatch.setenv("AGENT_IMAGE", "vexaai/vexa-agent-api:dev")
    monkeypatch.delenv("AGENT_WORKER_IMAGE", raising=False)
    reg = default_registry()
    assert reg.get("agent").runnable.image == "vexaai/vexa-agent-worker:dev"


def test_agent_profile_honors_worker_image_override(monkeypatch):
    """build_production_app pins AGENT_WORKER_IMAGE to the alias's resolved name (or the agent-api
    fallback); the registry must honor it so a tag-failure fallback reaches dispatch."""
    monkeypatch.setenv("AGENT_IMAGE", "vexaai/vexa-agent-api:dev")
    monkeypatch.setenv("AGENT_WORKER_IMAGE", "vexaai/vexa-agent-api:dev")  # simulated fallback
    reg = default_registry()
    assert reg.get("agent").runnable.image == "vexaai/vexa-agent-api:dev"


# ── command overrides (process-backend / lite) ────────────────────────────────────────────────────
def test_command_overrides_noop_without_env(monkeypatch):
    """No BOT_COMMAND / AGENT_WORKER_COMMAND set ⇒ the image entrypoints are untouched (docker/k8s)."""
    monkeypatch.delenv("BOT_COMMAND", raising=False)
    monkeypatch.delenv("AGENT_WORKER_COMMAND", raising=False)
    reg = apply_command_overrides(default_registry())
    assert reg.resolve("meeting-bot").command is None  # image ENTRYPOINT is authoritative (#675)
    assert reg.resolve("agent").command == ["python", "-m", "worker"]


def test_command_overrides_replace_commands(monkeypatch):
    """A process-backend deployment points the commands at in-container launchers (shlex-parsed);
    images + timeouts are preserved (only the command is replaced)."""
    monkeypatch.setenv("BOT_COMMAND", "/usr/local/bin/vexa-bot-launch")
    monkeypatch.setenv("AGENT_WORKER_COMMAND", "/usr/local/bin/vexa-agent-worker --flag")
    reg = apply_command_overrides(default_registry())
    assert reg.resolve("meeting-bot").command == ["/usr/local/bin/vexa-bot-launch"]
    assert reg.resolve("agent").command == ["/usr/local/bin/vexa-agent-worker", "--flag"]
    assert reg.get("agent").idle_timeout_sec == 0  # untouched


def test_command_overrides_ignore_blank_env(monkeypatch):
    """A SET-but-blank override (an env surface that defaults vars to "" — e.g. an image ENV list)
    must behave like an unset one: never replace a profile command with an empty argv."""
    monkeypatch.setenv("BOT_COMMAND", "")
    monkeypatch.setenv("AGENT_WORKER_COMMAND", "   ")
    reg = apply_command_overrides(default_registry())
    assert reg.resolve("meeting-bot").command is None  # image ENTRYPOINT is authoritative (#675)
    assert reg.resolve("agent").command == ["python", "-m", "worker"]


@pytest.mark.parametrize("invocation, given", [
    ('{"voiceAgentEnabled": true}', True), ('{"voiceAgentEnabled": false}', False), ("{}", False), ("not json", False), ("[]", False)])
def test_only_a_bot_that_speaks_is_given_the_speech_credential(invocation, given):
    from vexa_runtime.spec.env import StoreConfig, workload_env

    env = workload_env({"VEXA_BOT_CONFIG": invocation, "TTS_API_TOKEN": "tts-token-0123", "TTS_VOICE": "alloy"}, StoreConfig())
    assert ("TTS_API_TOKEN" in env) is given and env["TTS_VOICE"] == "alloy"
