"""L2: the runtime's workspace MOUNT-SET plumbing (WP-A1.1) — the ONE env-driven mount computation the
docker/k8s/process backends share, proven offline (no docker, no kubectl).

STRICT isolation (default): one bind PER MOUNT — the worker's filesystem contains ONLY the dispatch's
declared workspaces (tenant isolation enforced by the mount table). A named-volume store rides
``volume_subpath`` (docker VolumeOptions.Subpath, engine ≥ v26); a host-path store joins the subpath;
k8s uses native ``subPath`` + ``readOnly``. The whole-store bind is never emitted."""
from __future__ import annotations

import json
import os

import pytest

from vexa_runtime.spec.mounts import MountBind, k8s_volume_mounts, mount_set, workspace_binds
from vexa_runtime.backends.docker.backend import DockerBackend  # for the docker bind-string shape
from vexa_runtime.backends.k8s.pod import build_pod, pod_overrides
from vexa_runtime.profiles.runnable import Runnable

import _profiles


def _env(mounts=None, *, source="agent-workspaces", target="/workspaces", path="/workspaces/u1"):
    e = {"VEXA_WORKSPACE_MOUNT_SOURCE": source, "VEXA_WORKSPACE_MOUNT_TARGET": target,
         "VEXA_WORKSPACE_PATH": path}
    if mounts is not None:
        e["VEXA_MOUNTS"] = json.dumps(mounts)
    return e


# ── one bind per mount, nothing else reachable ───────────────────────────────

def test_strict_emits_one_volume_subpath_bind_per_in_store_mount():
    """The tenant-isolation core: NO store-root bind; each in-store mount becomes its own bind of the
    store volume's subpath, so another tenant's workspace is simply not in the container."""
    mounts = [
        {"slug": "seed", "path": "/workspaces/u1", "role": "private", "write": True, "primary": True},
        {"slug": "x", "path": "/workspaces/.attached/u1/x", "role": "private", "write": True},
        {"slug": "deal-9", "path": "/workspaces/deal-9", "role": "shared", "write": False},
    ]
    binds = workspace_binds(_env(mounts))
    assert binds == [
        MountBind("agent-workspaces", "/workspaces/u1", read_only=False, volume_subpath="u1"),
        MountBind("agent-workspaces", "/workspaces/.attached/u1/x", read_only=False,
                  volume_subpath=".attached/u1/x"),
        MountBind("agent-workspaces", "/workspaces/deal-9", read_only=True, volume_subpath="deal-9"),
    ]
    # the whole-store bind is GONE
    assert not any(b.target == "/workspaces" for b in binds)


def test_strict_read_only_role_is_enforced_by_the_bind():
    """A viewer-role shared mount binds :ro — enforced by the substrate now, not just the commit token."""
    mounts = [{"slug": "deal-9", "path": "/workspaces/deal-9", "role": "shared", "write": False}]
    [b] = workspace_binds(_env(mounts))
    assert b.read_only is True


def test_strict_host_path_store_joins_the_subpath():
    """A host-path store (source starts with /) needs no volume subpath — plain source-join bind, which
    also means NO docker-engine version requirement on such deployments."""
    mounts = [{"slug": "seed", "path": "/workspaces/u1", "role": "private", "write": True, "primary": True}]
    [b] = workspace_binds(_env(mounts, source="/srv/vexa/workspaces"))
    assert b == MountBind("/srv/vexa/workspaces/u1", "/workspaces/u1", read_only=False)
    assert b.volume_subpath is None


def test_strict_global_and_out_of_store_mounts_bind_their_own_source():
    """_global (own host source) and out-of-store mounts bind source→target directly — same as legacy."""
    mounts = [
        {"slug": "_global", "source": "/srv/vexa-global", "path": "/workspaces/_global",
         "role": "global", "write": False},
        {"slug": "shared-z", "path": "/shared-store/team-z", "role": "shared", "write": False},
        {"slug": "seed", "path": "/workspaces/u1", "role": "private", "write": True, "primary": True},
    ]
    binds = workspace_binds(_env(mounts))
    assert MountBind("/srv/vexa-global", "/workspaces/_global", read_only=True) in binds
    assert MountBind("/shared-store/team-z", "/shared-store/team-z", read_only=True) in binds
    assert MountBind("agent-workspaces", "/workspaces/u1", read_only=False, volume_subpath="u1") in binds


