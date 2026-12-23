"""workload_env.py — the split between what a caller may say about a workload and what only the
runtime decides.

A spec's ``env`` is the caller's: a bot's constructor, a dispatch's identity and topics, and the
ORDERED MOUNT SET (``VEXA_MOUNTS``) naming which workspaces the workload sees. Where those workspaces
physically come from (the store's host path, named volume or PVC, and where it is bound) and where a
Pod is scheduled are properties of the runtime and its substrate, so they come from the runtime's
own configuration:

* keys under :data:`RUNTIME_OWNED_PREFIXES` are dropped from the spec — ``RUNTIME_K8S_*`` (Pod
  scheduling and Secret mounts) and ``VEXA_WORKSPACE_MOUNT_*`` (the store backing);
* the store backing is injected from the runtime's process env (:class:`StoreConfig`) whenever the
  spec declares a mount set;
* every mount in the set must sit strictly under the store root, and a mount carrying its own host
  ``source`` must name one of the out-of-store sources the runtime was configured to serve
  (``RUNTIME_EXTRA_MOUNT_SOURCES``). Anything else refuses the spec with
  :class:`MountRefused` — a 400 at the API, before any substrate call.

Pure and env-driven, so it is exercised offline with plain dicts.
"""
from __future__ import annotations

import hashlib
import json
import os
import posixpath
import re
from dataclasses import dataclass
from typing import Iterable, Mapping, Optional

#: Spec env keys only the runtime may set. A caller-supplied value is discarded.
RUNTIME_OWNED_PREFIXES = ("RUNTIME_K8S_", "VEXA_WORKSPACE_MOUNT_")

STORE_SOURCE_ENV = "VEXA_WORKSPACE_MOUNT_SOURCE"
STORE_TARGET_ENV = "VEXA_WORKSPACE_MOUNT_TARGET"
#: The out-of-store host paths a mount may name as its ``source`` (comma-separated absolute paths).
#: A deployment sets it to whatever it keeps outside the store — today the ``_global`` organisation
#: tier when an operator manages that as a separate host repository.
EXTRA_SOURCES_ENV = "RUNTIME_EXTRA_MOUNT_SOURCES"
DEFAULT_STORE_TARGET = "/workspaces"

MOUNTS_ENV = "VEXA_MOUNTS"
WORKSPACE_PATH_ENV = "VEXA_WORKSPACE_PATH"

#: Secret keys no spawned workload may be handed through a Secret mount (``RUNTIME_K8S_SECRET_MOUNTS``),
#: whatever Secret they sit in: every model-provider API key, the model proxy's sealing key and the
#: internal tier's secret stay with the services that own them.
REFUSED_SECRET_KEYS = frozenset({
    "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN", "OPENAI_API_KEY",
    "CODEX_API_KEY", "VEXA_LLM_API_KEY", "VEXA_MODEL_PROXY_SECRET", "INTERNAL_API_SECRET",
})
#: A model catalog provider's secret (``secret_ref: env:VEXA_MODEL_SECRET_<NAME>``), by its key's prefix.
REFUSED_SECRET_KEY_PREFIX = "VEXA_MODEL_SECRET_"

#: What a CHILD PROCESS (the process backend) inherits from the runtime's environment besides its
#: profile's forward list: what any program needs to run on this host (paths, locale, the browser
#: install, proxies and CA bundles). Never product configuration and never a service credential —
#: those reach a child only through its own spec. Never a display or an audio server either: a
#: workload that needs them (a meeting bot) starts its own in its launcher.
PROCESS_PLUMBING_ENV = (
    "PATH", "HOME", "USER", "LOGNAME", "SHELL", "TERM", "TZ", "TMPDIR",
    "LANG", "LANGUAGE", "LC_ALL", "LC_CTYPE",
    "PLAYWRIGHT_BROWSERS_PATH", "PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD", "PNPM_HOME", "NODE_ENV", "CI",
    "VEXA_HF_CACHE", "VEXA_IMAGE_VERSION",
    "PYTHONUNBUFFERED", "PYTHONDONTWRITEBYTECODE",
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy",
    "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "NODE_EXTRA_CA_CERTS",
)


#: What a container name (Docker's own rule) and a single file-name component may be.
_NAME_COMPONENT = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]+")


def name_component(raw: str) -> str:
    """``raw`` as one name a substrate accepts — a Docker container name, a log file's name — when a
    workload id is not one already (a chat id carries whatever session the client sent). Unchanged
    when valid, so every id the control plane mints today keeps its name; otherwise each run of other
    characters becomes ``-`` and a hash of ``raw`` is appended, so two ids never share a name. Never
    contains ``/`` and never starts with ``.``."""
    if _NAME_COMPONENT.fullmatch(raw):
        return raw
    base = re.sub(r"[^a-zA-Z0-9_.-]+", "-", raw).strip("-_.")
    digest = hashlib.sha256(raw.encode()).hexdigest()[:10]
    return f"{base}-{digest}" if base else f"w-{digest}"


def forwarded_env(keys: Iterable[str], parent: Mapping[str, str],
                  env: Mapping[str, str]) -> dict[str, str]:
    """The ``keys`` values ``parent`` (the runtime's environment) holds that the workload ``env``
    does not already set."""
    return {k: parent[k] for k in keys if parent.get(k) and k not in env}


