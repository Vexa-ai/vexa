"""The door of bot accounts: which paths it has, and the one key that opens them.

`app.py` checks the signature on every call. For these paths it asks this door for the key, for every other path the
broker's own list of keys, and neither knows the other's: the separation does not depend on a check inside a route.
"""
from __future__ import annotations

from ..door import assertion

ROLE = "bots"
ACCOUNT = "/api/internal/bot-account"
DEFAULT = "/api/internal/default-credential"
LIVEKIT = "/api/internal/livekit-server"
PATHS = (ACCOUNT, DEFAULT, LIVEKIT)


class Door:
    def __init__(self, key_file: str) -> None:
        self.key_file = key_file

    def key_for(self, role: str) -> bytes:
        """The key a call's signature is checked with, read on every call; no key for any other role."""
        return assertion.load_key(self.key_file if role == ROLE else "")
