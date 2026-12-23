"""What reaches a Pod as a Secret or a trusted file: env values too sensitive for the Pod's own manifest,
the operator's own Secret mounts, and an extra certificate authority.
"""
from __future__ import annotations

import json
import re
from typing import Optional

from vexa_runtime.spec import env as workload_env


# File-shaped credentials for spawned workloads: a harness that reads a SUBSCRIPTION file (codex:
# ~/.codex/auth.json) gets it from a Secret, since a bare Pod inherits no mounts. JSON
# array of {"secret": <name>, "file": <the one key>, "mountPath": <the file's path>}, mounted read-only
# — a token refresh cannot persist, so keep the Secret fresh operator-side.
#
# ONE NAMED KEY PER MOUNT, AND NEVER A MODEL KEY (H5/W1). A whole-Secret mount puts every key of that
# Secret into the worker, and the model's shell reads whatever the worker holds; so each mount names
# the one key it carries, and a key that is a model-provider API key, the model proxy's sealing key or
# the internal tier's secret is refused — those live with agent-api and the model proxy alone. A
# refused entry fails the spawn loudly, never quietly mounting less.
SECRET_MOUNTS_ENV = "RUNTIME_K8S_SECRET_MOUNTS"  # JSON array of {secret, file, mountPath}
CRED_VOLUME_PREFIX = "cred-"


def refused_secret_mount(entry: object) -> Optional[str]:
    """Why a ``RUNTIME_K8S_SECRET_MOUNTS`` entry may not be mounted, or None when it may."""
    if not (isinstance(entry, dict) and entry.get("secret") and entry.get("mountPath")):
        return "must be {secret, file, mountPath}"
    key = entry.get("file")
    if not key:
        return ("names no `file`: a whole Secret is never mounted into a workload — name the one key "
                "it carries")
    if key in workload_env.REFUSED_SECRET_KEYS or str(key).startswith(workload_env.REFUSED_SECRET_KEY_PREFIX):
        return (f"key {key!r} is a model credential or a control-plane secret, and no workload holds "
                "one (H5/W1)")
    return None


# THE KEY'S CONTENT, CHECKED IN THE POD. The runtime holds no right to read Secrets, so a key name
# (``auth.json``) says nothing about what the key holds; a model API key stored under it would reach
# the worker. Every Pod that carries a Secret mount therefore runs an init container first (the
# workload's own image and hardening) that reads each mounted key and stops the Pod when it holds a
# model-provider API key or a control-plane secret: an ``sk-`` key (an Anthropic subscription's OAuth
# ``sk-ant-oat``/``sk-ant-ort`` tokens excepted — a subscription file is what this seam is for), or a
# non-empty value assigned to a name ``refused_secret_mount`` refuses. The worker never starts with
# it, and the check never prints what it read.
SECRET_MOUNT_CHECK_DIR = "/etc/vexa/secret-mount-check"
_REFUSED_ASSIGNMENT = (
    "(" + "|".join(sorted(workload_env.REFUSED_SECRET_KEYS)) + "|"
    + workload_env.REFUSED_SECRET_KEY_PREFIX + "[A-Za-z0-9_]+)"
    + "\"?[[:space:]]*(:[[:space:]]*\"[^\"]|=[[:space:]]*\"?[^\"[:space:]])")
_API_KEY_TOKEN = "(^|[^A-Za-z0-9_-])sk-[A-Za-z0-9_-]{20,}"
_SUBSCRIPTION_TOKEN = "sk-ant-o[ar]t[0-9]"
SECRET_MOUNT_CHECK_SCRIPT = (
    "set -u\n"
    "refused=0\n"
    'for f in "$@"; do\n'
    f"  if grep -Eq '{_REFUSED_ASSIGNMENT}' \"$f\" || "
    f"grep -oE '{_API_KEY_TOKEN}' \"$f\" | grep -vqE '{_SUBSCRIPTION_TOKEN}'; then\n"
    '    echo "secret mount $f refused: it holds a model-provider API key or a control-plane secret, '
    'and no worker holds one (H5/W1)" >&2\n'
    "    refused=1\n"
    "  fi\n"
    "done\n"
    'exit "$refused"\n'
)


def apply_secret_mount_check(spec: dict, container: dict) -> None:
    """Run ``SECRET_MOUNT_CHECK_SCRIPT`` over every Secret-mounted key before the workload starts."""
    mounts = [vm for vm in container.get("volumeMounts", []) if vm.get("name", "").startswith(CRED_VOLUME_PREFIX)]
    if not mounts:
        return
    security = json.loads(json.dumps(container.get("securityContext") or {}))
    (security.get("capabilities") or {}).pop("add", None)     # reading files needs none
    check: dict = {
        "name": "vexa-secret-mount-check",
        "image": container["image"],
        "command": ["/bin/sh", "-c", SECRET_MOUNT_CHECK_SCRIPT, "secret-mount-check",
                    *(f"{SECRET_MOUNT_CHECK_DIR}/{i}/{vm['subPath']}" for i, vm in enumerate(mounts))],
        "volumeMounts": [{"name": vm["name"], "mountPath": f"{SECRET_MOUNT_CHECK_DIR}/{i}", "readOnly": True}
                         for i, vm in enumerate(mounts)],
        "securityContext": security,
    }
    if container.get("resources"):
        check["resources"] = json.loads(json.dumps(container["resources"]))
    spec["initContainers"] = [check, *spec.get("initContainers", [])]


