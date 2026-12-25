"""Bot accounts: the saved signed-in browser profiles a meeting bot starts from, behind a door and a key of their own; beside them,
a person's own LiveKit server, when the deployment switches it on."""
from . import accounts, defaults, livekit
from .door import PATHS, ROLE, Door

__all__ = ["PATHS", "ROLE", "Door", "accounts", "defaults", "livekit"]