def test_strict_never_re_exposes_the_store_root():
    """A (mis)declared mount AT the store root must not silently re-open the whole store."""
    mounts = [{"slug": "evil", "path": "/workspaces", "role": "private", "write": True}]
    assert workspace_binds(_env(mounts)) == []


def test_strict_legacy_dispatch_still_binds_its_baseline():
    """A dispatch predating VEXA_MOUNTS (only VEXA_WORKSPACE_PATH) gets its one private-baseline bind."""
    binds = workspace_binds(_env())
    assert binds == [MountBind("agent-workspaces", "/workspaces/u1", read_only=False, volume_subpath="u1")]


def test_no_store_configured_yields_direct_binds_only():
    assert workspace_binds({"VEXA_MOUNTS": json.dumps([{"slug": "a", "path": "/x", "write": True}])}) == [
        MountBind("/x", "/x", read_only=False)
    ]
    assert workspace_binds({}) == []


def test_mount_set_falls_back_to_the_private_baseline():
    """A dispatch predating VEXA_MOUNTS → the single private baseline from VEXA_WORKSPACE_PATH."""
    assert mount_set(_env()) == [
        {"slug": "u1", "path": "/workspaces/u1", "role": "private", "write": True, "primary": True}
    ]
    got = mount_set(_env([{"slug": "seed", "path": "/workspaces/u1", "primary": True, "write": True},
                          {"slug": "x", "path": "/workspaces/.attached/u1/x", "write": True}]))
    assert [m["slug"] for m in got] == ["seed", "x"]


def test_malformed_vexa_mounts_is_ignored_not_fatal():
    e = _env()
    e["VEXA_MOUNTS"] = "{not json"
    # falls back to the baseline mount (strict: its own subpath bind) — never raises
    assert workspace_binds(e) == [
        MountBind("agent-workspaces", "/workspaces/u1", read_only=False, volume_subpath="u1")
    ]
    assert mount_set(e)[0]["slug"] == "u1"


# ── docker: bind strings + Mounts API entries ─────────────────────────────────

def test_docker_bind_strings_cover_the_non_subpath_binds():
    mounts = [
        {"slug": "seed", "path": "/workspaces/u1", "primary": True, "write": True},
        {"slug": "shared-z", "path": "/shared-store/team-z", "write": False},
    ]
    binds = workspace_binds(_env(mounts))
    strings = [f"{b.source}:{b.target}:ro" if b.read_only else f"{b.source}:{b.target}"
               for b in binds if not b.volume_subpath]
    assert strings == ["/shared-store/team-z:/shared-store/team-z:ro"]
    subpathed = [b for b in binds if b.volume_subpath]
    assert [(b.source, b.target, b.volume_subpath) for b in subpathed] == [
        ("agent-workspaces", "/workspaces/u1", "u1")
    ]
    # sanity: the backend can be constructed (no daemon needed for this pure check)
    assert DockerBackend().name == "docker"


# ── k8s: per-mount subPath volumeMounts (native isolation) ────────────────────

def test_k8s_strict_emits_per_mount_subpath_readonly():
    mounts = [
        {"slug": "seed", "path": "/workspaces/u1", "role": "private", "write": True, "primary": True},
        {"slug": "deal-9", "path": "/workspaces/deal-9", "role": "shared", "write": False},
    ]
    volumes, vmounts = k8s_volume_mounts(_env(mounts), pvc_name="vexa-agent-workspaces",
                                         store_target="/workspaces")
    assert volumes == [{"name": "workspace-store", "persistentVolumeClaim": {"claimName": "vexa-agent-workspaces"}}]
    assert vmounts == [
        {"name": "workspace-store", "mountPath": "/workspaces/u1", "subPath": "u1", "readOnly": False},
        {"name": "workspace-store", "mountPath": "/workspaces/deal-9", "subPath": "deal-9", "readOnly": True},
    ]
    assert not any(vm["mountPath"] == "/workspaces" for vm in vmounts)   # whole store never mounted