# Corporate TLS inspection (the chart's global.extraCA): every outbound HTTPS call is re-signed by
# the operator's own root CA, so every spawned Pod must trust it exactly as the chart's own Pods do.
# JSON {"configMap" | "secret": <name>, "key": <key holding the PEM>, "awsCaBundle": <bool>}. Unset ⇒
# the Pod is unchanged. Malformed is fatal at boot (K8sBackend.__init__), never silently dropped.
EXTRA_CA_ENV = "RUNTIME_K8S_EXTRA_CA"
EXTRA_CA_DIR = "/etc/vexa/extra-ca"
EXTRA_CA_FILE = f"{EXTRA_CA_DIR}/ca.crt"
CA_BUNDLE_DIR = "/etc/vexa/ca-bundle"
CA_BUNDLE_FILE = f"{CA_BUNDLE_DIR}/ca-bundle.crt"

#: The bundle writer, run by an init container from the workload's OWN image: that image's system
#: bundle (Debian/Ubuntu, then RHEL, then Alpine paths) plus the operator's PEM, into an emptyDir.
#: Same script as the chart's (templates/_helpers.tpl vexa.extraCA.script). No root, no writable
#: root filesystem; a PEM without a certificate stops the Pod instead of starting it untrusting.
EXTRA_CA_SCRIPT = (
    "set -eu\n"
    f"out={CA_BUNDLE_FILE}\n"
    f"grep -q 'BEGIN CERTIFICATE' {EXTRA_CA_FILE} || "
    "{ echo 'global.extraCA: the key holds no PEM certificate' >&2; exit 1; }\n"
    ': > "$out"\n'
    "for f in /etc/ssl/certs/ca-certificates.crt /etc/pki/tls/certs/ca-bundle.crt /etc/ssl/cert.pem; do\n"
    '  if [ -s "$f" ]; then cat "$f" >> "$out"; echo >> "$out"; break; fi\n'
    "done\n"
    f'cat {EXTRA_CA_FILE} >> "$out"\n'
    "echo \"ca-bundle: $(grep -c 'BEGIN CERTIFICATE' \"$out\") certificates\""
)
_K8S_OBJECT_NAME = re.compile(r"^[a-z0-9]([-a-z0-9.]{0,251}[a-z0-9])?$")
_CONFIG_KEY = re.compile(r"^[-._a-zA-Z0-9]{1,253}$")


def scheduling_json(env: dict[str, str], key: str, expected: type) -> Optional[object]:
    """Parse one scheduling knob (``key``) from ``env`` as JSON of ``expected`` shape. Unset or empty
    (the chart's default ``[]`` / ``{}`` serialize to ``"[]"`` / ``"{}"``) ⇒ None (no constraint,
    today's behaviour). Malformed JSON or a wrong shape is FATAL (raise) — a scheduling constraint
    silently dropped is exactly the bug this fixes (a stranded Pending Pod, a silent meeting failure),
    so it must fail loud at spawn, never fail open like the workspace mount set."""
    raw = env.get(key)
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    try:
        value = json.loads(raw)
    except (json.JSONDecodeError, TypeError) as exc:
        raise ValueError(f"{key} is not valid JSON: {exc}") from exc
    if not isinstance(value, expected):
        raise ValueError(
            f"{key} must be a JSON {expected.__name__}, got {type(value).__name__}"
        )
    return value or None                                 # empty [] / {} ⇒ treat as unset


