"""This service's settings, declared in `config.v1.json` beside this file, and the shared check on them."""
from pathlib import Path

from vexa_shared.settings_check import CONFIG_FAULT_KINDS, ConfigError, SettingsCheck

#: The settings that are one of a few words, in any letter case; any other stops the start.
WORDS = {
    "BOT_TRANSCRIPTION_LATENCY": ("standard", "low"),
    "BOT_STT_CONFIDENCE_FILTER": ("off", "strict"),
}

check = SettingsCheck(Path(__file__).with_name("config.v1.json"), words=WORDS)

declaration = check.declaration
preflight = check.preflight
capability_state = check.capability_state
capability_health = check.capability_health
cached_probe_verdict = check.cached_probe_verdict

__all__ = [
    "CONFIG_FAULT_KINDS",
    "ConfigError",
    "cached_probe_verdict",
    "capability_health",
    "capability_state",
    "check",
    "declaration",
    "preflight",
]