def test_k8s_pod_overrides_carry_the_per_mount_spec():
    """The Pod spec the worker gets: per-mount subPath volumeMounts against the ONE store PVC."""
    ov = pod_overrides(_env(source="vexa-agent-workspaces"), container_name="vexa-worker-u1")
    spec = ov["spec"]
    assert spec["volumes"][0]["persistentVolumeClaim"]["claimName"] == "vexa-agent-workspaces"
    c = spec["containers"][0]
    assert c["name"] == "vexa-worker-u1"
    assert c["volumeMounts"] == [
        {"name": "workspace-store", "mountPath": "/workspaces/u1", "subPath": "u1", "readOnly": False}
    ]


def test_k8s_pod_overrides_none_when_no_store_configured():
    assert pod_overrides({}, container_name="x") is None


# ── k8s: scheduling constraints merged into the spawn override (#673) ──────────
# A spawned Pod is a bare `kubectl run` Pod — NOT a Deployment child — so it inherits none of the
# runtime Deployment's nodeSelector/tolerations. Without these it strands Pending forever on an
# all-tainted pool and the meeting silently fails. RUNTIME_K8S_TOLERATIONS / RUNTIME_K8S_NODE_SELECTOR
# (JSON, from the chart's global.*) let the override carry the runtime's own constraints.

_TOL = [{"key": "vexa.ai/pool", "operator": "Equal", "value": "main", "effect": "NoSchedule"}]
_SEL = {"vexa.ai/pool": "main"}


def _sched_env(*, tolerations=None, node_selector=None, **kw):
    e = _env(**kw) if kw else {}
    if tolerations is not None:
        e["RUNTIME_K8S_TOLERATIONS"] = json.dumps(tolerations)
    if node_selector is not None:
        e["RUNTIME_K8S_NODE_SELECTOR"] = json.dumps(node_selector)
    return e


def test_k8s_pod_overrides_tolerations_only_no_pvc_builds_a_valid_spec():
    """The load-bearing case: a plain meeting bot has NO workspace PVC, yet its spawn override MUST
    still carry tolerations — a volumes-only early return would silently drop them and re-create #673.
    Negative control: the pre-#673 pod_overrides returned None here (no store ⇒ no override at all)."""
    ov = pod_overrides(_sched_env(tolerations=_TOL, node_selector=_SEL), container_name="vexa-mtg-6")
    assert ov is not None                                  # NOT None — the pre-#673 bug returned None
    spec = ov["spec"]
    assert spec["tolerations"] == _TOL
    assert spec["nodeSelector"] == _SEL
    assert "volumes" not in spec                           # no PVC ⇒ no volumes, but scheduling stands
    # The overlay stays MINIMAL: scheduling shapes the Pod, so it never reaches into the containers
    # list. `build_pod` merges what IS here by container NAME onto the generated container, and an
    # entry carrying nothing but a name would be pure noise in the submitted manifest.
    assert "containers" not in spec


def test_k8s_pod_overrides_merges_pvc_and_scheduling():
    """An agent worker with a workspace PVC: the override carries BOTH the per-mount volumeMounts AND
    the scheduling constraints — the two seams coexist."""
    ov = pod_overrides(
        _sched_env(tolerations=_TOL, node_selector=_SEL, source="vexa-agent-workspaces"),
        container_name="vexa-worker-u1",
    )
    spec = ov["spec"]
    assert spec["volumes"][0]["persistentVolumeClaim"]["claimName"] == "vexa-agent-workspaces"
    assert spec["containers"][0]["volumeMounts"] == [
        {"name": "workspace-store", "mountPath": "/workspaces/u1", "subPath": "u1", "readOnly": False}
    ]
    assert spec["tolerations"] == _TOL
    assert spec["nodeSelector"] == _SEL


def test_k8s_pod_overrides_empty_scheduling_is_unchanged_from_today():
    """The chart's DEFAULT deployment serializes global.tolerations=[] / global.nodeSelector={} to the
    strings "[]" / "{}". These are treated as unset — no scheduling appears, and a no-store spawn still
    returns None — so an untainted cluster sees exactly today's behaviour (no regression)."""
    assert pod_overrides({"RUNTIME_K8S_TOLERATIONS": "[]", "RUNTIME_K8S_NODE_SELECTOR": "{}"},
                         container_name="x") is None
    ov = pod_overrides(_sched_env(tolerations=[], node_selector={}, source="vexa-agent-workspaces"),
                       container_name="vexa-worker-u1")
    assert "tolerations" not in ov["spec"] and "nodeSelector" not in ov["spec"]
    assert ov["spec"]["volumes"]                           # volumes-only spec, exactly as before #673


