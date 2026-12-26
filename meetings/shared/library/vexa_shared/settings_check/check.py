"""A service's settings checked against its own declaration (config.v1).

Three kinds of setting: one that must be set, or the service refuses to start with one message naming
every missing key; one with a default; and one that belongs to a capability, which is configured, not
configured or misconfigured, and the service runs either way. A placeholder once shipped in an example
file refuses the start like a missing key, and so does a set value that its declared `type`, `minimum`,
`maximum` or the service's list of words for it does not allow. The message names every mistake at once
and quotes no value. An empty value is unset.

The settings are read at each call, never kept from the start.
"""
from __future__ import annotations

import difflib
import json
import logging
import os
import time
from pathlib import Path
from typing import Any, List, Mapping, Optional, Sequence

from vexa_shared.settings_check import values
from vexa_shared.settings_check.probes import CONFIG_FAULT_KINDS, run_probe

log = logging.getLogger("config.v1.preflight")

CONFIGURED = "configured"
NOT_CONFIGURED = "not_configured"
MISCONFIGURED = "misconfigured"


class ConfigError(RuntimeError):
    """The settings do not allow a start. The message names every reason."""


class SettingsCheck:
    """One service's declaration and the checks on it. The probe results it keeps are this process's."""

    def __init__(self, declaration: Path, words: Optional[Mapping[str, Sequence[str]]] = None):
        """Refuses a declaration that names a capability it does not declare, or an unknown `type`.

        ``words`` lists the settings that are one of a few words, in any letter case; the service lists them,
        since the declaration's format has no field for them."""
        self.declaration = json.loads(Path(declaration).read_text(encoding="utf-8"))
        for key, listed in (words or {}).items():
            self._entry(key).update(type="word", words=list(listed))
        self._probes: dict = {}
        caps = self.declaration.get("capabilities") or {}
        for entry in self.declaration.get("keys") or []:
            if entry.get("class") == "capability" and entry.get("capability") not in caps:
                raise ConfigError(
                    f"config.v1 declaration for {self.declaration.get('service')!r} is inconsistent: key "
                    f"{entry.get('key')!r} names undeclared capability {entry.get('capability')!r}"
                )
            if entry.get("type") not in (None, *values.TYPES):
                raise ConfigError(
                    f"config.v1 declaration for {self.declaration.get('service')!r} is inconsistent: key "
                    f"{entry.get('key')!r} has the unknown type {entry.get('type')!r}"
                )
            wrong = values.words_mistake(entry) or values.former_mistake(entry)
            if wrong:
                raise ConfigError(f"config.v1 declaration for {self.declaration.get('service')!r} is inconsistent: key "
                                  f"{entry.get('key')!r} {wrong}")

    def preflight(self, env: Optional[Mapping[str, str]] = None, rows_of=None) -> dict:
        """Boot-time validation of the declaration against the environment.

        Raises :class:`ConfigError` naming every missing key, every placeholder and every value that cannot
        be read, in one message that quotes no value; warns of a value only an earlier release accepted and
        of a name that looks like a misspelt setting; runs each configured capability's live probe once; logs one line per
        capability so a deploy's config completeness is visible in the boot log (a failed probe logs a
        WARNING but never blocks boot — capabilities gate endpoints, not the process).
        Returns ``{"service", "capabilities"}`` (the same row shape as :meth:`capability_health`).

        ``rows_of`` replaces :meth:`capability_health` for a service whose /health reads its rows another
        way, so the boot log and /health say the same.
        """
        env = os.environ if env is None else env
        decl = self.declaration
        reasons = self._missing(env) + self._placeholders(env) + self._unreadable(env)
        if reasons:
            raise ConfigError(f"{decl.get('service')} is misconfigured and refuses to boot — " + " ".join(reasons))
        self._warn_of_unknown_names(env)
        rows = (rows_of or self.capability_health)(env, force_probe=True)
        for name, row in sorted(rows.items()):
            if row["state"] == MISCONFIGURED:
                log.warning("config.v1 capability %s: MISCONFIGURED — %s", name,
                            (row.get("probe") or {}).get("reason", "some-but-not-all keys set"))
            else:
                log.info("config.v1 capability %s: %s", name, row["state"])
        return {"service": decl.get("service"), "capabilities": rows}

    def text(self, key: str, default: str = "", env: Optional[Mapping[str, str]] = None) -> str:
        """A setting as text, or ``default`` when it is unset. A former value gives what it meant."""
        raw = values.text(os.environ if env is None else env, key)
        entry = next((e for e in self.declaration.get("keys") or [] if e["key"] == key), {})
        old = values.former_spelling(entry, raw)
        if old is not None:
            raw = values.former(entry)[old] or ""
        return raw or default

    def integer(self, key: str, default: int, env: Optional[Mapping[str, str]] = None) -> int:
        return self._read(key, "integer", default, env)

    def number(self, key: str, default: float, env: Optional[Mapping[str, str]] = None) -> float:
        return self._read(key, "number", default, env)

    def boolean(self, key: str, default: bool, env: Optional[Mapping[str, str]] = None) -> bool:
        return self._read(key, "boolean", default, env)

    def _read(self, key: str, kind: str, default: Any, env: Optional[Mapping[str, str]]) -> Any:
        """The value as the check at the start reads it. A former value means what it did before; any other
        that cannot be read raises, so a key whose declaration lacks its type is found."""
        entry = self._entry(key)
        raw = values.text(os.environ if env is None else env, key)
        old = values.former_spelling(entry, raw)
        if old is not None:
            meant = values.former(entry)[old]
            return default if meant is None else values.meaning(meant, kind)
        if not raw:
            return default
        try:
            return values.read(raw, kind)
        except ValueError as wrong:
            raise ConfigError(f"{self.declaration.get('service')}: {key} {wrong}") from None

    def _entry(self, key: str) -> dict:
        for entry in self.declaration.get("keys") or []:
            if entry["key"] == key:
                return entry
        raise ConfigError(f"{key!r} is not declared in {self.declaration.get('service')!r}'s config.v1")

    def _as_meant(self, env: Optional[Mapping[str, str]]) -> Mapping[str, str]:
        """The environment with each former value replaced by what it meant; one that meant the default is unset."""
        env = os.environ if env is None else env
        meant = {}
        for entry in self.declaration.get("keys") or []:
            old = values.former_spelling(entry, values.text(env, entry["key"]))
            if old is not None:
                meant[entry["key"]] = values.former(entry)[old] or ""
        return {**env, **meant} if meant else env

    def _missing(self, env: Mapping[str, str]) -> List[str]:
        meant = self._as_meant(env)     # a required setting has no default, so a value that meant it is missing
        missing = [e for e in self.declaration.get("keys") or []
                   if e.get("class") == "required-explicit" and not _is_set(meant, e["key"])]

        def named(entries: list) -> str:
            return "; ".join(f"{e['key']} ({e['description']})" for e in entries)

        reasons = []
        unset = [e for e in missing if not _is_set(env, e["key"])]
        if unset:
            reasons.append(
                f"required environment variable(s) not set: {named(unset)}. Each is declared required-explicit in this "
                "service's config.v1 declaration (config.v1.json, gate:config-contract); set them and restart.")
        outdated = [e for e in missing if _is_set(env, e["key"])]
        if outdated:
            reasons.append(f"required environment variable(s) set to a value that earlier releases took for a default "
                           f"there no longer is: {named(outdated)}. Set a real value and restart.")
        return reasons

    def _placeholders(self, env: Mapping[str, str]) -> List[str]:
        # A key sitting on a documented placeholder is UNCONFIGURED wearing a configured face — worse
        # than unset, because nothing 503s and the value is published. Never echo the value.
        placeheld = [e["key"] for e in self.declaration.get("keys") or []
                     if e.get("forbidden_values") and values.text(env, e["key"]) in set(e["forbidden_values"])]
        if not placeheld:
            return []
        return [f"{', '.join(placeheld)} "
                "still hold(s) a documented PLACEHOLDER value. That literal is published in this "
                "repository, so it is not a secret: anyone can present it. Generate a real value "
                "(`openssl rand -hex 32`), set it on every service that shares the tier, and restart. "
                "The forbidden literals are declared per key in this service's config.v1 declaration "
                "(config.v1.json, gate:config-contract)."]

    def _unreadable(self, env: Mapping[str, str]) -> List[str]:
        mistakes = []
        for entry in self.declaration.get("keys") or []:
            raw = values.text(env, entry["key"])
            old = values.former_spelling(entry, raw)
            if old is not None:
                if entry.get("class") == "required-explicit" and not values.former(entry)[old]:
                    continue        # it meant a default a required setting has not: `_missing` names it
                log.warning("config.v1 %s: %s holds a value only earlier releases accepted; it still means what it "
                            "did there. It %s: correct it", self.declaration.get("service"), entry["key"], values.allowed(entry))
                continue
            wrong = values.mistake(entry, raw) if raw else None
            if wrong:
                mistakes.append(wrong)
        return ["; ".join(mistakes) + "."] if mistakes else []

    def _warn_of_unknown_names(self, env: Mapping[str, str]) -> None:
        """A name that is no setting of this service, but all but the same as one that is unset. A warning only:
        a whole .env can reach a service, with other services' names in it."""
        known = {e["key"] for part in ("keys", "surface_only") for e in self.declaration.get(part) or []}
        unset = [key for key in known if not _is_set(env, key)]
        for name in sorted(set(env) - known):
            for key in difflib.get_close_matches(name, unset, n=1, cutoff=0.85):
                if sorted(name) != sorted(key) and abs(len(name) - len(key)) != 1:
                    continue        # one letter replaced by another: as often a sibling's name as a slip
                log.warning("config.v1 %s: %s is not a setting of this service; did you mean %s?",
                            self.declaration.get("service"), name, key)

    def capability_states(self, env: Optional[Mapping[str, str]] = None) -> dict:
        """The env-level tri-state of every declared capability — PURE (no probe I/O), computed from
        the live env. This is the request-path oracle capability-gated endpoints use."""
        return self._states(self._as_meant(env))

    def _states(self, env: Mapping[str, str]) -> dict:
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
        env = self._as_meant(env)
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
        bounds staleness: an older entry reads as None, but for a configuration fault. That stands until a
        newer check replaces it, which ``/health`` runs within ``FAULT_RECHECK_S`` while a fault stands, and at most
        for the probe's declared life. None means "no verdict" and must never be treated as a failure — an
        unprobed capability is not a broken one."""
        hit = self._probes.get(name)
        if hit is None:
            return None
        age = time.monotonic() - hit["at"]
        if max_age_s is not None and age > max_age_s:
            if not _a_fault(hit) or age >= hit.get("life", 0):
                return None
        return hit["result"]

    def capability_health(self, env: Optional[Mapping[str, str]] = None, force_probe: bool = False) -> dict:
        """The /health rows: env-level tri-state per capability, PLUS the live-probe verdict for
        capabilities that declare one (probe failure demotes the row to ``misconfigured`` with a
        reason). Probe results are cached per the probe's ``ttl_s``; a row's shape is
        ``{"state": ..., "probe"?: {"ok": ..., ...}}`` — additive next to the env-only state."""
        env = self._as_meant(env)
        decl = self.declaration
        caps = decl.get("capabilities") or {}
        rows = {}
        for name, state in self._states(env).items():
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
        life = ttl = float(spec.get("ttl_s") or 60)
        http = spec.get("http") or {}
        refresh = http.get("model_refresh")
        hit = self._probes.get(name)
        audio = spec
        # A model list that refused the key was settled by audio; audio at the declared interval stands for the
        # list after it, so a backend that keeps its list behind other rights is not asked for it again.
        list_refused = bool((hit or {}).get("list_refused"))
        # A redirect that lost the audio or the key stands until audio has passed: a model list can be read where a
        # meeting's audio is lost, and an answer that never came says nothing of the redirect.
        redirect = (hit or {}).get("redirect")
        if redirect:
            ttl = min(ttl, 60)
        # Boot and explicit checks (``force``) still send audio down the real transcription path. A configuration
        # fault that audio found stands until audio is sent again: a model list can be read with a token that
        # cannot pay for audio.
        elif (refresh and not force and values.text(env, refresh["mode_key"]).lower() == "models"
              and not _audio_found_a_fault(hit) and not list_refused):
            model = (env.get(refresh["model_key"]) or "").strip() or http.get("payload_model") or "whisper-1"
            ttl = min(ttl, 60)
            spec = {**spec, "timeout_s": min(float(spec.get("timeout_s") or 2), 3),
                    "http": {**http, "discover_model": model}}
        # A configuration fault is checked again within three minutes, so one that is over stops refusing starts.
        if _a_fault(hit):
            ttl = min(ttl, FAULT_RECHECK_S)
        now = time.monotonic()
        if not force and hit is not None and (now - hit["at"]) < ttl:
            return hit["result"]
        result = run_probe(spec, env)
        if "discover_model" in (spec.get("http") or {}):
            result = {**result, "check": "models"}
            if result.get("kind") in CONFIG_FAULT_KINDS and not result.get("ok"):
                # The list says the key or the path is wrong. Audio decides: a key that transcribes refuses nothing,
                # and one that is revoked or cannot pay refuses starts as the audio check at boot would.
                list_refused = True
                result = run_probe(audio, env)
        if result.get("kind") == "redirected":
            redirect = result
        elif result.get("ok"):
            redirect = None
        elif redirect and result.get("kind") not in CONFIG_FAULT_KINDS:
            result = redirect
        self._probes[name] = {"at": now, "result": result, "redirect": redirect, "life": life,
                              "list_refused": list_refused}
        return result


#: How soon a cached configuration fault is checked again: a fault that is over stops refusing starts this
#: long after it ends, and a rejected key is sent to the provider at most this often.
FAULT_RECHECK_S = 180.0


def _a_fault(hit: Optional[dict]) -> bool:
    result = (hit or {}).get("result") or {}
    return result.get("kind") in CONFIG_FAULT_KINDS and not result.get("ok")


def _audio_found_a_fault(hit: Optional[dict]) -> bool:
    result = (hit or {}).get("result") or {}
    return result.get("kind") in CONFIG_FAULT_KINDS and result.get("check") != "models"


def _is_set(env: Mapping[str, str], key: str) -> bool:
    # Empty string counts as UNSET: the deploy surfaces default absent vars to "" (compose
    # `${VAR:-}`, lite `export VAR="${VAR:-}"`), so "" and absent must mean the same thing.
    return bool(values.text(env, key))
