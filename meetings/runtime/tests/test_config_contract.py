"""config.v1 (ADR-0026) — the runtime's declaration, capability tri-states (scheduler · bot_spawn), the
credentials-FILE probe of the preflight, and the ADDITIVE /health capability rows next to the existing
checks.

All offline: file probes run against tmp_path; env-level tri-state tests pass explicit env dicts.
"""
from __future__ import annotations

import json
import os

import pytest
from fastapi.testclient import TestClient

from runtime_kernel import Runtime
from runtime_kernel import config_preflight as cp
from runtime_kernel.api import create_app

from _caller import TOKEN, caller_client


@pytest.fixture(autouse=True)
def _fresh_probe_cache():
    cp._reset_probe_cache()
    yield
    cp._reset_probe_cache()


def test_declaration_loads_and_is_internally_consistent():
    decl = cp.load_declaration()
    assert decl["service"] == "runtime"
    caps = decl["capabilities"]
    assert set(caps) == {"scheduler", "bot_spawn", "nextcloud_talk"}
    # the runtime's one required-explicit key is its caller credential; everything else boots on
    # defaults and capabilities gate features
    assert [k["key"] for k in decl["keys"] if k["class"] == "required-explicit"] == ["RUNTIME_API_TOKEN"]


def test_capability_tri_states():
    assert cp.capability_states({})["scheduler"] == cp.NOT_CONFIGURED
    assert cp.capability_states({"REDIS_URL": "redis://r"})["scheduler"] == cp.CONFIGURED
    assert cp.capability_states({"BROWSER_IMAGE": "vexaai/vexa-bot:v012"})["bot_spawn"] == cp.CONFIGURED
    assert cp.capability_states({})["bot_spawn"] == cp.NOT_CONFIGURED


# ── the credentials-file probe (incident: SET path, absent host file) ────────────────────────────


def test_the_runtime_declares_no_api_key():
    """The runtime reads and forwards no model API key and no model route."""
    declared = {k["key"] for k in cp.load_declaration()["keys"]}
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN", "OPENAI_API_KEY",
                 "CODEX_API_KEY", "VEXA_LLM_API_KEY", "ANTHROPIC_BASE_URL", "VEXA_LLM_BASE_URL"):
        assert name not in declared, name


def test_file_probe_uses_the_mirror_mount_fallback(tmp_path):
    # in compose the runtime cannot see the DOCKER-HOST path itself — it checks the mirror mount
    mirror = tmp_path / "host-claude-credentials"
    mirror.write_text(json.dumps({"claudeAiOauth": {"accessToken": "tok"}}))
    result = cp._file_probe({"path_key": "HOST_CREDENTIALS", "fallback_paths": [str(mirror)]},
                            {"HOST_CREDENTIALS": "/home/user/.cli/credentials.json"}, 2)
    assert result["ok"] is True and result["path"] == str(mirror)




# ── /health rows (ADDITIVE next to the existing checks) ──────────────────────────────────────────


def test_health_carries_capability_rows_additively(monkeypatch):
    for k in ("REDIS_URL", "BROWSER_IMAGE"):
        monkeypatch.delenv(k, raising=False)
    app = create_app(Runtime(profiles={"test": ["sleep", "30"]}), caller_token=TOKEN)
    r = TestClient(app).get("/health")
    assert r.status_code == 200
    body = r.json()
    # the pre-existing consumers' keys are untouched (O-RT-2)
    assert body["status"] == "ok"
    assert body["checks"]["backend"] is True and body["checks"]["store"] is True
    # the additive config.v1 rows; unconfigured capabilities NEVER degrade status (feature ≠ process)
    caps = body["capabilities"]
    assert caps["scheduler"]["state"] == cp.NOT_CONFIGURED
    assert caps["bot_spawn"]["state"] == cp.NOT_CONFIGURED
    assert set(caps) == {"scheduler", "bot_spawn", "nextcloud_talk"}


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
        spec = {"path_key": "HOST_CREDENTIALS",
                "fallback_paths": [str(d / ".credentials.json")]}
        out = cp._file_probe(spec, {"HOST_CREDENTIALS": "/home/user/.cli/credentials.json"}, 2)
    finally:
        d.chmod(0o700)
    assert out["ok"] is True and "permission denied" in out["unverified"], out