def test_k8s_pod_overrides_malformed_scheduling_json_fails_loud():
    """Malformed scheduling JSON is FATAL (raise), not fail-open like the workspace mount set: a
    silently dropped toleration is precisely the stranded-Pod / silent-meeting-failure bug."""
    with pytest.raises(ValueError, match="RUNTIME_K8S_TOLERATIONS"):
        pod_overrides({"RUNTIME_K8S_TOLERATIONS": "{not json"}, container_name="x")
    # wrong shape (object where an array is required) is caught too
    with pytest.raises(ValueError, match="RUNTIME_K8S_NODE_SELECTOR"):
        pod_overrides({"RUNTIME_K8S_NODE_SELECTOR": "[1,2]"}, container_name="x")


def test_k8s_start_overlays_runtime_process_scheduling_env(monkeypatch):
    """start() overlays the runtime's OWN process env (RUNTIME_K8S_* set by the chart on the runtime
    Deployment) onto the spawn override — spec.env, built per-workload by meeting-api/agent-api, cannot
    carry these. Proven via _runtime_scheduling_env without a cluster."""
    from vexa_runtime.backends.k8s.pod import runtime_scheduling_env as _runtime_scheduling_env
    monkeypatch.setenv("RUNTIME_K8S_TOLERATIONS", json.dumps(_TOL))
    monkeypatch.setenv("RUNTIME_K8S_NODE_SELECTOR", json.dumps(_SEL))
    overlay = _runtime_scheduling_env()
    # the workload's own spec.env has no scheduling; the overlay supplies it → the override carries it
    ov = pod_overrides({**_env(source="vexa-agent-workspaces"), **overlay}, container_name="w")
    assert ov["spec"]["tolerations"] == _TOL
    assert ov["spec"]["nodeSelector"] == _SEL


# ── process: shares the host FS — no binds, but N-mount aware (parity) ────────

def test_process_backend_reads_the_mount_set_without_binding(tmp_path):
    """The lite/process backend shares the host FS: it materializes NO binds but still resolves the
    mount set (POSIX isolation is its wall — see test_isolation.py). Non-root test run → the isolation
    plan is unavailable and the spawn degrades loudly to shared-trust, which is exactly this path.
    Under a ROOT runtime the same spawn names no subject, so it is refused (test_isolation_root.py
    covers the isolated spawn)."""
    from vexa_runtime.backends.process.errors import IsolationRefused
    from vexa_runtime.backends.process.backend import ProcessBackend
    mounts = [
        {"slug": "seed", "path": str(tmp_path / "u1"), "primary": True, "write": True},
        {"slug": "shared-x", "path": str(tmp_path / "shared"), "write": True},
    ]
    assert [m["slug"] for m in mount_set(_env(mounts))] == ["seed", "shared-x"]
    b = ProcessBackend()
    if os.geteuid() == 0:
        with pytest.raises(IsolationRefused):
            b.start("rt-mnt", Runnable(command=["true"]), _env(mounts))
        return
    h = b.start("rt-mnt", Runnable(command=["true"]), _env(mounts))
    try:
        assert h.id == "rt-mnt"
    finally:
        b.cleanup(h)


# ── k8s: file-shaped credential mounts for agent workers (the codex seam) ─────

_SM = '[{"secret": "codex-auth", "file": "auth.json", "mountPath": "/tmp/.codex/auth.json"}]'
#: A worker whose turn runs on the deployment's subscription: the one route the Secrets are mounted on.
_SUB = {"VEXA_MODEL_ROUTE": "subscription"}


