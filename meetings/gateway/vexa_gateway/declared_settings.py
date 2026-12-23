"""This service's settings, declared in `config.v1.json` beside this file, and the shared check on them."""
from pathlib import Path

from vexa_shared.settings_check import ConfigError, SettingsCheck

_check = SettingsCheck(Path(__file__).with_name("config.v1.json"))

declaration = _check.declaration
preflight = _check.preflight
integer = _check.integer
number = _check.number
boolean = _check.boolean

__all__ = ["ConfigError", "boolean", "declaration", "integer", "number", "preflight"]
