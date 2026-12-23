"""config.v1 — the runtime's declaration, capability tri-states (scheduler · bot_spawn), the
credentials-FILE probe of the preflight, and the ADDITIVE /health capability rows next to the existing
checks.

All offline: file probes run against tmp_path; env-level tri-state tests pass explicit env dicts.
"""
from __future__ import annotations

import json
import os

import pytest
from fastapi.testclient import TestClient

from vexa_shared.settings_check import CONFIGURED, MISCONFIGURED, NOT_CONFIGURED, SettingsCheck

from vexa_runtime import Runtime
from vexa_runtime.service import declared_settings as cp
from vexa_runtime.app import create_app

from _caller import KEYS, caller_client


@pytest.fixture(autouse=True)
def _fresh_probe_cache():
    cp.check.forget_probes()
    yield
    cp.check.forget_probes()


def _file_probe(spec, env, tmp_path):
    """The answer of the credentials-file check for a capability that is one such file."""
    declared = json.loads(json.dumps(cp.declaration))
    declared["keys"].append({"key": "HOST_CREDENTIALS", "class": "capability",
                             "capability": "credentials", "description": "a file on the host"})
    declared["capabilities"]["credentials"] = {"description": "a credentials file", "mode": "any",
                                               "probe": {"kind": "file", "ttl_s": 60, "file": spec}}
    path = tmp_path / "declaration.json"
    path.write_text(json.dumps(declared))
    return SettingsCheck(path).capability_health(env)["credentials"]["probe"]


def test_declaration_loads_and_is_internally_consistent():
    decl = cp.declaration
    assert decl["service"] == "runtime"
    caps = decl["capabilities"]
    assert set(caps) == {"scheduler", "bot_spawn", "nextcloud_talk"}
    # the runtime's one required-explicit key is its caller credential; everything else boots on
    # defaults and capabilities gate features
    assert [k["key"] for k in decl["keys"] if k["class"] == "required-explicit"] == [
        "RUNTIME_API_TOKEN", "RUNTIME_CALLBACK_SECRET"]


def test_capability_tri_states():
    assert cp.check.capability_states({})["scheduler"] == NOT_CONFIGURED
    assert cp.check.capability_states({"REDIS_URL": "redis://r"})["scheduler"] == CONFIGURED
    assert cp.check.capability_states({"BROWSER_IMAGE": "vexaai/vexa-bot:v012"})["bot_spawn"] == CONFIGURED
    assert cp.check.capability_states({})["bot_spawn"] == NOT_CONFIGURED


# ── the credentials-file probe (incident: SET path, absent host file) ────────────────────────────


def test_the_runtime_declares_no_api_key():
    """The runtime reads and forwards no model API key and no model route."""
    declared = {k["key"] for k in cp.declaration["keys"]}
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN", "OPENAI_API_KEY",
                 "CODEX_API_KEY", "VEXA_LLM_API_KEY", "ANTHROPIC_BASE_URL", "VEXA_LLM_BASE_URL"):
        assert name not in declared, name


def test_file_probe_uses_the_mirror_mount_fallback(tmp_path):
    # in compose the runtime cannot see the DOCKER-HOST path itself — it checks the mirror mount
    mirror = tmp_path / "host-claude-credentials"
    mirror.write_text(json.dumps({"claudeAiOauth": {"accessToken": "tok"}}))
    result = _file_probe({"path_key": "HOST_CREDENTIALS", "fallback_paths": [str(mirror)]},
                            {"HOST_CREDENTIALS": "/home/user/.cli/credentials.json"}, tmp_path)
    assert result["ok"] is True and result["path"] == str(mirror)




# ── /health rows (ADDITIVE next to the existing checks) ──────────────────────────────────────────


