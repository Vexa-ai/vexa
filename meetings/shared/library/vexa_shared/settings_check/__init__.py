"""Settings checked before a service starts (config.v1), and what its health answer says of them."""
from vexa_shared.settings_check.check import (CONFIGURED, MISCONFIGURED, NOT_CONFIGURED, ConfigError,
                                              SettingsCheck)
from vexa_shared.settings_check.probes import (CONFIG_FAULT_KINDS, IDEMPOTENCY_HEADER, audio_probe_body,
                                               new_idempotency_key, probe_url)

__all__ = [
    "CONFIGURED",
    "CONFIG_FAULT_KINDS",
    "ConfigError",
    "IDEMPOTENCY_HEADER",
    "MISCONFIGURED",
    "NOT_CONFIGURED",
    "SettingsCheck",
    "audio_probe_body",
    "new_idempotency_key",
    "probe_url",
]
