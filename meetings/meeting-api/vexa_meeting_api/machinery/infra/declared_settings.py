"""This service's settings, declared in `config.v1.json` beside this file, and the shared check on them.

`settings` reads one declared setting: `settings.integer("DB_POOL_SIZE", 5)`. The start and every later
read go through it, so a value the start let through is read the same way afterwards.
"""
from pathlib import Path

from vexa_shared.settings_check import CONFIG_FAULT_KINDS, ConfigError, SettingsCheck
from vexa_shared.settings_check import CONFIGURED, MISCONFIGURED, NOT_CONFIGURED

settings = SettingsCheck(Path(__file__).with_name("config.v1.json"))

declaration = settings.declaration
preflight = settings.preflight
capability_state = settings.capability_state
capability_states = settings.capability_states
capability_health = settings.capability_health
cached_probe_verdict = settings.cached_probe_verdict
forget_probes = settings.forget_probes

#: The faults of the speech service's setting that refuse a bot's start: its words could never arrive. A
#: redirect is shown on /health and refuses nothing: it can pass (a maintenance page), and the bot asks itself.
START_REFUSING_KINDS = CONFIG_FAULT_KINDS - {"redirected"}

__all__ = [
    "CONFIGURED",
    "CONFIG_FAULT_KINDS",
    "ConfigError",
    "MISCONFIGURED",
    "NOT_CONFIGURED",
    "START_REFUSING_KINDS",
    "cached_probe_verdict",
    "capability_health",
    "capability_state",
    "capability_states",
    "declaration",
    "forget_probes",
    "preflight",
    "settings",
]
