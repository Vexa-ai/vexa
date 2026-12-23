"""Identity's settings, declared in `config.v1.json` beside this file and checked before the service starts."""
from pathlib import Path

from vexa_shared.settings_check import SettingsCheck

settings = SettingsCheck(Path(__file__).with_name("config.v1.json"))
