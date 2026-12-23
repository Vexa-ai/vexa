"""config.v1 (ADR-0026) — the runtime's declaration, capability tri-states (scheduler · bot_spawn ·
agent_spawn · model_inference), the credentials-FILE probe (the 'Model inference failed: Not logged
in' incident: docker bind-mounts a MISSING host path as an empty directory in the worker), and the
ADDITIVE /health capability rows next to the existing checks.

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
    """The answer of the credentials-file check with this service's declaration, its file check replaced."""
    declared = json.loads(json.dumps(cp.declaration))
    declared["capabilities"]["model_inference"]["probe"]["file"] = spec
    path = tmp_path / "declaration.json"
    path.write_text(json.dumps(declared))
    return SettingsCheck(path).capability_health(env)["model_inference"]["probe"]


def test_declaration_loads_and_is_internally_consistent():
    decl = cp.declaration
    assert decl["service"] == "runtime"
    caps = decl["capabilities"]
    assert set(caps) == {"scheduler", "bot_spawn", "nextcloud_talk", "agent_spawn", "model_inference"}
    # model credentials are ALTERNATIVE paths (subscription mount OR an API-style key)
    assert caps["model_inference"]["mode"] == "any"
    assert caps["model_inference"]["probe"]["kind"] == "file"
    # the runtime's one required-explicit key is its caller credential; everything else boots on
    # defaults and capabilities gate features
    assert [k["key"] for k in decl["keys"] if k["class"] == "required-explicit"] == [
        "RUNTIME_API_TOKEN", "RUNTIME_CALLBACK_SECRET"]


def test_capability_tri_states():
    assert cp.check.capability_states({})["scheduler"] == NOT_CONFIGURED
    assert cp.check.capability_states({"REDIS_URL": "redis://r"})["scheduler"] == CONFIGURED
    assert cp.check.capability_states({"BROWSER_IMAGE": "vexaai/vexa-bot:v012"})["bot_spawn"] == CONFIGURED
    assert cp.check.capability_states({})["agent_spawn"] == NOT_CONFIGURED
    # mode=any: any ONE credential path configures model_inference; none ⇒ not_configured
    assert cp.check.capability_states({})["model_inference"] == NOT_CONFIGURED
    # an API key is not the runtime's (H5/W1): agent-api seals it for the model proxy
    assert cp.check.capability_states({"ANTHROPIC_API_KEY": "sk-x"})["model_inference"] == NOT_CONFIGURED
    assert cp.check.capability_states({"HOST_CLAUDE_CREDENTIALS": "/x.json"})["model_inference"] == CONFIGURED


# ── the credentials-file probe (incident: SET path, absent host file) ────────────────────────────


def test_file_probe_ok_on_real_credentials_json(tmp_path):
    creds = tmp_path / "credentials.json"
    creds.write_text(json.dumps({"claudeAiOauth": {"accessToken": "tok"}}))
    env = {"HOST_CLAUDE_CREDENTIALS": str(creds)}
    rows = cp.capability_health(env)
    assert rows["model_inference"]["state"] == CONFIGURED
    assert rows["model_inference"]["probe"]["ok"] is True


def test_file_probe_flags_missing_host_file(tmp_path):
    env = {"HOST_CLAUDE_CREDENTIALS": str(tmp_path / "nope" / "credentials.json")}
    rows = cp.capability_health(env)
    assert rows["model_inference"]["state"] == MISCONFIGURED, (
        "a SET credentials path whose file is absent must show as misconfigured on /health — "
        "otherwise it only surfaces as 'Not logged in' inside a spawned worker"
    )
    assert "not found" in rows["model_inference"]["probe"]["reason"]


def test_file_probe_flags_directory_the_docker_missing_mount_signature(tmp_path):
    # docker bind-mounts a MISSING host path as an empty DIRECTORY — the exact worker failure mode
    mount = tmp_path / "mirror"
    mount.mkdir()
    env = {"HOST_CLAUDE_CREDENTIALS": str(mount)}
    rows = cp.capability_health(env)
    assert rows["model_inference"]["state"] == MISCONFIGURED
    assert "not a regular file" in rows["model_inference"]["probe"]["reason"]


def test_the_runtime_declares_no_api_key():
    """H5/W1: the runtime reads and forwards no model API key and no model route — agent-api seals
    those for the model proxy, and a worker holds only its turn's token. What it may hand a worker is
    a SUBSCRIPTION file, for the vendor's own CLI."""
    declared = {k["key"] for k in cp.declaration["keys"]}
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN", "OPENAI_API_KEY",
                 "CODEX_API_KEY", "VEXA_LLM_API_KEY", "ANTHROPIC_BASE_URL", "VEXA_LLM_BASE_URL"):
        assert name not in declared, name
    rows = cp.capability_health({"ANTHROPIC_API_KEY": "sk-x"})
    assert rows["model_inference"]["state"] == NOT_CONFIGURED


def test_file_probe_uses_the_mirror_mount_fallback(tmp_path):
    # in compose the runtime cannot see the DOCKER-HOST path itself — it checks the mirror mount
    mirror = tmp_path / "host-claude-credentials"
    mirror.write_text(json.dumps({"claudeAiOauth": {"accessToken": "tok"}}))
    decl = cp.declaration
    spec = decl["capabilities"]["model_inference"]["probe"]["file"]
    result = _file_probe({**spec, "fallback_paths": [str(mirror)]},
                            {"HOST_CLAUDE_CREDENTIALS": "/home/user/.claude/.credentials.json"}, tmp_path)
    assert result["ok"] is True and result["path"] == str(mirror)


