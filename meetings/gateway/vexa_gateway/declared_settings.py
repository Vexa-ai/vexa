"""This service's settings, declared in `config.v1.json` beside this file, and the shared check on them."""
from pathlib import Path

from vexa_shared.settings_check import ConfigError, SettingsCheck

_check = SettingsCheck(Path(__file__).with_name("config.v1.json"))

declaration = _check.declaration
preflight = _check.preflight
integer = _check.integer
number = _check.number
boolean = _check.boolean

#: What an on/off setting read straight from the environment may say for "on", the same for every
#: such setting of the Gateway.
_ENV_TRUTHY = frozenset(("1", "true", "yes", "on"))


def env_truthy(raw: str | None) -> bool:
    """True iff ``raw`` (stripped, lowercased) is one of ``1/true/yes/on``; ``None`` → False."""
    return raw is not None and raw.strip().lower() in _ENV_TRUTHY


__all__ = ["ConfigError", "boolean", "declaration", "env_truthy", "integer", "number", "preflight"]