def extra_ca(env: dict[str, str]) -> Optional[dict]:
    """The operator's extra root CA (``RUNTIME_K8S_EXTRA_CA``), validated, or None when unset."""
    raw = env.get(EXTRA_CA_ENV)
    if raw is None or not raw.strip():
        return None
    try:
        value = json.loads(raw)
    except (json.JSONDecodeError, TypeError) as exc:
        raise ValueError(f"{EXTRA_CA_ENV} is not valid JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"{EXTRA_CA_ENV} must be a JSON object, got {type(value).__name__}")
    config_map = str(value.get("configMap") or "").strip()
    secret = str(value.get("secret") or "").strip()
    key = str(value.get("key") or "ca.crt").strip()
    if bool(config_map) == bool(secret):
        raise ValueError(f"{EXTRA_CA_ENV} must name exactly one of configMap or secret")
    name = config_map or secret
    if not _K8S_OBJECT_NAME.match(name):
        raise ValueError(f"{EXTRA_CA_ENV}: the name is not a Kubernetes object name")
    if not _CONFIG_KEY.match(key):
        raise ValueError(f"{EXTRA_CA_ENV}: the key is not a ConfigMap/Secret key")
    if secret and (key in workload_env.REFUSED_SECRET_KEYS
                   or key.startswith(workload_env.REFUSED_SECRET_KEY_PREFIX)):
        # the CA's key is mounted into every spawned Pod, so it is held to RUNTIME_K8S_SECRET_MOUNTS'
        # rule: a model credential or a control-plane secret never reaches a workload (H5/W1)
        raise ValueError(f"{EXTRA_CA_ENV}: the key is a model credential or a control-plane secret")
    return {"configMap": config_map, "secret": secret, "key": key,
            "awsCaBundle": bool(value.get("awsCaBundle", True))}


def extra_ca_env(ca: dict) -> dict[str, str]:
    """The trust env every runtime in a Vexa Pod reads: OpenSSL, requests, curl, git and botocore
    take the full bundle; Node adds the PEM to its own roots; the bot imports the PEM into
    Chromium's NSS store (entrypoint.sh), since Chromium on Linux reads no bundle file."""
    env = {"SSL_CERT_FILE": CA_BUNDLE_FILE, "REQUESTS_CA_BUNDLE": CA_BUNDLE_FILE,
           "CURL_CA_BUNDLE": CA_BUNDLE_FILE, "GIT_SSL_CAINFO": CA_BUNDLE_FILE,
           "NODE_EXTRA_CA_CERTS": EXTRA_CA_FILE, "VEXA_EXTRA_CA_FILE": EXTRA_CA_FILE}
    if ca.get("awsCaBundle"):
        env["AWS_CA_BUNDLE"] = CA_BUNDLE_FILE
    return env


def apply_extra_ca(spec: dict, container: dict, ca: dict) -> None:
    """Give a spawned Pod the operator's CA: the PEM mounted read-only, an init container (the
    workload's own image, its own hardening and sizing) writing image bundle + PEM into an emptyDir
    mounted read-only, and the trust env. A key the workload already sets is never overridden."""
    source = ({"configMap": {"name": ca["configMap"], "defaultMode": 0o444,
                             "items": [{"key": ca["key"], "path": "ca.crt"}]}}
              if ca["configMap"] else
              {"secret": {"secretName": ca["secret"], "defaultMode": 0o444,
                          "items": [{"key": ca["key"], "path": "ca.crt"}]}})
    spec.setdefault("volumes", [])
    spec["volumes"] += [{"name": "vexa-extra-ca", **source},
                        {"name": "vexa-ca-bundle", "emptyDir": {"sizeLimit": "8Mi"}}]
    security = json.loads(json.dumps(container.get("securityContext") or {}))
    (security.get("capabilities") or {}).pop("add", None)     # the bundle writer needs none
    init: dict = {
        "name": "vexa-ca-bundle",
        "image": container["image"],
        "command": ["/bin/sh", "-c", EXTRA_CA_SCRIPT],
        "volumeMounts": [{"name": "vexa-extra-ca", "mountPath": EXTRA_CA_DIR, "readOnly": True},
                         {"name": "vexa-ca-bundle", "mountPath": CA_BUNDLE_DIR}],
        "securityContext": security,
    }
    if container.get("resources"):
        # the same sizing as the workload: a quota that requires it on every container admits the
        # Pod, and the Pod's effective request (max of init, sum of containers) does not grow
        init["resources"] = json.loads(json.dumps(container["resources"]))
    spec["initContainers"] = [init, *spec.get("initContainers", [])]
    container.setdefault("volumeMounts", [])
    container["volumeMounts"] += [
        {"name": "vexa-extra-ca", "mountPath": EXTRA_CA_DIR, "readOnly": True},
        {"name": "vexa-ca-bundle", "mountPath": CA_BUNDLE_DIR, "readOnly": True}]
    present = {e.get("name") for e in container.get("env", [])}
    container.setdefault("env", [])
    container["env"] += [{"name": k, "value": v} for k, v in extra_ca_env(ca).items() if k not in present]


def secret_class(env: dict[str, str]) -> set[str]:
    """The keys of a container env that are credentials: those the runtime's config contract marks
    ``secret`` — and any it does not declare at all (a dispatch's tokens, a bot's constructor),
    which are treated as secret rather than guessed to be harmless. An empty value carries nothing
    and stays plain."""
    from vexa_runtime.service.declared_settings import declaration

    declared = {k["key"]: bool(k.get("secret")) for k in declaration.get("keys") or []}
    return {k for k, v in env.items() if v and declared.get(k, True)}