# ── the inode defect (dogfood 2026-08-31 → 09-01, ~32h of "Not logged in") ───────────────────────


def test_declared_mirrors_prefer_the_directory_mount_over_the_legacy_file():
    """A single-FILE bind is pinned to the inode it was created with; the claude CLI refreshes a
    token by rename(2)-ing a NEW inode over .credentials.json, so a long-lived container reads the
    pre-refresh token forever while `claude` works fine on the host. The DIRECTORY mirror resolves
    the filename live — so it is tried FIRST, and the file stays only as the compat fallback."""
    spec = cp.declaration["capabilities"]["model_inference"]["probe"]["file"]
    assert spec["fallback_paths"] == [
        "/var/lib/vexa/host-claude/.credentials.json",
        "/var/lib/vexa/host-claude-credentials",
    ]


def test_file_probe_reads_the_directory_mirror_through_an_inode_swap(tmp_path):
    d = tmp_path / "host-claude"
    d.mkdir()
    creds = d / ".credentials.json"
    creds.write_text(json.dumps({"claudeAiOauth": {"accessToken": "before"}}))
    spec = {**cp.declaration["capabilities"]["model_inference"]["probe"]["file"],
            "fallback_paths": [str(creds), str(tmp_path / "legacy")]}
    env = {"HOST_CLAUDE_CREDENTIALS": "/home/user/.claude/.credentials.json"}  # host path, unseen in-container
    assert _file_probe(spec, env, tmp_path)["ok"] is True
    tmp = d / ".credentials.json.tmp"
    tmp.write_text(json.dumps({"claudeAiOauth": {"accessToken": "after"}}))
    tmp.rename(creds)                       # the refresh: atomic replace, NEW inode
    out = _file_probe(spec, env, tmp_path)
    assert out["ok"] is True and out["path"] == str(creds)
    assert json.loads(creds.read_text())["claudeAiOauth"]["accessToken"] == "after"


def test_worker_credential_bind_falls_back_to_the_directory():
    """The worker bind is created fresh at every spawn, so it never went stale — but a deployment
    that configures only HOST_CLAUDE_DIR must still produce an authenticated worker."""
    from vexa_runtime.profiles.deployment import host_claude_credentials as hcc

    assert hcc({}) is None
    assert hcc({"HOST_CLAUDE_CREDENTIALS": "/h/.claude/.credentials.json"}) == "/h/.claude/.credentials.json"
    assert hcc({"HOST_CLAUDE_DIR": "/h/.claude"}) == "/h/.claude/.credentials.json"
    assert hcc({"HOST_CLAUDE_DIR": "/h/.claude/"}) == "/h/.claude/.credentials.json"
    # an explicit file always wins over the derived one
    assert hcc({"HOST_CLAUDE_DIR": "/h/.claude",
                "HOST_CLAUDE_CREDENTIALS": "/elsewhere/creds.json"}) == "/elsewhere/creds.json"


# ── /health rows (ADDITIVE next to the existing checks) ──────────────────────────────────────────


def test_health_carries_capability_rows_additively(monkeypatch):
    for k in ("REDIS_URL", "BROWSER_IMAGE", "AGENT_IMAGE", "HOST_CLAUDE_CREDENTIALS",
              "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    app = create_app(Runtime(profiles={"test": ["sleep", "30"]}), **KEYS)
    r = TestClient(app).get("/health")
    assert r.status_code == 200
    body = r.json()
    # the pre-existing consumers' keys are untouched (O-RT-2)
    assert body["status"] == "ok"
    assert body["checks"]["backend"] is True and body["checks"]["store"] is True
    # the additive config.v1 rows; unconfigured capabilities NEVER degrade status (feature ≠ process)
    caps = body["capabilities"]
    assert caps["scheduler"]["state"] == NOT_CONFIGURED
    assert caps["model_inference"]["state"] == NOT_CONFIGURED
    assert set(caps) == {"scheduler", "bot_spawn", "nextcloud_talk", "agent_spawn", "model_inference"}


def test_every_forwarded_worker_setting_is_declared():
    """The runtime forwards WORKER_FORWARD_ENV from its own environment into agent workers, and Lite
    starts the runtime with only the keys this declaration names (meetings/shared/deploy/lite/bin/vexa-runtime) — so a
    forwarded key the declaration lacks silently never reaches a Lite worker."""
    from vexa_runtime.spec.env import WORKER_FORWARD_ENV

    declared = {k["key"] for k in cp.declaration["keys"]}
    assert set(WORKER_FORWARD_ENV) <= declared, sorted(set(WORKER_FORWARD_ENV) - declared)


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads through any mode")
def test_file_probe_does_not_fail_a_file_the_runtime_may_not_read(tmp_path):
    """The Compose runtime runs as uid 10001 (requirements row X1) and the host keeps ~/.claude to its
    owner: a permission error is not the missing-file signature. The probe says it could not look,
    and neither crashes nor marks the capability misconfigured."""
    d = tmp_path / "host-claude"
    d.mkdir()
    (d / ".credentials.json").write_text(json.dumps({"claudeAiOauth": {"accessToken": "tok"}}))
    d.chmod(0)
    try:
        spec = {**cp.declaration["capabilities"]["model_inference"]["probe"]["file"],
                "fallback_paths": [str(d / ".credentials.json")]}
        out = _file_probe(spec, {"HOST_CLAUDE_CREDENTIALS": "/home/user/.claude/.credentials.json"}, tmp_path)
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


@pytest.mark.parametrize("word,adopts", [("", True), ("true", True), ("1", True), ("n", True), ("false", False),
                                         ("0", False), ("no", False), ("off", False)])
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
