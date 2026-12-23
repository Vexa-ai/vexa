"""A service's settings checked against its own declaration (config.v1).

Three kinds of setting: one that must be set, or the service refuses to start with one message naming
every missing key; one with a default; and one that belongs to a capability, which is configured, not
configured or misconfigured, and the service runs either way. A placeholder once shipped in an example
file refuses the start like a missing key.

The settings are read at each call, never kept from the start.
"""
from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import List, Mapping, Optional

from vexa_shared.settings_check.probes import run_probe

log = logging.getLogger("config.v1.preflight")

CONFIGURED = "configured"
NOT_CONFIGURED = "not_configured"
MISCONFIGURED = "misconfigured"


class ConfigError(RuntimeError):
    """The settings do not allow a start. The message names every reason."""


class SettingsCheck:
    """One service's declaration and the checks on it. The probe results it keeps are this process's."""

    def __init__(self, declaration: Path):
        """Refuses a declaration that names a capability it does not declare."""
        self.declaration = json.loads(Path(declaration).read_text(encoding="utf-8"))
        self._probes: dict = {}
        caps = self.declaration.get("capabilities") or {}
        for entry in self.declaration.get("keys") or []:
            if entry.get("class") == "capability" and entry.get("capability") not in caps:
                raise ConfigError(
                    f"config.v1 declaration for {self.declaration.get('service')!r} is inconsistent: key "
                    f"{entry.get('key')!r} names undeclared capability {entry.get('capability')!r}"
                )

    def preflight(self, env: Optional[Mapping[str, str]] = None) -> dict:
        """Boot-time validation of the declaration against the environment.

        Raises :class:`ConfigError` naming EVERY missing required-explicit key (one actionable message,
        not a peel-the-onion loop); runs each configured capability's live probe once; logs one line per
        capability so a deploy's config completeness is visible in the boot log (a failed probe logs a
        WARNING but never blocks boot — capabilities gate endpoints, not the process).
        Returns ``{"service", "capabilities"}`` (the same row shape as :meth:`capability_health`).
        """
        env = os.environ if env is None else env
        decl = self.declaration
        required = [e for e in decl.get("keys") or [] if e.get("class") == "required-explicit"]
        missing = [e for e in required if not _is_set(env, e["key"])]
        if missing:
            detail = "; ".join(f"{e['key']} ({e['description']})" for e in missing)
            raise ConfigError(
                f"{decl.get('service')} is misconfigured and refuses to boot — required environment "
                f"variable(s) not set: {detail}. Each is declared required-explicit in this service's "
                "config.v1 declaration (config.v1.json, gate:config-contract); set them and restart."
            )
        # A key sitting on a documented placeholder is UNCONFIGURED wearing a configured face — worse
        # than unset, because nothing 503s and the value is published. Never echo the value.
        placeheld = [e["key"] for e in decl.get("keys") or []
                     if e.get("forbidden_values")
                     and (env.get(e["key"]) or "").strip() in set(e["forbidden_values"])]
        if placeheld:
            raise ConfigError(
                f"{decl.get('service')} is misconfigured and refuses to boot — {', '.join(placeheld)} "
                "still hold(s) a documented PLACEHOLDER value. That literal is published in this "
                "repository, so it is not a secret: anyone can present it. Generate a real value "
                "(`openssl rand -hex 32`), set it on every service that shares the tier, and restart. "
                "The forbidden literals are declared per key in this service's config.v1 declaration "
                "(config.v1.json, gate:config-contract)."
            )
        rows = self.capability_health(env, force_probe=True)
        for name, row in sorted(rows.items()):
            if row["state"] == MISCONFIGURED:
                log.warning("config.v1 capability %s: MISCONFIGURED — %s", name,
                            (row.get("probe") or {}).get("reason", "some-but-not-all keys set"))
            else:
                log.info("config.v1 capability %s: %s", name, row["state"])
        return {"service": decl.get("service"), "capabilities": rows}

    def capability_states(self, env: Optional[Mapping[str, str]] = None) -> dict:
        """The env-level tri-state of every declared capability — PURE (no probe I/O), computed from
        the live env. This is the request-path oracle capability-gated endpoints use."""
        env = os.environ if env is None else env
        decl = self.declaration
        caps = decl.get("capabilities") or {}
        keys_by_cap: dict = {name: [] for name in caps}
        for entry in decl.get("keys") or []:
            if entry.get("class") == "capability":
                keys_by_cap[entry["capability"]].append(entry["key"])
        states = {}
        for name, cap in caps.items():
            keys = keys_by_cap.get(name) or []
            present = [k for k in keys if _is_set(env, k)]
            if (cap.get("mode") or "all") == "any":
                states[name] = CONFIGURED if present else NOT_CONFIGURED
            elif keys and len(present) == len(keys):
                states[name] = CONFIGURED
            elif not present:
                states[name] = NOT_CONFIGURED
            else:
                states[name] = MISCONFIGURED
        return states

    def capability_state(self, name: str, env: Optional[Mapping[str, str]] = None) -> str:
        """One capability's env-level tri-state. An UNDECLARED name raises — gating on a capability the
        declaration does not carry is a bug, not a runtime condition."""
        states = self.capability_states(env)
        if name not in states:
            raise ConfigError(
                f"capability {name!r} is not declared in {self.declaration.get('service')!r}'s config.v1"
            )
        return states[name]

    def missing_capability_keys(self, name: str, env: Optional[Mapping[str, str]] = None) -> List[str]:
        """The unset member keys behind a not_configured/misconfigured capability — so a gated
        endpoint's error can name EXACTLY what to set (actionable, not just 'unavailable')."""
        env = os.environ if env is None else env
        decl = self.declaration
        keys = [
            e["key"]
            for e in decl.get("keys") or []
            if e.get("class") == "capability" and e.get("capability") == name
        ]
        return [k for k in keys if not _is_set(env, k)]

    def cached_probe_verdict(self, name: str, max_age_s: Optional[float] = None) -> Optional[dict]:
        """The last probe verdict for ``name``, or None when there is no opinion fresh enough to act on.

        A pure cache READ — it never issues a request, so a REQUEST path may consult it (boot preflight
        seeds the cache, ``/health`` refreshes it; probe I/O stays on those two paths). ``max_age_s``
        bounds staleness: an older entry reads as None. None means "no verdict" and must never be
        treated as a failure — an unprobed capability is not a broken one."""
        hit = self._probes.get(name)
        if hit is None:
            return None
        if max_age_s is not None and (time.monotonic() - hit["at"]) > max_age_s:
            return None
        return hit["result"]

    def capability_health(self, env: Optional[Mapping[str, str]] = None, force_probe: bool = False) -> dict:
        """The /health rows: env-level tri-state per capability, PLUS the live-probe verdict for
        capabilities that declare one (probe failure demotes the row to ``misconfigured`` with a
        reason). Probe results are cached per the probe's ``ttl_s``; a row's shape is
        ``{"state": ..., "probe"?: {"ok": ..., ...}}`` — additive next to the env-only state."""
        env = os.environ if env is None else env
        decl = self.declaration
        caps = decl.get("capabilities") or {}
        rows = {}
        for name, state in self.capability_states(env).items():
            row: dict = {"state": state}
            spec = (caps.get(name) or {}).get("probe")
            if spec and state == CONFIGURED:
                result = self._probed(name, spec, env, force=force_probe)
                row["probe"] = result
                if not result.get("ok"):
                    row["state"] = MISCONFIGURED
            rows[name] = row
        return rows

    def forget_probes(self) -> None:
        """For tests: forget every live check's answer."""
        self._probes.clear()

    def _probed(self, name: str, spec: dict, env: Mapping[str, str], force: bool = False) -> dict:
        ttl = float(spec.get("ttl_s") or 60)
        http = spec.get("http") or {}
        refresh = http.get("model_refresh")
        # Boot and explicit checks (``force``) still send audio down the real transcription path.
        if refresh and not force and (env.get(refresh["mode_key"]) or "").strip() == "models":
            model = (env.get(refresh["model_key"]) or "").strip() or http.get("payload_model") or "whisper-1"
            ttl = min(ttl, 60)
            spec = {**spec, "timeout_s": min(float(spec.get("timeout_s") or 2), 3),
                    "http": {**http, "discover_model": model}}
        now = time.monotonic()
        hit = self._probes.get(name)
        if not force and hit is not None and (now - hit["at"]) < ttl:
            return hit["result"]
        result = run_probe(spec, env)
        if "discover_model" in (spec.get("http") or {}):
            result = {**result, "check": "models"}
        self._probes[name] = {"at": now, "result": result}
        return result


def _is_set(env: Mapping[str, str], key: str) -> bool:
    # Empty string counts as UNSET: the deploy surfaces default absent vars to "" (compose
    # `${VAR:-}`, lite `export VAR="${VAR:-}"`), so "" and absent must mean the same thing.
    return bool((env.get(key) or "").strip())