def test_k8s_secret_mounts_reach_agent_worker_pods_read_only():
    """An agent-worker Pod + RUNTIME_K8S_SECRET_MOUNTS ⇒ the worker Pod carries the Secret volume
    mounted read-only at the harness's credential path."""
    env = {**_env(source="vexa-agent-workspaces"), "VEXA_UNIT_ID": "u-1", **_SUB,
           "RUNTIME_K8S_SECRET_MOUNTS": _SM}
    spec = pod_overrides(env, container_name="w", credential_mounts=True)["spec"]
    assert {"name": "cred-0-codex-auth", "secret": {
        "secretName": "codex-auth", "items": [{"key": "auth.json", "path": "auth.json"}]}} in spec["volumes"]
    assert {"name": "cred-0-codex-auth", "mountPath": "/tmp/.codex/auth.json", "readOnly": True,
            "subPath": "auth.json"} in spec["containers"][0]["volumeMounts"]


def test_k8s_secret_mounts_never_reach_bot_pods():
    """A meeting bot is not a worker — it must not carry a model credential, whatever its env says."""
    ov = pod_overrides({"VEXA_UNIT_ID": "u-1", "RUNTIME_K8S_SECRET_MOUNTS": _SM}, container_name="mtg")
    assert ov is None


@pytest.mark.parametrize("entry", [
    {"secret": "vexa-vexa-secrets", "mountPath": "/s"},                        # a whole Secret
    {"secret": "vexa-vexa-secrets", "file": "ANTHROPIC_API_KEY", "mountPath": "/s/k"},
    {"secret": "vexa-vexa-secrets", "file": "ANTHROPIC_AUTH_TOKEN", "mountPath": "/s/k"},
    {"secret": "vexa-vexa-secrets", "file": "CLAUDE_CODE_OAUTH_TOKEN", "mountPath": "/s/k"},
    {"secret": "vexa-vexa-secrets", "file": "VEXA_LLM_API_KEY", "mountPath": "/s/k"},
    {"secret": "vexa-vexa-secrets", "file": "OPENAI_API_KEY", "mountPath": "/s/k"},
    {"secret": "vexa-vexa-secrets", "file": "CODEX_API_KEY", "mountPath": "/s/k"},
    {"secret": "vexa-vexa-secrets", "file": "VEXA_MODEL_PROXY_SECRET", "mountPath": "/s/k"},
    {"secret": "vexa-vexa-secrets", "file": "INTERNAL_API_SECRET", "mountPath": "/s/k"},
    {"secret": "model-keys", "file": "VEXA_MODEL_SECRET_OPENROUTER", "mountPath": "/s/k"},
])
def test_k8s_never_mounts_a_model_credential_or_a_whole_secret_into_a_worker(entry):
    """H5/W1: a whole Secret puts every key it holds into the worker, and the model's shell reads what
    the worker holds; a model API key, the proxy's sealing key and the internal tier's secret live with
    agent-api and the model proxy alone. Each is refused, and the spawn fails loudly."""
    import json
    with pytest.raises(ValueError, match="refused"):
        pod_overrides({"RUNTIME_K8S_SECRET_MOUNTS": json.dumps([entry])}, container_name="w",
                      credential_mounts=True)


def test_k8s_secret_mounts_malformed_entry_fails_loud():
    import pytest
    with pytest.raises(ValueError):
        pod_overrides({"RUNTIME_K8S_SECRET_MOUNTS": '[{"secret": "x"}]'}, container_name="w",
                      credential_mounts=True)


def test_k8s_submitted_container_survives_the_mount_overlay():
    """The 2026-08-23 regression, asserted at the layer that now owns the merge. A partial containers
    entry WIPED the generated container under ``kubectl run --overrides`` json-merge
    ('spec.containers[0].image: Required value', first real agent-worker spawn on k8s). ``build_pod``
    owns the object and merges the overlay BY CONTAINER NAME, so image, command and env survive while
    the workspace + credential mounts are added — and the runtime's knobs, which ride overlay_env
    only, never become container config."""
    env = {**_env(source="vexa-agent-workspaces"), "VEXA_UNIT_ID": "u-1", "FOO": "bar", **_SUB}
    pod = build_pod(
        name="w", workload_id="w", namespace=None, resources=None,
        runnable=_profiles.agent("img:1"),
        env=env,
        overlay_env={**env, "RUNTIME_K8S_SECRET_MOUNTS": _SM},
    )
    c = pod["spec"]["containers"][0]
    assert c["image"] == "img:1" and c["command"] == ["python", "-m", "worker"]
    env_names = {e["name"] for e in c["env"]}
    assert "FOO" in env_names and "RUNTIME_K8S_SECRET_MOUNTS" not in env_names
    paths = {vm["mountPath"] for vm in c["volumeMounts"]}
    assert "/workspaces/u1" in paths and "/tmp/.codex/auth.json" in paths