def test_health_carries_capability_rows_additively(monkeypatch):
    for k in ("REDIS_URL", "BROWSER_IMAGE"):
        monkeypatch.delenv(k, raising=False)
    app = create_app(Runtime(profiles={"test": ["sleep", "30"]}), **KEYS)
    r = TestClient(app).get("/health")
    assert r.status_code == 200
    body = r.json()
    # the pre-existing consumers' keys are untouched
    assert body["status"] == "ok"
    assert body["checks"]["backend"] is True and body["checks"]["store"] is True
    # the additive config.v1 rows; unconfigured capabilities NEVER degrade status (feature ≠ process)
    caps = body["capabilities"]
    assert caps["scheduler"]["state"] == NOT_CONFIGURED
    assert caps["bot_spawn"]["state"] == NOT_CONFIGURED
    assert set(caps) == {"scheduler", "bot_spawn", "nextcloud_talk"}


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads through any mode")
def test_file_probe_does_not_fail_a_file_the_runtime_may_not_read(tmp_path):
    """The Compose runtime runs as uid 10001 and the host keeps ~/.claude to its
    owner: a permission error is not the missing-file signature. The probe says it could not look,
    and neither crashes nor marks the capability misconfigured."""
    d = tmp_path / "host-claude"
    d.mkdir()
    (d / ".credentials.json").write_text(json.dumps({"claudeAiOauth": {"accessToken": "tok"}}))
    d.chmod(0)
    try:
        spec = {"path_key": "HOST_CREDENTIALS",
                "fallback_paths": [str(d / ".credentials.json")]}
        out = _file_probe(spec, {"HOST_CREDENTIALS": "/home/user/.cli/credentials.json"}, tmp_path)
    finally:
        d.chmod(0o700)
    assert out["ok"] is True and "permission denied" in out["unverified"], out


def test_a_setting_of_the_wrong_kind_stops_the_start_and_its_value_is_not_shown():
    env = {"RUNTIME_API_TOKEN": "t" * 40, "RUNTIME_CALLBACK_SECRET": "s" * 40, "PORT": "a-pasted-key",
           "RUNTIME_BOT_CPU": "a-pasted-key", "RUNTIME_K8S_BOT_PACKING_WEIGHT": "101"}
    with pytest.raises(cp.ConfigError) as refused:
        cp.preflight(env)
    said = str(refused.value)
    for fault in ("PORT must be a whole number", "RUNTIME_BOT_CPU must be a number",
                  "RUNTIME_K8S_BOT_PACKING_WEIGHT must be 100 or less"):
        assert fault in said
    assert "a-pasted-key" not in said


@pytest.mark.parametrize("key", ["RUNTIME_STOP_GRACE_SEC", "RUNTIME_RECLAIM_CONFIRM_SEC"])
def test_a_wait_that_cannot_be_read_stops_the_start(key):
    with pytest.raises(cp.ConfigError, match=f"{key} must be a number"):
        cp.preflight({"RUNTIME_API_TOKEN": "t" * 40, "RUNTIME_CALLBACK_SECRET": "s" * 40, key: "thirty"})


def test_an_unlimited_reclaim_wait_still_means_the_longest_one(monkeypatch):
    from vexa_runtime.backends.docker.backend import _reclaim_confirm_sec
    monkeypatch.setenv("RUNTIME_RECLAIM_CONFIRM_SEC", "inf")
    assert _reclaim_confirm_sec() == 120.0


@pytest.mark.parametrize("word,adopts", [("", True), ("true", True), ("1", True), ("n", True), ("N", True), ("false", False),
                                         ("False", False), ("0", False), ("no", False), ("NO", False), ("off", False)])
def test_the_adoption_switch_keeps_the_meaning_of_every_word(monkeypatch, word, adopts):
    from vexa_runtime.backends.k8s.backend import adopt_unlabelled
    monkeypatch.setenv("RUNTIME_K8S_ADOPT_UNLABELLED", word)
    assert adopt_unlabelled() is adopts


@pytest.mark.parametrize("word,broad", [("", False), ("false", False), ("true", True), ("TRUE", True)])
def test_the_broad_tolerations_switch_takes_only_true_and_false(word, broad):
    from vexa_runtime.backends.k8s import placement_settings
    assert placement_settings.broad_tolerations_allowed({placement_settings.ALLOW_BROAD_TOLERATIONS: word}) is broad


@pytest.mark.parametrize("word", ["1", "yes", "on"])
def test_no_other_word_opens_the_system_nodes(word):
    from vexa_runtime.backends.k8s import placement_settings
    with pytest.raises(ValueError, match="must be true or false"):
        placement_settings.broad_tolerations_allowed({placement_settings.ALLOW_BROAD_TOLERATIONS: word})
