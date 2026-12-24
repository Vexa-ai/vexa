"""This service's settings, declared in `config.v1.json` beside this file, and the shared check on them."""
from pathlib import Path

from vexa_shared.settings_check import ConfigError, SettingsCheck

_check = SettingsCheck(Path(__file__).with_name("config.v1.json"))

declaration = _check.declaration
preflight = _check.preflight
capability_states = _check.capability_states
integer = _check.integer

__all__ = ["ConfigError", "capability_states", "declaration", "integer", "preflight"]