def test_k8s_pod_overrides_needs_no_image():
    """The overlay is minimal by design — ``build_pod`` supplies image/env/command — so a mount-only
    overlay is built without one (the complete-container workaround this replaced required it)."""
    c = pod_overrides(_env(source="vexa-agent-workspaces"), container_name="w")["spec"]["containers"][0]
    assert set(c) == {"name", "volumeMounts"}


def test_k8s_secret_mount_file_uses_subpath_and_keeps_dir_writable():
    """{'file': ...} mounts ONE key at mountPath via subPath — the directory stays writable (codex
    keeps sqlite state under ~/.codex; a whole-dir read-only mount killed its app-server on launch)."""
    env = {**_env(source="vexa-agent-workspaces"), "VEXA_UNIT_ID": "u-1", **_SUB,
           "RUNTIME_K8S_SECRET_MOUNTS":
               '[{"secret": "codex-auth", "mountPath": "/tmp/.codex/auth.json", "file": "auth.json"}]'}
    c = pod_overrides(env, container_name="w", credential_mounts=True)["spec"]["containers"][0]
    assert {"name": "cred-0-codex-auth", "mountPath": "/tmp/.codex/auth.json",
            "readOnly": True, "subPath": "auth.json"} in c["volumeMounts"]


# ── the mounted key's CONTENT: a model API key under an innocent key name never reaches a worker ──
_JWT = "eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiJ1c2VyLWFzay1BYmNkZWZnaGlqa2xtbm9wcXJzdHV2In0.c2lnTask-abcdefghijklmnopqrstuvwxyz0123456789"  # "sk-" inside a token is no key
_FAKE_OPENAI = "sk-proj-" + "x" * 40
_FAKE_ANTHROPIC = "sk-ant-api03-" + "y" * 40


def _content_check(tmp_path, content: str) -> int:
    """Build an agent-worker Pod with one Secret mount and run its mount check against a local file
    holding ``content``, the way the init container runs it against the projected Secret key."""
    import subprocess
    env = {**_env(source="vexa-agent-workspaces"), "VEXA_UNIT_ID": "u-1", **_SUB}
    pod = build_pod(name="w", workload_id="w", namespace=None, resources=None,
                    runnable=_profiles.agent("img:1"), env=env,
                    overlay_env={**env, "RUNTIME_K8S_SECRET_MOUNTS": _SM})
    checks = [c for c in pod["spec"].get("initContainers", []) if c["name"] == "vexa-secret-mount-check"]
    assert checks, "a Pod with a Secret mount runs the mount check before the worker starts"
    check = checks[0]
    assert check["image"] == "img:1"
    hardening = {k: v for k, v in pod["spec"]["containers"][0]["securityContext"].items() if k != "capabilities"}
    assert {k: v for k, v in check["securityContext"].items() if k != "capabilities"} == hardening
    assert check["securityContext"]["capabilities"] == {"drop": ["ALL"]}    # reading a file needs none
    shell, flag, script, argv0, *paths = check["command"]
    assert (shell, flag) == ("/bin/sh", "-c") and len(paths) == 1
    mounted = {vm["mountPath"]: vm for vm in check["volumeMounts"]}
    assert all(vm["readOnly"] for vm in mounted.values())
    assert paths[0].startswith(tuple(mounted)) and paths[0].endswith("/auth.json")
    f = tmp_path / "auth.json"
    f.write_text(content)
    proc = subprocess.run(["/bin/sh", "-c", script, argv0, str(f)], capture_output=True, text=True)
    assert content not in proc.stderr and (_FAKE_OPENAI not in proc.stderr)   # never echoes a secret
    return proc.returncode