def child_environment(env: Mapping[str, str], *, forward: Iterable[str] = (),
                      parent: Optional[Mapping[str, str]] = None) -> dict[str, str]:
    """A child process's COMPLETE environment, built from scratch: host plumbing from ``parent``,
    the profile's ``forward`` keys, then the workload's own ``env``. Nothing else of the runtime's
    environment — its caller token, any service secret it was started with — reaches the child."""
    parent = os.environ if parent is None else parent
    out = {k: parent[k] for k in PROCESS_PLUMBING_ENV if k in parent}
    out.update(forwarded_env(forward, parent, env))
    out.update(env)
    return out


#: A meeting bot's invocation, and the credential only a bot that speaks is given.
BOT_CONFIG_ENV = "VEXA_BOT_CONFIG"
SPEECH_TOKEN_ENV = "TTS_API_TOKEN"


def bot_invocation(env: Mapping[str, str]) -> dict:
    """The meeting bot's invocation in ``env``; ``{}`` for any other workload or an unreadable one."""
    try:
        inv = json.loads(env.get(BOT_CONFIG_ENV) or "{}")
    except (TypeError, ValueError):
        return {}
    return inv if isinstance(inv, dict) else {}


class MountRefused(ValueError):
    """The spec's mount set names something outside what the runtime serves."""


@dataclass(frozen=True)
class StoreConfig:
    """The runtime's own view of the workspace store. ``source`` is what backs it on the substrate
    (a host path or named volume for docker, the PVC claim name for k8s, nothing for the process
    backend, which shares the filesystem); ``target`` is where it sits inside a workload;
    ``extra_sources`` are the out-of-store host paths a mount may name as its ``source``
    (``RUNTIME_EXTRA_MOUNT_SOURCES``)."""

    source: str = ""
    target: str = DEFAULT_STORE_TARGET
    extra_sources: tuple[str, ...] = ()

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> "StoreConfig":
        env = os.environ if env is None else env
        target = (env.get(STORE_TARGET_ENV) or "").strip() or DEFAULT_STORE_TARGET
        extra = [p.strip() for p in (env.get(EXTRA_SOURCES_ENV) or "").split(",") if p.strip()]
        return cls(
            source=(env.get(STORE_SOURCE_ENV) or "").strip(),
            target=_clean_abs(target, what=STORE_TARGET_ENV),
            extra_sources=tuple(dict.fromkeys(_clean_abs(p, what=EXTRA_SOURCES_ENV) for p in extra)),
        )


def _clean_abs(path: str, *, what: str) -> str:
    """``path`` as a normalized absolute POSIX path, refusing relative paths and ``..`` segments."""
    if not isinstance(path, str) or not path.startswith("/") or ".." in path.split("/"):
        raise MountRefused(f"{what} must be an absolute path without '..' segments")
    return posixpath.normpath(path)


def _strictly_under(path: str, root: str) -> bool:
    return path != root and path.startswith(root.rstrip("/") + "/")


def declared_mounts(env: Mapping[str, str]) -> list[dict]:
    """The spec's mount set, parsed strictly: ``VEXA_MOUNTS`` must be a JSON array of objects that
    each carry a string ``path``. Absent ⇒ ``[]``."""
    raw = env.get(MOUNTS_ENV)
    if raw is None or raw == "":
        return []
    try:
        data = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise MountRefused(f"{MOUNTS_ENV} is not valid JSON") from exc
    if not isinstance(data, list) or not all(
        isinstance(m, dict) and isinstance(m.get("path"), str) and m["path"] for m in data
    ):
        raise MountRefused(f"{MOUNTS_ENV} must be a JSON array of mount objects, each with a path")
    return data


def check_mounts(env: Mapping[str, str], store: StoreConfig) -> None:
    """Refuse any mount the runtime does not serve: every mount's path must sit strictly under the
    workspace store — one with its own ``source`` too, since that path is where the source is bound —
    and a ``source`` must be one the runtime was configured to serve. Raises :class:`MountRefused`."""
    for m in declared_mounts(env):
        path = _clean_abs(m["path"], what=f"{MOUNTS_ENV} path")
        source = m.get("source")
        if source and (not isinstance(source, str)
                       or _clean_abs(source, what=f"{MOUNTS_ENV} source") not in store.extra_sources):
            raise MountRefused(f"{MOUNTS_ENV}: mount {m.get('slug')!r} names a source this runtime does not serve "
                               f"(the operator lists the allowed ones in {EXTRA_SOURCES_ENV})")
        if not _strictly_under(path, store.target):
            raise MountRefused(f"{MOUNTS_ENV}: mount {m.get('slug')!r} is outside the workspace store")
    cwd = env.get(WORKSPACE_PATH_ENV)
    if cwd and not _strictly_under(_clean_abs(cwd, what=WORKSPACE_PATH_ENV), store.target):
        raise MountRefused(f"{WORKSPACE_PATH_ENV} is outside the workspace store")


def workload_env(spec_env: Mapping[str, str], store: StoreConfig) -> dict[str, str]:
    """The environment a backend receives for one workload: the caller's env without the
    runtime-owned keys and, unless it is a bot that speaks, without the speech credential, its mount set checked against ``store``, and — when it declares one — the
    runtime's own store backing. Raises :class:`MountRefused`."""
    env = {k: v for k, v in spec_env.items() if not k.startswith(RUNTIME_OWNED_PREFIXES)}
    if bot_invocation(env).get("voiceAgentEnabled") is not True:
        env.pop(SPEECH_TOKEN_ENV, None)
    check_mounts(env, store)
    if env.get(MOUNTS_ENV) or env.get(WORKSPACE_PATH_ENV):
        env[STORE_TARGET_ENV] = store.target
        if store.source:
            env[STORE_SOURCE_ENV] = store.source
    return env