@pytest.mark.parametrize("content", [
    json.dumps({"OPENAI_API_KEY": _FAKE_OPENAI}),                               # codex auth.json, API-key mode
    json.dumps({"OPENAI_API_KEY": "not-shaped-like-sk-but-a-key", "tokens": None}),
    _FAKE_ANTHROPIC + "\n",                                                    # a bare Anthropic API key
    _FAKE_OPENAI,                                                               # a bare OpenAI key
    "ANTHROPIC_API_KEY=whatever-the-key-is\n",                                 # an env file
    json.dumps({"VEXA_MODEL_SECRET_OPENROUTER": "or-key"}),
    json.dumps({"apiKey": "sk-or-v1-" + "z" * 40}),                            # any sk- key, any field
])
def test_k8s_a_model_key_under_another_key_name_is_refused_by_content(tmp_path, content):
    """H5/W1 by CONTENT: the runtime has no right to read Secrets, so a key name like ``auth.json``
    says nothing about what it holds. The Pod's first init container reads the mounted key and stops
    the Pod when it holds a model-provider API key or a control-plane secret; the worker never starts."""
    assert _content_check(tmp_path, content) != 0


@pytest.mark.parametrize("content", [
    # a Codex subscription: OAuth tokens (JWTs) and no API key
    json.dumps({"OPENAI_API_KEY": None, "tokens": {"id_token": _JWT, "access_token": _JWT,
                "refresh_token": "rt_" + "r" * 40, "account_id": "acct-1"}, "last_refresh": "2026-10-01"}),
    json.dumps({"OPENAI_API_KEY": "", "tokens": {"access_token": _JWT}}),
    # a Claude subscription file: OAuth access and refresh tokens are a subscription, not an API key
    json.dumps({"claudeAiOauth": {"accessToken": "sk-ant-oat01-" + "a" * 40,
                                  "refreshToken": "sk-ant-ort01-" + "b" * 40}}),
    "plain config, nothing secret\n",
])
def test_k8s_a_subscription_file_passes_the_mount_check(tmp_path, content):
    """The legitimate mount — a harness's subscription file — passes the check and the worker starts."""
    assert _content_check(tmp_path, content) == 0


def test_k8s_no_secret_mount_no_mount_check():
    env = {**_env(source="vexa-agent-workspaces"), "VEXA_UNIT_ID": "u-1", **_SUB}
    pod = build_pod(name="w", workload_id="w", namespace=None, resources=None,
                    runnable=_profiles.agent("img:1"), env=env)
    assert "initContainers" not in pod["spec"]


# ── WS-S3: the s3 workspace backend — nothing backs the store on the substrate ──────────────────
def test_the_s3_backend_binds_nothing_on_docker_and_a_private_emptydir_on_k8s(monkeypatch):
    from vexa_runtime.spec.mounts import EMPTYDIR_SOURCE

    env = _env([{"slug": "u1", "path": "/workspaces/u1", "write": True}], source=EMPTYDIR_SOURCE)
    assert workspace_binds(env) == []
    monkeypatch.setenv("RUNTIME_WORKSPACE_CACHE_SIZE", "2Gi")
    volumes, vmounts = k8s_volume_mounts(env, pvc_name=EMPTYDIR_SOURCE, store_target="/workspaces")
    assert volumes == [{"name": "workspace-cache", "emptyDir": {"sizeLimit": "2Gi"}}]
    assert vmounts == [{"name": "workspace-cache", "mountPath": "/workspaces"}]
    assert not any("persistentVolumeClaim" in v for v in volumes)


@pytest.mark.parametrize("route", ["", "proxy", "subject"])
def test_k8s_secret_mounts_reach_no_worker_off_the_subscription_route(route):
    """The Secrets are subscription files. agent-api stamps the subscription route only when the
    company's ``subscription_token_proxy`` policy allows it (deny by default), so a worker on any
    other route carries none — and a bad entry is still refused."""
    env = {**_env(source="vexa-agent-workspaces"), "VEXA_UNIT_ID": "u-1",
           "RUNTIME_K8S_SECRET_MOUNTS": _SM, **({"VEXA_MODEL_ROUTE": route} if route else {})}
    spec = pod_overrides(env, container_name="w", credential_mounts=True)["spec"]
    assert not any(v.get("secret") for v in spec["volumes"])
    with pytest.raises(ValueError):
        pod_overrides({"RUNTIME_K8S_SECRET_MOUNTS": '[{"secret": "x"}]'}, container_name="w",
                      credential_mounts=True)
